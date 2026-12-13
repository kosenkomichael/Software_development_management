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

router = APIRouter(prefix="/telegram", tags=["telegram"])
RedisClient = Annotated[Redis, Depends(get_redis)]
Database = Annotated[AsyncSession, Depends(get_session)]
_LINK_TTL = 600


class ClaimLink(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    telegram_user_id: int = Field(gt=0, lt=2**52)


class ConfirmLink(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{12}$")


def _enabled() -> bool:
    return bool(settings.telegram_bot_username and settings.telegram_backend_secret)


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
    token = token_urlsafe(24)
    await redis.setex(f"tg:link:{token}", _LINK_TTL, str(user.id))
    return {"url": f"https://t.me/{settings.telegram_bot_username}?start={token}"}


@router.post("/link/claim", dependencies=[Depends(require_telegram_bot)])
async def claim_link(data: ClaimLink, redis: RedisClient) -> dict[str, str]:
    user_id = await redis.getdel(f"tg:link:{data.token}")
    if user_id is None:
        raise HTTPException(status_code=410, detail="Telegram link expired")
    code = token_urlsafe(9)
    await redis.setex(f"tg:confirm:{user_id}:{code}", _LINK_TTL, str(data.telegram_user_id))
    return {"code": code}


@router.post("/link/confirm", status_code=204)
async def confirm_link(
    data: ConfirmLink, user: CurrentUser, redis: RedisClient, session: Database,
) -> Response:
    if user.telegram_user_id is not None:
        raise HTTPException(status_code=409, detail="Telegram is already linked")
    telegram_id = await redis.getdel(f"tg:confirm:{user.id}:{data.code}")
    if telegram_id is None:
        raise HTTPException(status_code=400, detail="Invalid Telegram confirmation code")
    try:
        updated = await session.scalar(
            update(User)
            .where(User.id == user.id, User.telegram_user_id.is_(None))
            .values(telegram_user_id=int(telegram_id))
            .returning(User.id)
        )
        if updated is None:
            raise HTTPException(status_code=409, detail="Telegram is already linked")
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Telegram is already linked") from None
    return Response(status_code=204)
