"""Async SQLAlchemy engines and sessions.

Spring analogue: get_session() is like an injected, request-scoped EntityManager.
FastAPI's Depends(...) is the DI mechanism; the session is closed when the request ends.

Two engines:
- app engine (DATABASE_URL, role dentavoice_app): subject to Row Level Security. All request
  handling uses it, inside `tenant_session(clinic_id)`.
- owner engine (MIGRATIONS_DATABASE_URL): bypasses RLS. Only seed scripts and tests use it.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def get_owner_engine() -> AsyncEngine:
    return create_async_engine(get_settings().migrations_database_url, pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """A session with no tenant set: RLS hides every tenant row. Use for health checks and the
    SECURITY DEFINER lookup functions only."""
    async with get_sessionmaker()() as session:
        yield session


@asynccontextmanager
async def tenant_session(clinic_id: UUID) -> AsyncIterator[AsyncSession]:
    """One transaction scoped to a clinic. Spring analogue: @Transactional plus a Hibernate
    tenant filter, except the filter is enforced by Postgres RLS, not by the ORM."""
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            text("SELECT set_config('app.clinic_id', :cid, true)"), {"cid": str(clinic_id)}
        )
        yield session
