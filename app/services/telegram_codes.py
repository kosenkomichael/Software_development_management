import hmac
import json
import secrets
from http.client import HTTPSConnection, HTTPException as HTTPTransportError

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from redis.asyncio import Redis

from app.core.config import settings

CODE_TTL = 300
_VERIFY = """
local raw = redis.call('GET', KEYS[1])
if not raw then return false end
local code = cjson.decode(raw)
if code.digest == ARGV[1] then
    redis.call('DEL', KEYS[1])
    return cjson.encode(code.data)
end
code.attempts = code.attempts - 1
if code.attempts <= 0 then
    redis.call('DEL', KEYS[1])
    return false
end
redis.call('SET', KEYS[1], cjson.encode(code), 'KEEPTTL')
return ''
"""


def _digest(key: str, code: str) -> str:
    return hmac.digest(settings.secret_key.encode(), f"telegram:{key}:{code}".encode(), "sha256").hex()


async def store_code(redis: Redis, key: str, data: dict) -> str:
    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis.setex(key, CODE_TTL, json.dumps({
        "digest": _digest(key, code), "attempts": 5, "data": data,
    }))
    return code


async def consume_code(redis: Redis, key: str, code: str) -> dict:
    result = await redis.eval(_VERIFY, 1, key, _digest(key, code))
    if result is None:
        raise HTTPException(410, "Telegram code expired or used")
    if result == "":
        raise HTTPException(400, "Invalid Telegram code")
    return json.loads(result)


def _deliver_code(telegram_id: int, code: str, action: str) -> None:
    token = settings.telegram_bot_token.get_secret_value()
    if not token:
        raise HTTPException(503, "Telegram code delivery unavailable")
    connection = HTTPSConnection("api.telegram.org", timeout=8)
    try:
        body = json.dumps({
            "chat_id": telegram_id,
            "text": f"{action}\nКод: {code}\nДействует 5 минут. Никому не сообщайте код.",
            "protect_content": True,
        }).encode()
        connection.request(
            "POST", f"/bot{token}/sendMessage", body,
            headers={"Content-Type": "application/json"},
        )
        with connection.getresponse() as response:
            if response.status != 200 or not json.load(response).get("ok"):
                raise HTTPException(503, "Telegram code delivery unavailable")
    except (HTTPTransportError, OSError, ValueError):
        raise HTTPException(503, "Telegram code delivery unavailable") from None
    finally:
        connection.close()


async def send_telegram_code(telegram_id: int, code: str, action: str) -> None:
    await run_in_threadpool(_deliver_code, telegram_id, code, action)
