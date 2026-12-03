"""#119 on real PostgreSQL through Alembic: f008 adds the two nullable columns, balances and appearance survive a
round trip, and rolling back to f007 drops only the columns. A fresh database of its own; synthetic data."""

import os
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytestmark = pytest.mark.asyncio

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def database_url():
    url = os.environ.get("POSTGRES_TEST_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("CI must supply POSTGRES_TEST_URL for PostgreSQL tests")
        pytest.skip("isolated PostgreSQL not configured")
    name = f"appearance_f008_{uuid.uuid4().hex[:12]}"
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


async def _columns(sessions) -> set[str]:
    async with sessions() as session:
        found = await session.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'accounts' "
            "AND column_name IN ('icon', 'color')"
        ))
        return set(found.scalars())


async def test_f008_up_down_up_keeps_balances(database_url):
    admin, url = database_url
    await _admin(admin, f'CREATE DATABASE "{url.database}"')
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        _alembic(url, "upgrade", "fork@f007")
        _alembic(url, "upgrade", "heads")
        assert await _columns(sessions) == {"icon", "color"}
        user_id, ws_id, account_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        async with sessions() as session:
            await session.execute(text(
                "INSERT INTO users (id, email, hashed_password, is_active, is_superuser, is_verified) "
                "VALUES (:u, 'f008@example.com', 'x', true, false, true)"), {"u": user_id})
            await session.execute(text(
                "INSERT INTO workspaces (id, name, kind, created_by_user_id, default_currency, locale) "
                "VALUES (:w, 'Synthetic', 'personal', :u, 'USD', 'en')"), {"w": ws_id, "u": user_id})
            await session.execute(text(
                "INSERT INTO accounts (id, user_id, workspace_id, name, type, balance, currency, icon, color) "
                "VALUES (:a, :u, :w, 'Synthetic', 'checking', 125.50, 'USD', 'piggy-bank', '#0F766E')"),
                {"a": account_id, "u": user_id, "w": ws_id})
            await session.commit()

        _alembic(url, "downgrade", "fork@f007")
        assert await _columns(sessions) == set()
        async with sessions() as session:
            balance = await session.scalar(text("SELECT balance FROM accounts WHERE id = :a"), {"a": account_id})
            versions = sorted((await session.execute(text("SELECT version_num FROM alembic_version"))).scalars())
        assert balance == Decimal("125.50") and "f007" in versions and "f008" not in versions

        _alembic(url, "upgrade", "heads")
        async with sessions() as session:
            row = (await session.execute(text("SELECT balance, icon, color FROM accounts WHERE id = :a"), {"a": account_id})).one()
        assert (row.balance, row.icon, row.color) == (Decimal("125.50"), None, None)
    finally:
        await engine.dispose()
        await _admin(admin, f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
