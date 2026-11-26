"""Shared pytest fixtures.

Spring analogue: fixtures are like @BeforeEach/@BeforeAll setup methods, but injected by
parameter name. `client` here is the equivalent of MockMvc: it calls the app in-process,
no network. Tests use the real Postgres from docker compose (or the CI service container).
"""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
