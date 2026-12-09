"""Part 2 of test_discretionary_estimate_reconciliation's reconcile sweep. Synthetic data."""
from tests.fork.test_discretionary_estimate_reconciliation import PARTS, sweep

test_views_without_the_estimate_still_reconcile = sweep(2, PARTS)
