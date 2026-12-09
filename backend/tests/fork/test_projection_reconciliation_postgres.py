"""F-006 harness on PostgreSQL: the date windows, the P&L flag column and the closed-account subquery (#8)."""
from tests.fork._postgres_session import clean_db, session  # noqa: F401
from tests.fork.test_projection_reconciliation import sweep

# CI hands a whole test file to one worker (`--dist loadfile`), so this sweep is cut into part files
# (`test_projection_reconciliation_postgres_part<n>.py`), each running a slice of the components (D-052).
PARTS = 5

test_views_reconcile_on_postgres, test_views_reconcile_in_accrual_mode_on_postgres = sweep(1, PARTS)
