"""Authentication dependencies for FastAPI routes."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from kira.auth.repository import SqlAlchemyUserAccountRepository
from kira.auth.security import decode_token
from kira.constants import UserRole
from kira.db.models import User
from kira.db.session import async_session_factory, get_session

security = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)] = None,
    db: AsyncSession = Depends(get_session),
) -> User:
    """Validate JWT and return current user from httpOnly cookie or Authorization header.

    Token Priority (Cookie-First Strategy):
    1. httpOnly cookie (access_token) - PRIMARY, most secure
    2. Authorization header (Bearer token) - FALLBACK, backward compatibility
    """
    # Priority: httpOnly cookie > Authorization header
    token = request.cookies.get("access_token")

    # Fallback to Authorization header for backward compatibility
    if not token and credentials:
        token = credentials.credentials

    return await _active_user(token, db)


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """The signed-in user, when they are an admin; 403 otherwise."""
    if user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return user


async def get_bearer_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> User:
    """Resolve the bearer before the MCP workflow starts and release its DB connection."""
    token = credentials.credentials if credentials else None
    async with async_session_factory() as db:
        try:
            return await _active_user(token, db)
        except HTTPException as exc:
            exc.headers = {"WWW-Authenticate": "Bearer"}
            raise


async def _active_user(token: str | None, db: AsyncSession) -> User:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    try:
        payload = decode_token(token)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        ) from e

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing user identifier",
        )

    # Check token type
    token_type = payload.get("type")
    if token_type != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
        )

    user = await SqlAlchemyUserAccountRepository(db).get_active_by_id(user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user
