"""Part 3 of the #20 forced-rebuild sweeps on PostgreSQL (test_fx_reconciliation_postgres). Synthetic data."""
from tests.fork._postgres_session import clean_db, session  # noqa: F401
from tests.fork.test_fx_past_days import rebuild_always, sweep  # noqa: F401
from tests.fork.test_fx_reconciliation_postgres import PARTS

test_rebuilt_past_days_match_each_view, test_rebuilt_past_days_match_each_view_in_accrual_mode = sweep(3, PARTS)
