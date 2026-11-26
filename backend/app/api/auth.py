import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.deps import DB, User
from app.core.config import get_settings
from app.core.security import issue_token, verify_password
from app.db.session import get_sessionmaker
from app.models import Clinic
from app.models import User as UserRow

router = APIRouter(prefix="/api/auth", tags=["auth"])

_attempts: dict[str, deque[float]] = defaultdict(deque)
_WINDOW, _MAX = 300.0, 10  # 10 attempts per 5 minutes per client IP (single-instance demo limiter)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


def _limit(ip: str) -> None:
    now = time.monotonic()
    q = _attempts[ip]
    while q and now - q[0] > _WINDOW:
        q.popleft()
    if len(q) >= _MAX:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many attempts, try again later")
    q.append(now)


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    _limit(request.client.host if request.client else "unknown")
    async with get_sessionmaker()() as s:
        row = (
            await s.execute(
                text("SELECT * FROM dv_find_user_for_login(:e)"), {"e": body.email.strip()}
            )
        ).first()
    if (
        not verify_password(row.password_hash if row else None, body.password)
        or not row
        or not row.is_active
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    settings = get_settings()
    response.set_cookie(
        settings.session_cookie_name,
        issue_token(row.id, row.clinic_id, row.role),
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=not settings.is_dev_like,
        samesite="lax",
        path="/",
    )
    return {"ok": True}


@router.post("/logout")
async def logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(get_settings().session_cookie_name, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User, db: DB) -> dict[str, Any]:
    row = await db.get(UserRow, user.id)
    clinic = await db.get(Clinic, user.clinic_id)
    if row is None or clinic is None or not row.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return {
        "id": str(row.id),
        "email": row.email,
        "full_name": row.full_name,
        "role": row.role,
        "clinic": {
            "id": str(clinic.id),
            "name": clinic.name,
            "slug": clinic.slug,
            "timezone": clinic.timezone,
            "default_language": clinic.default_language,
        },
    }
