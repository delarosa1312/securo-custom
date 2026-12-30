"""What the review of the v0.28.0 sync found (#172, D-053). Synthetic data only; today is 2026-11-20."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.module_gate import require_module
from app.fork import discretionary_estimate as est
from app.fork import discretionary_estimate_service as estimate_service
from app.fork import ledger as ledger_service
from app.fork import provisions, recurring_series
from app.fork.api import recurring_lifecycle, recurring_transfers
from app.fork.month_flow import month_flow
from app.models.bank_connection import BankConnection
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.recurring_transaction import RecurringTransactionUpdate
from app.services import dashboard_service, recurring_transaction_service
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from app.services.module_service import ModuleId
from app.services.recurring_detection_service import dismiss_detected
from mcp_server.tool_modules import TOOL_MODULES
from tests.fork import _budget_data as data
from tests.fork.test_detected_recurring import _card, _detect, _monthly
from tests.fork.test_detected_recurring import checking, today  # noqa: F401  (fixtures)
from tests.fork.test_refund_rule import DEC, NOV, OCT
from tests.fork.test_refund_rule import world  # noqa: F401  (fixture)

D = Decimal
pytestmark = pytest.mark.asyncio


# --- Installments a connected card's balance already holds ---------------------


async def test_held_installments_are_not_an_exchange_rate_adjustment(world):  # noqa: F811
    w = world
    connection = await data.add(w.session, BankConnection(
        id=uuid.uuid4(), user_id=w.user.id, workspace_id=w.ws.id, provider="test", external_id="synthetic",
        institution_name="Synthetic Bank", credentials={}, status="active", created_at=datetime.now(timezone.utc),
    ))
    card = await data.account(
        w.session, w.user, w.ws, "Synthetic Card", acct_type="credit_card", connection_id=connection.id,
        credit_limit=D("5000"),
    )
    card.balance = D("600")
    for n, when in enumerate((date(2026, 11, 10), date(2026, 12, 10), date(2027, 1, 10)), 1):
        row = await data.txn(
            w.session, w.user, w.ws, card, "200", when, cat=w.shop, amount_primary="200",
            status="posted" if n == 1 else "pending", source="sync",
        )
        row.installment_number, row.total_installments = n, 3
        row.installment_purchase_date = date(2026, 11, 10)
    await w.session.commit()
    for month, other in ((NOV, -400), (DEC, 200), (date(2027, 1, 1), 200)):
        results = await month_flow(w.session, w.ws.id, w.user.id, month)
        assert (results.fx_adjustment, results.projected.other, results.projected.expenses) == (0, other, 200)
        assert results.closing == 400


# --- Linked refunds ------------------------------------------------------------


async def test_ledger_ignores_the_link_of_a_row_it_does_not_list(world):  # noqa: F811
    w = world
    closed = await data.account(w.session, w.user, w.ws, "Synthetic Old")
    purchase = await data.txn(w.session, w.user, w.ws, closed, "100", date(2026, 10, 5), cat=w.shop, amount_primary="100")
    await w.link(purchase, (await w.txn("100", date(2026, 11, 5), "credit", w.shop), "100"))
    closed.is_closed = True
    await w.session.commit()
    ledger = await ledger_service.build_ledger(w.session, w.ws.id, "BRL", start=OCT, end=NOV - timedelta(days=1), limit=50)
    assert (ledger.projected["expense"], ledger.projected["other"]) == (0, 0)


async def _provision(w, amount="500", day=date(2026, 11, 28)):
    rule = await data.recurring(w.session, w.user, w.ws, w.checking, amount, day, cat=w.shop)
    rule.is_provision = True
    await w.session.commit()
    return rule


@pytest.mark.parametrize("status", ["posted", "pending"])
async def test_provision_counts_a_linked_refund_in_the_purchases_month(world, status):  # noqa: F811
    w = world
    await _provision(w)
    october = await w.txn("400", date(2026, 10, 10), cat=w.shop)
    await w.txn("300", date(2026, 11, 5), cat=w.shop)
    refund = await w.txn("200", date(2026, 11, 8), "credit", w.shop, status=status)
    await w.link(october, (refund, "200"))
    card = await dashboard_service.get_summary(w.session, w.ws.id, w.user.id, month=NOV)
    assert card.projected_expenses_primary == 500


async def test_provision_counts_an_unlinked_refund_in_its_own_month(world):  # noqa: F811
    w = world
    rule = await _provision(w)
    await w.txn("300", date(2026, 11, 5), cat=w.shop)
    await w.txn("200", date(2026, 11, 8), "credit", w.shop)
    ledger = await provisions.load(w.session, w.ws.id, [rule], date(2026, 11, 21), DEC, date(2026, 11, 20))
    assert [(i.amount, i.used) for i in provisions.dated(rule, ledger, NOV, DEC)] == [(400, 100)]


async def _history(w, account_ids=None):
    async def convert(amount, amount_primary, currency, on):
        return amount_primary if amount_primary is not None else amount

    history = await estimate_service.read_history(
        w.session, w.ws.id, date(2026, 11, 20), date(2026, 9, 1),
        estimate_service.HistoryScope(account_ids=account_ids), await estimate_service.load_settings(w.session, w.ws.id),
        convert, (),
    )
    return [m.counted() for m in est.month_history(history.lines, [date(2026, 9, 1), OCT])]


async def test_estimate_counts_a_linked_refund_in_the_purchases_month(world):  # noqa: F811
    w = world
    purchase = await w.txn("300", date(2026, 9, 10), cat=w.shop)
    await w.txn("100", date(2026, 10, 10), cat=w.shop)
    refund = await w.txn("300", date(2026, 10, 15), "credit", w.shop)
    assert await _history(w) == [300, 0]
    await w.link(purchase, (refund, "300"))
    assert await _history(w) == [0, 100]
    assert await _history(w, [w.checking.id]) == [300, 0]  # filtered to accounts, both rows count whole


async def test_estimate_does_not_take_income_off_spending(world):  # noqa: F811
    w = world
    await w.txn("3000", date(2026, 10, 1), "credit", w.salary)
    await w.txn("50", date(2026, 10, 9), cat=w.salary)
    assert (await _history(w))[1] == 50


# --- Detected schedules ----------------------------------------------------------


async def _update(session, account, rec, **changes):
    return await recurring_transaction_service.update_recurring_transaction(
        session, rec.id, account.workspace_id, RecurringTransactionUpdate(**changes),
    )


async def _lines(session, account, name):
    forecast = await generate_cashflow_forecast(
        session, account.workspace_id, horizon_days=30, include_discretionary_burn=False,
    )
    return [e.split()[0] for p in forecast.daily_trajectory for e in p.events if name in e]


async def test_split_while_paused_resumes_from_today(session, checking, monkeypatch):  # noqa: F811
    await _monthly(session, checking, "Synthetic Streaming")
    (rec,) = await _detect(session, checking)
    changed = await recurring_series.change_from(
        session, checking.workspace_id, rec.id, date(2027, 3, 12),
        RecurringTransactionUpdate.model_validate({"amount": "90.00"}), preview=False,
    )
    await session.commit()
    data.pin_today(monkeypatch, date(2027, 2, 20))
    before = await _card(session, checking, date(2027, 2, 1))
    later = await _update(session, checking, changed.schedule, is_active=True)
    first = await session.get(RecurringTransaction, rec.id, populate_existing=True)
    assert (later.source, later.is_active) == ("detected", True)
    assert not first.is_active  # nothing left of it from today on
    assert await _card(session, checking, date(2027, 2, 1)) == before
    assert (await _card(session, checking, date(2027, 3, 1)))[1] == 90


@pytest.mark.parametrize("adjust,on,resumed,expected", [
    ("next_monday", date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 5)),  # due Monday the 7th: still to come
    ("previous_friday", date(2026, 12, 6), date(2026, 12, 5), date(2027, 1, 6)),  # was due Friday the 4th
])
async def test_resume_compares_the_day_it_is_due(session, checking, monkeypatch, adjust, on, resumed, expected):  # noqa: F811
    await _monthly(session, checking, "Synthetic Streaming")
    (rec,) = await _detect(session, checking)
    rec.weekend_adjustment, rec.next_occurrence, rec.start_date, rec.day_of_month = adjust, on, on, on.day
    await session.commit()
    data.pin_today(monkeypatch, resumed)
    assert (await _update(session, checking, rec, is_active=True)).next_occurrence == expected


@pytest.mark.parametrize("state", ["paused", "trash", "forever"])
async def test_predictive_forecast_leaves_out_what_is_not_running(session, checking, state):  # noqa: F811
    """Its charges count as ordinary spending instead: the money does not vanish."""
    async def burn():
        forecast = await generate_cashflow_forecast(session, checking.workspace_id, horizon_days=30)
        return sum(p.discretionary_burn for p in forecast.daily_trajectory)

    await _monthly(session, checking, "Synthetic Streaming")
    assert await _lines(session, checking, "Synthetic Streaming") == ["-80.00"]  # nothing detected it yet
    (rec,) = await _detect(session, checking)
    rec = await _update(session, checking, rec, is_active=True)
    assert await _lines(session, checking, "Synthetic Streaming") == ["-80.00"]
    assert await burn() == 0
    if state == "paused":
        await _update(session, checking, rec, is_active=False)
    elif state == "trash":
        rec.is_active, rec.deleted_at = False, datetime.now(timezone.utc)  # as the Delete action leaves it
    else:
        await dismiss_detected(session, rec)
        await session.delete(rec)
    await session.commit()
    assert await _lines(session, checking, "Synthetic Streaming") == []
    assert await burn() > 0


@pytest.mark.parametrize("split", [False, True])
async def test_predictive_forecast_counts_a_reviewed_schedule_once(session, checking, monkeypatch, split):  # noqa: F811
    await _monthly(session, checking, "Synthetic Streaming")
    (rec,) = await _detect(session, checking)
    if split:
        rec = (await recurring_series.change_from(
            session, checking.workspace_id, rec.id, date(2027, 1, 12),
            RecurringTransactionUpdate.model_validate({"amount": "95.00", "description": "Films"}), preview=False,
        )).schedule
        await session.commit()
        await _monthly(session, checking, "Synthetic Streaming", count=1, last=date(2026, 12, 12))
        data.pin_today(monkeypatch, date(2027, 1, 5))
        await _update(session, checking, rec, is_active=True)
    else:
        await _update(session, checking, rec, is_active=True, description="Films", amount=D("95"))
    assert await _lines(session, checking, "Films") == ["-95.00"]
    assert await _lines(session, checking, "Synthetic Streaming") == []


# --- The Recurring module ----------------------------------------------------------


async def test_fork_recurring_routes_and_tools_follow_the_module():
    for router in (recurring_lifecycle.router, recurring_transfers.router):
        gates = [getattr(d.dependency, "__qualname__", "") for d in router.dependencies]
        assert gates == ["require_module.<locals>.dependency"]
    named = {n for n in TOOL_MODULES if TOOL_MODULES[n] == ModuleId.RECURRING}
    assert {"propose_end_recurring", "list_overdue_occurrences", "propose_create_recurring_transfer"} <= named


async def test_a_workspace_without_the_module_gets_404(test_workspace, monkeypatch):
    from types import SimpleNamespace

    from app.core import module_gate

    monkeypatch.setattr(module_gate, "resolve_modules", lambda workspace: set())
    with pytest.raises(HTTPException) as refused:
        await require_module(ModuleId.RECURRING)(SimpleNamespace(workspace=test_workspace))
    assert refused.value.status_code == 404
