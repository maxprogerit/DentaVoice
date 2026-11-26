"""Seed demo data (synthetic only). Run: uv run python -m app.seed [--reset]

Creates the demo clinics from agent/clinics/*.yaml with practitioners and users:
  admin@<slug>.demo (admin) and frontdesk@<slug>.demo (front_desk), password SEED_PASSWORD
  (default "dentavoice-demo", dev only). Runs as the schema owner, so RLS does not apply.
"""

import argparse
import asyncio
import os
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.definition import ClinicTemplate, get_definition
from app.core.crypto import new_wrapped_dek
from app.core.security import hash_password
from app.db.session import get_owner_engine
from app.models import Clinic, Practitioner, User


async def provision_clinic(
    session: AsyncSession,
    template: ClinicTemplate,
    *,
    slug: str | None = None,
    language: str | None = None,
    password: str | None = None,
) -> Clinic:
    clinic = Clinic(
        id=uuid4(),
        slug=slug or template.slug,
        name=template.name,
        timezone=template.timezone,
        default_language=language or template.default_language,
        address=template.address,
        public_phone=template.public_phone,
        transfer_number=template.transfer_number,
        emergency_number=template.emergency_number,
        hours=template.hours,
        services=template.services,
        insurance_accepted=template.insurance_accepted,
        agent_overrides=template.agent_overrides,
        scheduling_provider="in_memory",
        wrapped_dek=new_wrapped_dek(),
    )
    session.add(clinic)
    await session.flush()
    for p in template.practitioners:
        session.add(Practitioner(id=uuid4(), clinic_id=clinic.id, name=p["name"]))
    if password:
        for role, local in (("admin", "admin"), ("front_desk", "frontdesk")):
            session.add(
                User(
                    id=uuid4(),
                    clinic_id=clinic.id,
                    email=f"{local}@{clinic.slug}.demo",
                    full_name=f"Demo {role.replace('_', ' ').title()}",
                    password_hash=hash_password(password),
                    role=role,
                )
            )
    await session.flush()
    return clinic


async def seed(reset: bool) -> list[UUID]:
    definition = get_definition()
    password = os.environ.get("SEED_PASSWORD", "dentavoice-demo")
    maker = async_sessionmaker(get_owner_engine(), expire_on_commit=False)
    created = []
    async with maker() as session, session.begin():
        for template in definition.clinic_templates.values():
            existing = await session.scalar(select(Clinic).where(Clinic.slug == template.slug))
            if existing and not reset:
                print(f"exists: {template.slug} (use --reset to recreate)")
                continue
            if existing:
                await session.execute(delete(Clinic).where(Clinic.id == existing.id))
                await session.flush()
            clinic = await provision_clinic(session, template, password=password)
            created.append(clinic.id)
            print(
                f"created: {clinic.slug}  admin@{clinic.slug}.demo / frontdesk@{clinic.slug}.demo"
            )
    if created:
        from app.demo_calls import seed_demo_calls

        await seed_demo_calls(created)
    return created


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="drop and recreate the demo clinics")
    asyncio.run(seed(parser.parse_args().reset))
