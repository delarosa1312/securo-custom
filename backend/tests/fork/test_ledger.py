"""Transactions ledger (#97, D-036): opening, running balance, totals, states, paging, REST and MCP.

Synthetic data only. Today is pinned to 2026-11-20.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.fork import ledger as service
from app.fork import projection_consistency
from app.fork import ledger_calc as calc
from app.fork.models import RecurringOccurrence
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.transaction_calendar_service import get_transaction_calendar
from mcp_server.auth import CallContext
from mcp_server.tools.fork_ledger import get_ledger as mcp_get_ledger
from tests.fork import _budget_data as data

URL = "/api/transactions/ledger"
D = Decimal
DEC = (date(2026, 12, 1), date(2026, 12, 31))
NOV = (date(2026, 11, 1), date(2026, 11, 30))


# Q52 (#95) lands in another pull request; until it is on this branch the calendar does not count overdue
# occurrences yet, so the tests that hold the ledger to it wait for it.
needs_q52 = pytest.mark.skipif(
    not hasattr(projection_consistency, "overdue_occurrences"), reason="needs #95 Q52 (overdue occurrences counted)",
)

@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _opened(session, user, ws, name, opening="0", acct_type="checking"):
    acct = await data.account(session, user, ws, name, acct_type=acct_type)
    if D(opening):
        await data.txn(session, user, ws, acct, opening, date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _transfer_rule(session, user, ws, source, dest, amount, when):
    return await data.add(session, RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=source.id,
        destination_account_id=dest.id, description="Synthetic savings transfer", amount=D(amount),
        currency=source.currency, type="debit", frequency="monthly", day_of_month=when.day,
        start_date=when, is_active=True, next_occurrence=when,
    ))


async def _pair(session, user, ws, source, dest, amount, when, status="posted"):
    pair = uuid.uuid4()
    out = await data.txn(session, user, ws, source, amount, when, "debit", status=status)
    into = await data.txn(session, user, ws, dest, amount, when, "credit", status=status)
    out.transfer_pair_id = into.transfer_pair_id = pair
    await session.commit()
    return out, into


async def _scenario_a(session, user, ws):
    """Opening 1,000; salary 2,500; card installment 600; household 400; savings transfer 200; subscription 50."""
    checking = await _opened(session, user, ws, "Synthetic Checking", "1000")
    card = await _opened(session, user, ws, "Synthetic Card", acct_type="credit_card")
    savings = await _opened(session, user, ws, "Synthetic Savings")
    household = await data.category(session, user, ws, "Synthetic Household")
    await data.recurring(session, user, ws, checking, "2500", date(2026, 12, 5), txn_type="credit")
    parcel = await data.txn(session, user, ws, card, "600", date(2026, 12, 10), status="pending")
    parcel.installment_number, parcel.total_installments = 3, 10
    await session.commit()
    await data.txn(session, user, ws, checking, "400", date(2026, 12, 12), cat=household, status="pending")
    await _transfer_rule(session, user, ws, checking, savings, "200", date(2026, 12, 15))
    await data.recurring(session, user, ws, card, "50", date(2026, 12, 20))
    return checking, card, savings


async def _ledger(session, ws, accounts=None, span=DEC, **kw):
    kw.setdefault("limit", 500)
    return await service.build_ledger(
        session, ws.id, "BRL", start=span[0], end=span[1],
        account_ids=[a.id for a in accounts] if accounts is not None else None, **kw,
    )


def _adds_up(f: dict) -> bool:
    return f["closing"] == (
        f["opening"] + f["income"] - f["expense"] + f["transfers_in"] - f["transfers_out"]
        + f["transfers_internal"] + f["other"] + f["adjustment"]
    ) and f["net"] == f["closing"] - f["opening"]


def _day_ends(ledger, span) -> dict[date, Decimal]:
    out, running = {}, ledger.projected["opening"]
    by_day = {}
    for row in ledger.rows:
        by_day[row.day] = row.running_projected
    for day in calc.days(*span):
        running = by_day.get(day, running)
        out[day] = running
    return out


# --- scenario A ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scenario_a_spending_accounts(session, test_user, test_workspace, today):
    checking, card, _ = await _scenario_a(session, test_user, test_workspace)
    ledger = await _ledger(session, test_workspace, [checking, card])

    p = ledger.projected
    assert (p["opening"], p["closing"]) == (D("1000.00"), D("2250.00"))
    assert (p["income"], p["expense"], p["transfers_out"], p["transfers_in"]) == (D("2500"), D("1050"), D("200"), D("0"))
    assert _adds_up(p)
    assert ledger.rows[-1].running_projected == p["closing"]
    assert [r.state for r in ledger.rows] == [
        "projected_recurring", "pending_future", "pending_future", "projected_recurring", "projected_recurring",
    ]
    transfer = next(r for r in ledger.rows if r.transfer)
    assert (transfer.direction, transfer.effect) == ("out", D("-200.00"))
    parcel = next(r for r in ledger.rows if r.total_installments)
    assert (parcel.installment_number, parcel.total_installments) == (3, 10)
    assert not [r for r in ledger.rows if r.kind == "adjustment"]
    # Nothing is confirmed in a future month: confirmed stays at today's posted balance.
    assert ledger.confirmed["opening"] == ledger.confirmed["closing"] == D("1000.00")


@pytest.mark.asyncio
async def test_scenario_a_with_savings(session, test_user, test_workspace, today):
    checking, card, savings = await _scenario_a(session, test_user, test_workspace)
    ledger = await _ledger(session, test_workspace, [checking, card, savings])

    p = ledger.projected
    assert p["closing"] == D("2450.00")
    assert (p["transfers_out"], p["transfers_in"], p["transfers_internal"]) == (D("0"), D("0"), D("0"))
    legs = [r for r in ledger.rows if r.transfer]
    assert sorted(r.effect for r in legs) == [D("-200.00"), D("200.00")]
    assert {r.direction for r in legs} == {"internal"}
    assert {r.counterpart_name for r in legs} == {"Synthetic Checking", "Synthetic Savings"}
    assert _adds_up(p)
    by_account = {a["name"]: a for a in ledger.accounts}
    assert by_account["Synthetic Savings"]["closing_projected"] == D("200.00")
    assert sum(a["closing_projected"] for a in ledger.accounts) == p["closing"]


@pytest.mark.parametrize("scope", ["all", "spending", "checking"])
@pytest.mark.asyncio
async def test_ledger_equals_calendar_every_day(session, test_user, test_workspace, today, scope):
    await _equals_calendar(session, test_user, test_workspace, scope, overdue_occurrences=False)


@needs_q52
@pytest.mark.parametrize("scope", ["all", "spending", "checking"])
@pytest.mark.asyncio
async def test_ledger_equals_calendar_with_overdue_occurrences(session, test_user, test_workspace, today, scope):
    await _equals_calendar(session, test_user, test_workspace, scope, overdue_occurrences=True)


async def _equals_calendar(session, test_user, test_workspace, scope, *, overdue_occurrences):
    checking, card, savings = await _scenario_a(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, checking, "30", date(2026, 11, 10), status="pending")
    await data.txn(session, test_user, test_workspace, checking, "120", date(2026, 11, 5))
    await _pair(session, test_user, test_workspace, checking, savings, "75", date(2026, 11, 12))
    if overdue_occurrences:
        # Not rows (Q52): a bill, and a transfer schedule's two legs.
        await data.recurring(session, test_user, test_workspace, checking, "80", date(2026, 11, 15))
        move = await data.recurring(session, test_user, test_workspace, checking, "40", date(2026, 11, 8))
        move.destination_account_id = savings.id
        await session.commit()
    accounts = {"all": None, "spending": [checking, card], "checking": [checking]}[scope]
    for month, span in ((date(2026, 11, 1), NOV), (date(2026, 12, 1), DEC)):
        ledger = await _ledger(session, test_workspace, accounts, span)
        cal = await get_transaction_calendar(
            session, test_workspace.id, test_user.id, month=month,
            account_ids=[a.id for a in accounts] if accounts else None, date_basis="bank",
        )
        ends = _day_ends(ledger, span)
        for day in cal.days:
            if day.in_month:
                assert ends[day.date] == D(str(day.ending_balance)).quantize(calc.CENT), day.date
        assert not [r for r in ledger.rows if r.kind == "adjustment"]
        assert _adds_up(ledger.projected) and _adds_up(ledger.confirmed)


# --- overdue, confirmed ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_overdue_pending_counts_tomorrow_with_its_due_date(session, test_user, test_workspace, today):
    checking = await _opened(session, test_user, test_workspace, "Synthetic Checking", "1000")
    await data.txn(session, test_user, test_workspace, checking, "30", date(2026, 10, 28), status="pending")
    await data.txn(session, test_user, test_workspace, checking, "20", date(2026, 11, 10), status="pending")
    await data.txn(session, test_user, test_workspace, checking, "100", date(2026, 11, 3))

    ledger = await _ledger(session, test_workspace, span=NOV)
    overdue = [r for r in ledger.rows if r.state == "pending_overdue"]
    assert [(r.day, r.due_date, r.effect) for r in overdue] == [
        (date(2026, 11, 21), date(2026, 10, 28), D("-30.00")),
        (date(2026, 11, 21), date(2026, 11, 10), D("-20.00")),
    ]
    assert ledger.projected["closing"] == D("850.00")
    assert ledger.confirmed["closing"] == D("900.00")  # posted only, at today
    assert all(r.confirmed_effect == 0 for r in overdue)

    # A range that ends before tomorrow lists the row on its date, moving nothing yet.
    early = await _ledger(session, test_workspace, span=(date(2026, 11, 1), date(2026, 11, 15)))
    row = next(r for r in early.rows if r.state == "pending_overdue")
    assert (row.day, row.effect, row.counts_from) == (date(2026, 11, 10), D("0"), date(2026, 11, 21))
    assert early.projected["closing"] == D("900.00")

    # A later month carries both in its opening: counted once.
    later = await _ledger(session, test_workspace)
    assert later.projected["opening"] == D("850.00")
    assert not [r for r in later.rows if r.state == "pending_overdue"]


@needs_q52
@pytest.mark.asyncio
async def test_overdue_and_skipped_occurrences_are_listed(session, test_user, test_workspace, today):
    from app.fork import recurring_lifecycle

    checking = await _opened(session, test_user, test_workspace, "Synthetic Checking", "1000")
    rule = await data.recurring(session, test_user, test_workspace, checking, "80", date(2026, 11, 15))
    await recurring_lifecycle.skip(session, test_workspace.id, rule.id, date(2026, 12, 15))
    await session.commit()

    # Q52 (#95): not a row, due 11-15, today 11-20: it moves the balance tomorrow, where its row sits.
    nov = await _ledger(session, test_workspace, span=NOV)
    row = next(r for r in nov.rows if r.state == "overdue_occurrence")
    assert (row.day, row.due_date, row.nominal_date, row.recurring_id, row.effect) == (
        date(2026, 11, 21), date(2026, 11, 15), date(2026, 11, 15), rule.id, D("-80.00"),
    )
    assert not [r for r in nov.rows if r.kind == "adjustment"]
    assert nov.projected["closing"] == D("920.00")
    # A range that ends before tomorrow lists it on its due date, moving nothing in it.
    early = await _ledger(session, test_workspace, span=(date(2026, 11, 1), date(2026, 11, 15)))
    row = next(r for r in early.rows if r.state == "overdue_occurrence")
    assert (row.day, row.effect, row.counts_from) == (date(2026, 11, 15), D("0"), date(2026, 11, 21))
    dec = await _ledger(session, test_workspace)
    assert not [r for r in dec.rows if r.state == "overdue_occurrence"]
    assert dec.projected["opening"] == D("920.00")
    skipped = next(r for r in dec.rows if r.state == "skipped")
    assert (skipped.day, skipped.effect, skipped.nominal_date) == (date(2026, 12, 15), D("0"), date(2026, 12, 15))
    assert dec.projected["closing"] == dec.projected["opening"]


@needs_q52
@pytest.mark.asyncio
async def test_overdue_occurrence_on_a_bank_account_moves_nothing(session, test_user, test_workspace, today):
    from app.models.bank_connection import BankConnection

    conn = await data.add(session, BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, provider="test",
        external_id="synthetic", institution_name="Synthetic Bank", credentials={}, status="active",
        created_at=datetime.now(timezone.utc),
    ))
    bank = await data.account(session, test_user, test_workspace, "Synthetic Bank", connection_id=conn.id)
    rule = await data.recurring(session, test_user, test_workspace, bank, "80", date(2026, 11, 15))
    await session.commit()

    nov = await _ledger(session, test_workspace, span=NOV)
    row = next(r for r in nov.rows if r.state == "overdue_occurrence")
    assert (row.day, row.effect, row.counts_from, row.recurring_id) == (date(2026, 11, 15), D("0"), None, rule.id)
    assert not [r for r in nov.rows if r.kind == "adjustment"]
    assert nov.projected["closing"] == nov.projected["opening"]


# --- transfers, refunds -------------------------------------------------------------------------


@pytest.mark.parametrize("selected, direction, closing_move", [
    ("both", "internal", D("0")), ("source", "out", D("-300")), ("destination", "in", D("300")), ("neither", None, D("0")),
])
@pytest.mark.asyncio
async def test_transfer_against_the_selection(session, test_user, test_workspace, today, selected, direction, closing_move):
    checking = await _opened(session, test_user, test_workspace, "Synthetic Checking", "1000")
    savings = await _opened(session, test_user, test_workspace, "Synthetic Savings", "500")
    card = await _opened(session, test_user, test_workspace, "Synthetic Card", acct_type="credit_card")
    await _pair(session, test_user, test_workspace, checking, savings, "300", date(2026, 11, 10))
    accounts = {"both": [checking, savings], "source": [checking], "destination": [savings], "neither": [card]}[selected]

    ledger = await _ledger(session, test_workspace, accounts, NOV)
    legs = [r for r in ledger.rows if r.transfer]
    assert {r.direction for r in legs} == ({direction} if direction else set())
    p = ledger.projected
    assert p["closing"] - p["opening"] == closing_move
    assert p["income"] == p["expense"] == 0
    assert p["transfers_in"] == max(closing_move, D(0)) and p["transfers_out"] == max(-closing_move, D(0))


@pytest.mark.asyncio
async def test_refund_nets_the_category_expense(session, test_user, test_workspace, today):
    checking = await _opened(session, test_user, test_workspace, "Synthetic Checking", "1000")
    food = await data.category(session, test_user, test_workspace, "Synthetic Restaurants")
    salary = await data.category(session, test_user, test_workspace, "Synthetic Salary")
    await data.txn(session, test_user, test_workspace, checking, "100", date(2026, 11, 4), cat=food)
    await data.txn(session, test_user, test_workspace, checking, "30", date(2026, 11, 6), "credit", cat=food)
    await data.txn(session, test_user, test_workspace, checking, "900", date(2026, 11, 5), "credit", cat=salary)
    await data.txn(session, test_user, test_workspace, checking, "15", date(2026, 11, 7))  # uncategorized

    p = (await _ledger(session, test_workspace, span=NOV)).projected
    assert (p["income"], p["expense"]) == (D("900"), D("85"))
    assert p["closing"] == D("1815.00") and _adds_up(p)


@pytest.mark.asyncio
async def test_split_row_and_excluded_row(session, test_user, test_workspace, today):
    checking = await _opened(session, test_user, test_workspace, "Synthetic Checking", "1000")
    food = await data.category(session, test_user, test_workspace, "Synthetic Groceries")
    invest = await data.category(session, test_user, test_workspace, "Synthetic Investments", treat_as_transfer=True)
    await data.split_txn(session, test_user, test_workspace, checking, date(2026, 11, 9), [(food, "60"), (invest, "40")])
    kept_out = await data.txn(session, test_user, test_workspace, checking, "25", date(2026, 11, 11))
    kept_out.exclude_from_pnl = True
    await session.commit()

    p = (await _ledger(session, test_workspace, span=NOV)).projected
    assert (p["expense"], p["transfers_out"], p["other"]) == (D("60"), D("40"), D("-25"))
    assert _adds_up(p)


@pytest.mark.asyncio
async def test_split_line_in_an_ignored_category_is_other(session, test_user, test_workspace, today):
    checking = await _opened(session, test_user, test_workspace, "Synthetic Checking", "1000")
    food = await data.category(session, test_user, test_workspace, "Synthetic Groceries")
    hidden = await data.category(session, test_user, test_workspace, "Synthetic Hidden", is_ignored=True)
    await data.split_txn(session, test_user, test_workspace, checking, date(2026, 11, 9), [(food, "60"), (hidden, "40")])
    await session.commit()

    ledger = await _ledger(session, test_workspace, span=NOV)
    p = ledger.projected
    assert (p["expense"], p["other"]) == (D("60"), D("-40"))
    assert _adds_up(p)


# --- order, paging, filters (scenario G) --------------------------------------------------------


async def _busy_day(session, user, ws):
    checking = await _opened(session, user, ws, "Synthetic Checking", "1000")
    food = await data.category(session, user, ws, "Synthetic Groceries")
    base = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    for n, (amount, kind, status) in enumerate([
        ("10", "debit", "posted"), ("20", "debit", "pending"), ("30", "credit", "posted"),
        ("40", "debit", "posted"), ("50", "debit", "pending"),
    ]):
        row = await data.txn(session, user, ws, checking, amount, date(2026, 11, 25), kind,
                             cat=food if n % 2 else None, status=status)
        row.created_at = base + timedelta(minutes=5 - n)  # created in reverse
        row.description = f"Synthetic row {n}"
    await data.recurring(session, user, ws, checking, "60", date(2026, 11, 25))
    await session.commit()
    return checking


@pytest.mark.asyncio
async def test_same_day_order_is_deterministic_and_pages_join(session, test_user, test_workspace, today):
    await _busy_day(session, test_user, test_workspace)
    full = await _ledger(session, test_workspace, span=NOV)
    keys = [r.key for r in full.rows]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    same_day = [r for r in full.rows if r.day == date(2026, 11, 25)]
    assert [r.status for r in same_day] == ["posted", "posted", "posted", "pending", "pending", "projected"]
    assert [r.description for r in same_day[:2]] == ["Synthetic row 3", "Synthetic row 2"]

    for order in ("asc", "desc"):
        joined, cursor = [], None
        while True:
            chunk = await _ledger(session, test_workspace, span=NOV, limit=2, cursor=cursor, order=order)
            joined += [r.key_str for r in chunk.rows]
            assert chunk.projected == full.projected
            cursor = chunk.next_cursor
            if cursor is None:
                break
        expected = [r.key_str for r in full.rows]
        assert joined == (expected if order == "asc" else expected[::-1])


@pytest.mark.asyncio
async def test_filters_hide_rows_and_keep_balances(session, test_user, test_workspace, today):
    await _busy_day(session, test_user, test_workspace)
    full = await _ledger(session, test_workspace, span=NOV)
    running = {r.key_str: r.running_projected for r in full.rows}
    for filters in (
        calc.Filters(q="row 3"), calc.Filters(status="pending"), calc.Filters(recurring=True),
        calc.Filters(type="credit"), calc.Filters(states=frozenset({"projected_recurring"})),
    ):
        shown = await _ledger(session, test_workspace, span=NOV, filters=filters)
        assert shown.projected == full.projected and shown.confirmed == full.confirmed
        assert 0 < shown.total_rows < len(full.rows)
        assert shown.hidden_rows == len(full.rows) - shown.total_rows
        assert all(running[r.key_str] == r.running_projected for r in shown.rows)


# --- reads only, REST and MCP --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_viewing_future_months_writes_nothing(session, test_user, test_workspace, today):
    await _scenario_a(session, test_user, test_workspace)

    async def counts():
        return (
            await session.scalar(select(func.count()).select_from(Transaction)),
            await session.scalar(select(func.count()).select_from(RecurringOccurrence)),
            [r.next_occurrence for r in (await session.execute(select(RecurringTransaction))).scalars()],
        )

    before = await counts()
    for month in range(12, 24):
        start = date(2026 + (month - 1) // 12, (month - 1) % 12 + 1, 1)
        await _ledger(session, test_workspace, span=(start, start + timedelta(days=27)))
    assert not session.new and not session.dirty and not session.deleted
    assert await counts() == before


@pytest.mark.asyncio
async def test_rest_and_mcp_agree(client, auth_headers, session, test_user, test_workspace, today):
    checking, card, _ = await _scenario_a(session, test_user, test_workspace)
    params = {"from": "2026-12-01", "to": "2026-12-31", "account_ids": [str(checking.id), str(card.id)]}
    response = await client.get(URL, params=params, headers=auth_headers)
    assert response.status_code == 200, response.text
    rest = response.json()
    assert rest["projected"]["closing"] == "2250.00"
    mcp = await mcp_get_ledger(
        session=session, ctx=CallContext(user_id=test_user.id, workspace_id=test_workspace.id), **params,
    )
    for row in rest["rows"]:
        row.pop("transaction")
    for row in mcp["rows"]:
        row.pop("transaction")
    assert rest == mcp
    real = next(r for r in response.json()["rows"] if r["kind"] == "transaction")
    assert real["transaction"]["id"] == real["transaction_id"]


@pytest.mark.asyncio
async def test_bad_ranges_are_refused(client, auth_headers, today):
    for params in ({"from": "2026-12-31", "to": "2026-12-01"}, {"from": "2026-01-01", "to": "2028-06-01"},
                   {"from": "2026-12-01", "to": "2026-12-31", "states": ["nope"]},
                   {"from": "2026-12-01", "to": "2026-12-31", "cursor": "garbage"}):
        assert (await client.get(URL, params=params, headers=auth_headers)).status_code == 422


@pytest.mark.asyncio
async def test_mcp_refuses_an_unknown_order(session, test_user, test_workspace, today):
    out = await mcp_get_ledger(
        session=session, ctx=CallContext(user_id=test_user.id, workspace_id=test_workspace.id),
        **{"from": "2026-12-01", "to": "2026-12-31", "order": "sideways"},
    )
    assert out == {"error": "order must be asc or desc"}


@pytest.mark.asyncio
async def test_viewing_a_foreign_account_fetches_no_rate(client, auth_headers, session, test_user, test_workspace, today, monkeypatch):
    from app.models.fx_rate import FxRate
    from app.services import fx_rate_service

    calls = []

    async def no_fetch(*args, **kwargs):
        calls.append(args)
        raise AssertionError("a read fetched a rate")

    monkeypatch.setattr(fx_rate_service, "sync_rates", no_fetch)
    usd = await data.account(session, test_user, test_workspace, "Synthetic Dollars", currency="USD")
    await data.txn(session, test_user, test_workspace, usd, "100", date(2026, 11, 3))
    await data.txn(session, test_user, test_workspace, usd, "40", date(2026, 12, 3), status="pending")
    await data.usd_rate(session, rate="5", when=date(2026, 10, 1))
    await session.commit()
    rates = await session.scalar(select(func.count()).select_from(FxRate))

    response = await client.get(URL, params={"from": "2026-11-01", "to": "2026-12-31"}, headers=auth_headers)
    assert response.status_code == 200, response.text
    mcp = await mcp_get_ledger(
        session=session, ctx=CallContext(user_id=test_user.id, workspace_id=test_workspace.id),
        **{"from": "2026-11-01", "to": "2026-12-31"},
    )
    assert "error" not in mcp
    assert calls == []
    assert await session.scalar(select(func.count()).select_from(FxRate)) == rates


@pytest.mark.asyncio
async def test_empty_selection_is_nothing(session, test_user, test_workspace, today):
    await _scenario_a(session, test_user, test_workspace)
    ledger = await _ledger(session, test_workspace, [])
    assert ledger.rows == [] and ledger.projected["closing"] == 0


# --- exchange rates (#20 dataset) ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_foreign_accounts_match_every_view_with_adjustment_rows(session, test_user, test_workspace, today):
    from tests.fork import _fx_data as fx

    await fx.build(session, test_user, test_workspace)
    span = (date(2026, 10, 1), date(2026, 12, 31))
    ledger = await _ledger(session, test_workspace, span=span)
    ends = _day_ends(ledger, span)
    for day, expected in fx.EXPECTED_ALL.items():
        assert ends[day] == expected, day
    adjustments = [r for r in ledger.rows if r.kind == "adjustment"]
    assert adjustments and all(r.day <= today for r in adjustments)  # past days revalued, never the future
    assert _adds_up(ledger.projected) and _adds_up(ledger.confirmed)
    assert ledger.rows[-1].running_projected == ledger.projected["closing"] == D("2640.00")


@pytest.mark.asyncio
async def test_single_currency_harness_needs_no_adjustment(session, test_user, test_workspace, today):
    from tests.fork import _fx_data as fx

    b = await fx.build_single_currency(session, test_user, test_workspace)
    for accounts in (None, [b.checking]):
        for month, span in ((date(2026, 10, 1), (date(2026, 10, 1), date(2026, 10, 31))), (date(2026, 11, 1), NOV),
                            (date(2026, 12, 1), DEC)):
            ledger = await _ledger(session, test_workspace, accounts, span)
            cal = await get_transaction_calendar(
                session, test_workspace.id, test_user.id, month=month,
                account_ids=[a.id for a in accounts] if accounts else None, date_basis="bank",
            )
            ends = _day_ends(ledger, span)
            assert all(ends[d.date] == D(str(d.ending_balance)).quantize(calc.CENT) for d in cal.days if d.in_month)
            assert not [r for r in ledger.rows if r.kind == "adjustment"]
