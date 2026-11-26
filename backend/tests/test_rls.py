"""Tenant isolation is enforced by Postgres, not only by application code."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_sessionmaker, tenant_session
from app.models import Call, Clinic, User
from tests.conftest import make_call


async def test_tenant_sees_only_its_own_rows(clinic: Clinic, other_clinic: Clinic) -> None:
    await make_call(clinic)
    await make_call(other_clinic)
    async with tenant_session(clinic.id) as s:
        calls = list(await s.scalars(select(Call)))
        assert {c.clinic_id for c in calls} == {clinic.id}
        clinics = list(await s.scalars(select(Clinic)))
        assert [c.id for c in clinics] == [clinic.id]
        users = list(await s.scalars(select(User)))
        assert users and all(u.clinic_id == clinic.id for u in users)


async def test_no_tenant_set_means_no_rows(clinic: Clinic) -> None:
    await make_call(clinic)
    async with get_sessionmaker()() as s:
        assert await s.scalar(select(func.count()).select_from(Call)) == 0
        assert await s.scalar(select(func.count()).select_from(Clinic)) == 0


async def test_cannot_write_into_another_clinic(clinic: Clinic, other_clinic: Clinic) -> None:
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(clinic.id) as s:
            s.add(Call(id=uuid4(), clinic_id=other_clinic.id, channel="web", language="en"))
            await s.flush()


async def test_app_role_is_not_owner_and_cannot_bypass(clinic: Clinic) -> None:
    async with get_sessionmaker()() as s:
        row = (
            await s.execute(
                text(
                    "SELECT current_user, rolbypassrls, rolsuper FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
        assert row == ("dentavoice_app", False, False)
