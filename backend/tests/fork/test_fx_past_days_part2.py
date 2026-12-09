"""Part 2 of test_fx_past_days' forced-rebuild sweeps. Synthetic data."""
from tests.fork.test_fx_past_days import PARTS, rebuild_always, sweep  # noqa: F401

test_rebuilt_past_days_match_each_view, test_rebuilt_past_days_match_each_view_in_accrual_mode = sweep(2, PARTS)
