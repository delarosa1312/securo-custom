"""Part 2 of test_projection_reconciliation's component sweeps. Synthetic data."""
from tests.fork.test_projection_reconciliation import PARTS, sweep

test_views_reconcile, test_views_reconcile_in_accrual_mode = sweep(2, PARTS)
