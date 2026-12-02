"""#86 on real PostgreSQL through Alembic: rolling the fork line back to f004 undoes every series still recognized
(the four installment fields cleared, so the rows do not linger as ordinary series), a series undone before stays as
it was, and after `upgrade heads` the rows are candidates again. A fresh database of its own; synthetic data."""

import os
import subprocess
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.fork import installment_recognition as recognition
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember

pytestmark = pytest.mark.asyncio

BACKEND = Path(__file__).resolve().parents[2]
FIELDS = "installment_number, total_installments, installment_total_amount, installment_series_id"


@pytest.fixture
def database_url():
    url = os.environ.get("POSTGRES_TEST_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("CI must supply POSTGRES_TEST_URL for PostgreSQL tests")
        pytest.skip("isolated PostgreSQL not configured")
    name = f"recognition_f005_{uuid.uuid4().hex[:12]}"
    admin = make_url(url).set(drivername="postgresql+asyncpg")
    yield admin, admin.set(database=name)


def _alembic(url, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=600,
    )
    assert done.returncode == 0, done.stderr[-4000:]


async def _admin(admin, sql: str) -> None:
    engine = create_async_engine(admin, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(text(sql))
    finally:
        await engine.dispose()


async def _seed(sessions) -> tuple[uuid.UUID, list[uuid.UUID], list[uuid.UUID]]:
    async with sessions() as session:
        user = User(id=uuid.uuid4(), email="migration@example.com", hashed_password="x", is_active=True,
                    is_superuser=False, is_verified=True)
        session.add(user)
        await session.flush()
        ws = Workspace(id=uuid.uuid4(), name="Synthetic", kind="personal", created_by_user_id=user.id,
                       default_currency="BRL", locale="pt-BR")
        session.add(ws)
        await session.flush()
        session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=ws.id, user_id=user.id, role="owner"))
        acc = Account(id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, name="Synthetic Card",
                      type="credit_card", balance=Decimal("0"), currency="BRL")
        session.add(acc)
        await session.flush()

        def rows(text_: str, numbers) -> list[Transaction]:
            return [
                Transaction(
                    id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id,
                    description=f"{text_} PARC {n:02d}/10", amount=Decimal("45.00"), amount_primary=Decimal("45.00"),
                    currency="BRL", date=date(2025, 2 + i, 8), type="debit", source="ofx", status="posted",
                )
                for i, n in enumerate(numbers, start=1)
            ]

        kept, undone = rows("Synthetic Store", (3, 4, 5)), rows("Synthetic Shop", (1, 2))
        session.add_all(kept + undone)
        await session.commit()
        return ws.id, [row.id for row in kept], [row.id for row in undone]


async def _fields(sessions, ids) -> list[tuple]:
    async with sessions() as session:
        found = await session.execute(
            text(f"SELECT {FIELDS} FROM transactions WHERE id = ANY(:ids) ORDER BY date"), {"ids": ids}
        )
        return [tuple(row) for row in found.all()]


async def test_downgrade_undoes_recognized_series_and_upgrade_proposes_them_again(database_url):
    admin, url = database_url
    await _admin(admin, f'CREATE DATABASE "{url.database}"')
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        _alembic(url, "upgrade", "heads")
        ws_id, kept, undone = await _seed(sessions)
        async with sessions() as session:
            applied = await recognition.apply(session, ws_id, kept)
            shop = await recognition.apply(session, ws_id, undone)
            await recognition.undo(session, ws_id, uuid.UUID(shop["series_id"]))
        assert [row[:3] for row in await _fields(sessions, kept)] == [(n, 10, Decimal("450.00")) for n in (3, 4, 5)]
        assert {row[3] for row in await _fields(sessions, kept)} == {uuid.UUID(applied["series_id"])}

        _alembic(url, "downgrade", "fork@f004")
        assert await _fields(sessions, kept) == [(None, None, None, None)] * 3
        assert await _fields(sessions, undone) == [(None, None, None, None)] * 2
        async with sessions() as session:
            table = await session.scalar(text("SELECT to_regclass('recognized_installment_series')"))
            versions = sorted((await session.execute(text("SELECT version_num FROM alembic_version"))).scalars())
        assert table is None and "f004" in versions and "f005" not in versions

        _alembic(url, "upgrade", "heads")
        async with sessions() as session:
            found = await recognition.preview(session, ws_id)
        assert sorted(sorted(c["apply_body"]["transaction_ids"]) for c in found["candidates"]) == sorted(
            [sorted(str(i) for i in kept), sorted(str(i) for i in undone)]
        )
        assert found["recognized"] == []
    finally:
        await engine.dispose()
        await _admin(admin, f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
