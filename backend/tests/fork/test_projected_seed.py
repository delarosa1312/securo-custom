"""#95: `projection_consistency.projected_seed` gives the calendar's balance for the day before its start.

Every harness component (F-006), both scopes, every harness date: the seed for the day after a date equals
the calendar's ending balance on that date. Synthetic data only.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.fork.projection_consistency import projected_seed
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata
from tests.fork import _projection_views as views
from tests.fork.test_projection_reconciliation import DATES, FROM_TOMORROW, MOVES

# Past days in another currency are rebuilt at each day's rate by the calendar (fx_projection_hooks.calendar_past),
# which a seed leaves to its caller (documented on `projected_seed`).
PAST_REBUILT = {"foreign_rate_moved"}


@pytest.mark.parametrize("component", list(MOVES))
@pytest.mark.parametrize("scope", ["all", "checking"])
@pytest.mark.asyncio
async def test_seed_is_the_calendar_balance_the_day_before(
    session, test_user, test_workspace, monkeypatch, component, scope,
):
    data.pin_today(monkeypatch)
    base = await pdata.build(session, test_user, test_workspace, component)
    account_ids = None if scope == "all" else [base.checking.id]
    wrong = []
    for on in DATES:
        if on <= data.TODAY and component in FROM_TOMORROW | PAST_REBUILT:
            continue
        want = await views.calendar(session, test_workspace, test_user, on, account_ids)
        seed = await projected_seed(
            session, test_workspace.id, on + timedelta(days=1), account_ids, test_user.primary_currency,
        )
        got = views.cents(seed.balance)
        if got != want:
            wrong.append(f"{on}: seed {got} != calendar {want}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.asyncio
async def test_seed_with_no_accounts_is_zero(session, test_user, test_workspace):
    seed = await projected_seed(session, test_workspace.id, data.TODAY, [], test_user.primary_currency)
    assert seed.balance == 0.0
    assert (seed.row_moves, seed.recurring_items, seed.recurring_moves, seed.claims) == ({}, [], {}, [])
