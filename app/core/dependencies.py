import uuid
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.core.config import settings
from app.core.jwt import decode_access_token
from app.core.security import credential_version
from app.core.telegram_auth import telegram_bot_auth
from app.db.session import AsyncSession, get_session
from app.models.user import User
from app.repositories.user_repository import UserRepository

bearer = HTTPBearer()
optional_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    user = await UserRepository(session).get_by_id(uuid.UUID(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    if payload.get("cv") != credential_version(user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid token")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_telegram_bot(
    x_telegram_bot_auth: Annotated[str, Header()] = "",
) -> None:
    token = settings.telegram_bot_token.get_secret_value()
    if not token or not compare_digest(telegram_bot_auth(token).encode(), x_telegram_bot_auth.encode()):
        raise HTTPException(status_code=401, detail="Invalid bot credentials")


async def get_material_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(optional_bearer)],
    session: Annotated[AsyncSession, Depends(get_session)],
    x_telegram_user_id: Annotated[int | None, Header(gt=0, lt=2**52)] = None,
    x_telegram_bot_auth: Annotated[str, Header()] = "",
) -> User:
    if x_telegram_user_id is None:
        if credentials is None:
            raise HTTPException(status_code=403, detail="Not authenticated")
        return await get_current_user(credentials, session)

    require_telegram_bot(x_telegram_bot_auth)
    user = await session.scalar(
        select(User).where(User.telegram_user_id == x_telegram_user_id, User.is_active.is_(True))
    )
    if user is None:
        raise HTTPException(status_code=401, detail="Telegram account is not linked")
    return user


MaterialUser = Annotated[User, Depends(get_material_user)]
