"""#20: the past days each view rebuilds per currency follow that view's own dates. Synthetic data only.

The rebuild runs only with a foreign currency in view; here it is forced on every F-006 component (one
currency, so the rate is 1 on every day) and every view must still give the harness's balances.
"""
from __future__ import annotations

import pytest

from app.fork import fx_projection_hooks
from tests.fork import test_projection_reconciliation as harness


@pytest.fixture
def rebuild_always(monkeypatch):
    monkeypatch.setattr(fx_projection_hooks, "_foreign", lambda currencies, primary: True)


# CI hands a whole test file to one worker (`--dist loadfile`), so this sweep is cut into part files
# (`test_fx_past_days_part<n>.py`), each running a slice of the components (D-052).
PARTS = 3


def sweep(part: int, parts: int):
    """The two forced-rebuild sweeps over slice `part` (1-based) of `parts`."""
    cases = list(harness.MOVES)[part - 1 :: parts]
    accrual = [c for c in harness.ACCRUAL_CASES if c in cases]

    @pytest.mark.parametrize("component", cases)
    @pytest.mark.parametrize("scope", ["all", "checking"])
    @pytest.mark.asyncio
    async def test_rebuilt_past_days_match_each_view(
        session, test_user, test_workspace, monkeypatch, rebuild_always, component, scope
    ):
        await harness._reconcile(session, test_user, test_workspace, monkeypatch, component, scope)

    @pytest.mark.parametrize("component", accrual)
    @pytest.mark.asyncio
    async def test_rebuilt_past_days_match_each_view_in_accrual_mode(
        session, test_user, test_workspace, monkeypatch, rebuild_always, component
    ):
        from app.services import admin_service

        await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
        await harness._reconcile(session, test_user, test_workspace, monkeypatch, component, "all", mode="accrual")

    return test_rebuilt_past_days_match_each_view, test_rebuilt_past_days_match_each_view_in_accrual_mode


test_rebuilt_past_days_match_each_view, test_rebuilt_past_days_match_each_view_in_accrual_mode = sweep(1, PARTS)
