from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.agent.definition import AgentDefinition
from app.api.agent import get_simulator
from app.db.session import tenant_session
from app.main import create_app
from app.models import AuditLog, Clinic
from app.scheduling.memory import InMemoryProvider
from app.simulator.engine import Simulator
from app.simulator.llm import ScriptedLLM, text
from tests.conftest import TEST_PASSWORD, make_call

H = {"x-requested-with": "dentavoice"}


async def login(client: AsyncClient, clinic: Clinic, role: str = "admin") -> None:
    email = f"{'admin' if role == 'admin' else 'frontdesk'}@{clinic.slug}.demo"
    r = await client.post(
        "/api/auth/login", json={"email": email, "password": TEST_PASSWORD}, headers=H
    )
    assert r.status_code == 200, r.text
    assert "httponly" in r.headers["set-cookie"].lower()


async def test_login_me_logout(client: AsyncClient, clinic: Clinic) -> None:
    assert (await client.get("/api/auth/me")).status_code == 401
    await login(client, clinic)
    me = (await client.get("/api/auth/me")).json()
    assert me["role"] == "admin" and me["clinic"]["name"] == clinic.name
    await client.post("/api/auth/logout", headers=H)
    client.cookies.clear()
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_wrong_password_and_csrf(client: AsyncClient, clinic: Clinic) -> None:
    r = await client.post(
        "/api/auth/login",
        json={"email": f"admin@{clinic.slug}.demo", "password": "nope"},
        headers=H,
    )
    assert r.status_code == 401
    r = await client.post(
        "/api/auth/login", json={"email": f"admin@{clinic.slug}.demo", "password": TEST_PASSWORD}
    )
    assert r.status_code == 403  # missing CSRF header


async def test_front_desk_cannot_change_settings_or_use_test_agent(
    client: AsyncClient, clinic: Clinic
) -> None:
    await login(client, clinic, role="front_desk")
    current = (await client.get("/api/clinic")).json()
    assert (await client.put("/api/clinic", json=current, headers=H)).status_code == 403
    assert (await client.post("/api/agent/sessions", json={}, headers=H)).status_code == 403
    assert (await client.get("/api/users")).status_code == 403


async def test_call_detail_is_audited_and_isolated(
    client: AsyncClient, clinic: Clinic, other_clinic: Clinic
) -> None:
    mine = await make_call(clinic)
    theirs = await make_call(other_clinic)
    await login(client, clinic, role="front_desk")
    assert (await client.get(f"/api/calls/{mine.id}")).status_code == 200
    assert (await client.get(f"/api/calls/{theirs.id}")).status_code == 404
    listed = (await client.get("/api/calls")).json()
    assert [c["id"] for c in listed["items"]] == [str(mine.id)]
    async with tenant_session(clinic.id) as s:
        audits = await s.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == "transcript.view")
        )
        assert audits == 1


async def test_settings_validation(client: AsyncClient, clinic: Clinic) -> None:
    await login(client, clinic)
    current = (await client.get("/api/clinic")).json()
    bad = {**current, "hours": {"mon": [["18:00", "09:00"]]}, "default_language": "xx"}
    r = await client.put("/api/clinic", json=bad, headers=H)
    assert r.status_code == 422
    good = {
        **current,
        "insurance_accepted": ["Delta Dental"],
        "agent_overrides": ["  Parking is free  "],
    }
    r = await client.put("/api/clinic", json=good, headers=H)
    assert r.status_code == 200 and r.json()["agent_overrides"] == ["Parking is free"]


async def test_validation_errors_do_not_echo_input(client: AsyncClient, clinic: Clinic) -> None:
    await login(client, clinic)
    r = await client.post("/api/calls/search", json={"q": "x" * 500}, headers=H)
    assert r.status_code == 422 and "xxxx" not in r.text


async def test_simulator_over_http(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    from httpx import ASGITransport

    app = create_app()
    app.dependency_overrides[get_simulator] = lambda: Simulator(
        definition, ScriptedLLM(lambda _m: text("Happy to help."))
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        await login(c, clinic)
        started = (await c.post("/api/agent/sessions", json={"language": "en"}, headers=H)).json()
        turn = (
            await c.post(
                f"/api/agent/sessions/{started['call_id']}/messages", json={"text": "hi"}, headers=H
            )
        ).json()
        assert turn["reply"] == "Happy to help." and turn["error"] is None
        assert (
            await c.post(f"/api/agent/sessions/{started['call_id']}/end", headers=H)
        ).status_code == 200
        detail = (await c.get(f"/api/calls/{started['call_id']}")).json()
        assert detail["outcome"] == "no_action" and detail["transcript"][1]["text"] == "hi"


@pytest.mark.parametrize("path", ["/api/calls", "/api/overview", "/api/callbacks", "/api/clinic"])
async def test_endpoints_require_login(client: AsyncClient, path: str) -> None:
    r: Any = await client.get(path)
    assert r.status_code == 401
