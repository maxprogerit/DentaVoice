from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, Admin
from app.core.security import hash_password
from app.models import User

router = APIRouter(prefix="/api/users", tags=["users"])


class UserIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=320)
    full_name: str = Field(default="", max_length=200)
    role: Literal["admin", "front_desk"]
    password: str = Field(min_length=12, max_length=200)


class UserPatch(BaseModel):
    role: Literal["admin", "front_desk"] | None = None
    is_active: bool | None = None


def _out(u: User) -> dict[str, Any]:
    return {
        "id": str(u.id),
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role,
        "is_active": u.is_active,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


@router.get("")
async def list_users(admin: Admin, db: DB) -> dict[str, Any]:
    return {"items": [_out(u) for u in await db.scalars(select(User).order_by(User.email))]}


@router.post("", status_code=201)
async def create_user(body: UserIn, admin: Admin, db: DB) -> dict[str, Any]:
    user = User(
        id=uuid4(),
        clinic_id=admin.clinic_id,
        email=body.email.lower(),
        full_name=body.full_name,
        role=body.role,
        password_hash=hash_password(body.password),
    )
    try:
        async with db.begin_nested():
            db.add(user)
            await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "email already in use") from exc
    return _out(user)


@router.patch("/{user_id}")
async def update_user(user_id: UUID, body: UserPatch, admin: Admin, db: DB) -> dict[str, Any]:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "not found")
    if user.id == admin.id and (body.role == "front_desk" or body.is_active is False):
        raise HTTPException(400, "you cannot demote or deactivate yourself")
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    return _out(user)
