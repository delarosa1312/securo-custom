"""#20 on PostgreSQL: the past-day rate query (correlated subqueries), the per-currency rebuild. Synthetic data."""
from tests.fork._postgres_session import clean_db, session  # noqa: F401
from tests.fork.test_fx_past_days import rebuild_always, sweep  # noqa: F401
from tests.fork.test_fx_reconciliation import (  # noqa: F401
    test_every_view_gives_the_same_balance_for_the_same_day,
    test_items_and_totals_show_future_money_at_todays_rate,
    test_accrual_card_purchase_billed_after_today_leaves_at_todays_rate,
    test_accrual_usd_purchase_on_a_brl_card_moves_the_cash_by_its_account_amount,
    test_overdue_pending_usd_row_on_a_brl_account_moves_it_by_its_account_amount,
    test_single_currency_workspace_answers_as_before,
)


# CI hands a whole test file to one worker (`--dist loadfile`), so this sweep is cut into part files
# (`test_fx_reconciliation_postgres_part<n>.py`), each running a slice of the components (D-052).
PARTS = 5

test_rebuilt_past_days_match_each_view, test_rebuilt_past_days_match_each_view_in_accrual_mode = sweep(1, PARTS)
