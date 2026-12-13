from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.dependencies import CurrentUser, require_telegram_bot
from app.db.redis import Redis, get_redis
from app.db.session import get_session
from app.models.user import User
from app.schemas.auth import SixDigitCode, TelegramChallenge, TelegramCodeRequest
from app.services.auth_service import AuthService
from app.services.telegram_codes import consume_code, store_code, telegram_bot_username

router = APIRouter(prefix="/telegram", tags=["telegram"])
RedisClient = Annotated[Redis, Depends(get_redis)]
Database = Annotated[AsyncSession, Depends(get_session)]
_LINK_TTL = 600


class ClaimLink(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    telegram_user_id: int = Field(gt=0, lt=2**52)


class ConfirmLink(BaseModel):
    code: SixDigitCode


def _enabled() -> bool:
    return bool(settings.telegram_bot_token.get_secret_value())


@router.get("/link")
async def link_status(user: CurrentUser) -> dict[str, bool]:
    return {"enabled": _enabled(), "linked": user.telegram_user_id is not None}


@router.post("/link")
async def start_link(user: CurrentUser, redis: RedisClient) -> dict[str, str]:
    if not _enabled():
        raise HTTPException(status_code=503, detail="Telegram is unavailable")
    if user.telegram_user_id is not None:
        raise HTTPException(status_code=409, detail="Telegram is already linked")
    if not await redis.set(f"tg:link-cooldown:{user.id}", "1", nx=True, ex=3):
        raise HTTPException(status_code=429, detail="Too many requests")
    username = await telegram_bot_username()
    token = token_urlsafe(24)
    await redis.setex(f"tg:link:{token}", _LINK_TTL, str(user.id))
    return {"url": f"https://t.me/{username}?start={token}"}


@router.post("/link/claim", dependencies=[Depends(require_telegram_bot)])
async def claim_link(data: ClaimLink, redis: RedisClient) -> dict[str, str]:
    user_id = await redis.getdel(f"tg:link:{data.token}")
    if user_id is None:
        raise HTTPException(status_code=410, detail="Telegram link expired")
    code = await store_code(
        redis, f"tg:binding:{user_id}", {"telegram_id": str(data.telegram_user_id)}
    )
    return {"code": code}


@router.post("/link/confirm", status_code=204)
async def confirm_link(
    data: ConfirmLink, user: CurrentUser, redis: RedisClient, session: Database,
) -> Response:
    if user.telegram_user_id is not None:
        raise HTTPException(status_code=409, detail="Telegram is already linked")
    pending = await consume_code(redis, f"tg:binding:{user.id}", data.code)
    try:
        updated = await session.scalar(
            update(User)
            .where(User.id == user.id, User.telegram_user_id.is_(None))
            .values(telegram_user_id=int(pending["telegram_id"]))
            .returning(User.id)
        )
        if updated is None:
            raise HTTPException(status_code=409, detail="Telegram is already linked")
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Telegram is already linked") from None
    return Response(status_code=204)


@router.post("/unlink", status_code=202, response_model=TelegramChallenge)
async def start_unlink(user: CurrentUser, redis: RedisClient, session: Database) -> TelegramChallenge:
    return await AuthService(session, redis).start_telegram_unlink(user.id)


@router.post("/unlink/confirm", status_code=204)
async def confirm_unlink(
    data: TelegramCodeRequest, user: CurrentUser, redis: RedisClient, session: Database,
) -> None:
    await AuthService(session, redis).confirm_telegram_unlink(user.id, data)
