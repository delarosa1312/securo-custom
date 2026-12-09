"""The PostgreSQL session the `*_postgres*.py` sweeps run on, shared by their part files."""
import pytest
import pytest_asyncio


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test already starts in a fresh PostgreSQL schema."""
