"""#20 on PostgreSQL: the past-day rate query (correlated subqueries), the per-currency rebuild. Synthetic data."""
import pytest
import pytest_asyncio

from tests.fork.test_fx_past_days import (  # noqa: F401  (collected here with the PostgreSQL session)
    rebuild_always,
    test_rebuilt_past_days_match_each_view,
    test_rebuilt_past_days_match_each_view_in_accrual_mode,
)
from tests.fork.test_fx_reconciliation import (  # noqa: F401
    test_every_view_gives_the_same_balance_for_the_same_day,
    test_items_and_totals_show_future_money_at_todays_rate,
    test_accrual_card_purchase_billed_after_today_leaves_at_todays_rate,
    test_accrual_usd_purchase_on_a_brl_card_moves_the_cash_by_its_account_amount,
    test_overdue_pending_usd_row_on_a_brl_account_moves_it_by_its_account_amount,
    test_single_currency_workspace_answers_as_before,
)


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test already starts in a fresh PostgreSQL schema."""
