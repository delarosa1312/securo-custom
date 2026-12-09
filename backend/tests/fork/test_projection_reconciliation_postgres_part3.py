"""Part 3 of the F-006 harness on PostgreSQL (test_projection_reconciliation_postgres). Synthetic data."""
from tests.fork._postgres_session import clean_db, session  # noqa: F401
from tests.fork.test_projection_reconciliation import sweep
from tests.fork.test_projection_reconciliation_postgres import PARTS

test_views_reconcile_on_postgres, test_views_reconcile_in_accrual_mode_on_postgres = sweep(3, PARTS)
