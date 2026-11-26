"""Request dependencies. Spring analogue: these are the security filter chain + @PreAuthorize,
expressed as functions FastAPI injects with Depends(...)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decode_token
from app.db.session import tenant_session

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "dentavoice"


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    clinic_id: UUID
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def current_user(request: Request) -> CurrentUser:
    token = request.cookies.get(get_settings().session_cookie_name)
    claims = decode_token(token or "")
    if not claims:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return CurrentUser(UUID(claims["sub"]), UUID(claims["cid"]), str(claims["role"]))


def require_admin(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return user


def csrf_guard(request: Request) -> None:
    """Cookie auth + SameSite=Lax blocks most cross-site writes; requiring a custom header on
    every non-GET request closes the rest (cross-origin JS can't set it without a CORS preflight)."""
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and request.headers.get(CSRF_HEADER) != CSRF_VALUE
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing CSRF header")


async def tenant_db(
    user: Annotated[CurrentUser, Depends(current_user)],
) -> AsyncIterator[AsyncSession]:
    """A transaction scoped to the signed-in user's clinic (RLS enforced by Postgres)."""
    async with tenant_session(user.clinic_id) as session:
        yield session


User = Annotated[CurrentUser, Depends(current_user)]
Admin = Annotated[CurrentUser, Depends(require_admin)]
DB = Annotated[AsyncSession, Depends(tenant_db)]
