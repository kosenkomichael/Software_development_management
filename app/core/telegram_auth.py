import hmac


def telegram_bot_auth(token: str) -> str:
    return hmac.digest(token.encode(), b"lectureai:telegram-backend:v1", "sha256").hex()
