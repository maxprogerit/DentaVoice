"""Shared pytest fixtures.

Spring analogue: fixtures are like @BeforeEach/@BeforeAll setup methods, but injected by
parameter name. `client` is the equivalent of MockMvc: it calls the app in-process, no network.
Tests use the real Postgres from docker compose (or the CI service container), because RLS,
exclusion constraints and tstzrange do not exist in SQLite.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.definition import AgentDefinition, get_definition
from app.db.session import get_owner_engine, tenant_session
from app.main import create_app
from app.models import Call, Clinic
from app.scheduling.factory import override_provider
from app.scheduling.memory import InMemoryProvider
from app.seed import provision_clinic

# Monday 2027-01-04 15:00 UTC = 10:00 in New York (Bright Smile is open 08:00-17:00).
MONDAY_10AM_NY = datetime(2027, 1, 4, 15, 0, tzinfo=UTC)
TEST_PASSWORD = "correct horse battery staple"  # noqa: S105 - test fixture


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture(scope="session")
def definition() -> AgentDefinition:
    return get_definition()


async def _provision(template_slug: str, language: str | None = None) -> Clinic:
    maker = async_sessionmaker(get_owner_engine(), expire_on_commit=False)
    template = get_definition().clinic_templates[template_slug]
    async with maker() as s, s.begin():
        return await provision_clinic(
            s, template, slug=f"t-{uuid4().hex[:10]}", language=language, password=TEST_PASSWORD
        )


async def _drop(clinic: Clinic) -> None:
    maker = async_sessionmaker(get_owner_engine(), expire_on_commit=False)
    async with maker() as s, s.begin():
        await s.execute(delete(Clinic).where(Clinic.id == clinic.id))
    override_provider(clinic.id, None)


@pytest.fixture
async def clinic() -> AsyncIterator[Clinic]:
    c = await _provision("bright-smile")
    yield c
    await _drop(c)


@pytest.fixture
async def other_clinic() -> AsyncIterator[Clinic]:
    c = await _provision("sonrisa")
    yield c
    await _drop(c)


@pytest.fixture
def calendar(clinic: Clinic) -> InMemoryProvider:
    provider = InMemoryProvider()
    override_provider(clinic.id, provider)
    return provider


async def make_call(clinic: Clinic, channel: str = "simulator", language: str = "en") -> Call:
    async with tenant_session(clinic.id) as s:
        call = Call(
            id=uuid4(),
            clinic_id=clinic.id,
            channel=channel,
            language=language,
            started_at=MONDAY_10AM_NY,
        )
        s.add(call)
    return call
