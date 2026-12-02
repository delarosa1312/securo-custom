"""Cash Flow summary adds up with overdue pending rows; explicit dates; overdue occurrences (#85, D-030).

Synthetic data only. Today is pinned to 2026-11-20.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from sqlalchemy import select

from app.fork import recurring_lifecycle
from app.models.account import Account
from app.services import report_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tools.reports import get_cash_flow as mcp_get_cash_flow
from tests.fork import _budget_data as data

URL = "/api/reports/cash-flow"
UPSTREAM_KEYS = ["startingBalance", "projectedIncome", "projectedExpenses", "endingBalance"]


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


def _figures(summary) -> dict[str, Decimal]:
    return {b["key"]: Decimal(str(b["value"])) for b in summary["breakdowns"]}


def _adds_up(f: dict[str, Decimal]) -> bool:
    return f["endingBalance"] == (
        f["startingBalance"] + f["projectedIncome"] - f["projectedExpenses"]
        + f.get("overdueIncome", Decimal("0")) - f.get("overdueExpenses", Decimal("0"))
        + f.get("overdueScheduledIncome", Decimal("0")) - f.get("overdueScheduledExpenses", Decimal("0"))
    )


async def _checking(session, user, ws, opening="1000", name="Checking"):
    acct = await data.account(session, user, ws, name)
    await data.txn(session, user, ws, acct, opening, date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _example(session, user, ws):
    """The issue's example: 1,000 + 2,000 on 12-05 - 500 on 12-10, and a pending 30 dated 11-10."""
    acct = await _checking(session, user, ws)
    savings = await _checking(session, user, ws, "400", "Savings")
    await data.recurring(session, user, ws, acct, "2000", date(2026, 12, 5), txn_type="credit")
    await data.txn(session, user, ws, acct, "500", date(2026, 12, 10), status="pending")
    await data.txn(session, user, ws, acct, "30", date(2026, 11, 10), status="pending")
    return acct, savings


async def _report(session, ws, user, **params):
    rep = await report_service.get_cash_flow_report(session, ws.id, user.id, currency="BRL", **params)
    return rep.model_dump(mode="json")


@pytest.mark.parametrize("interval", ["daily", "weekly", "monthly"])
@pytest.mark.parametrize("scope", ["all", "checking"])
@pytest.mark.asyncio
async def test_example_adds_up(session, test_user, test_workspace, today, interval, scope):
    acct, _ = await _example(session, test_user, test_workspace)
    account_ids = [acct.id] if scope == "checking" else None
    body = await _report(session, test_workspace, test_user, months=1, interval=interval, account_ids=account_ids)

    f = _figures(body["summary"])
    base = Decimal("1000") if scope == "checking" else Decimal("1400")
    assert f == {
        "startingBalance": base, "projectedIncome": Decimal("2000"), "projectedExpenses": Decimal("500"),
        "overdueExpenses": Decimal("30"), "endingBalance": base + Decimal("1470"),
    }
    assert [b["key"] for b in body["summary"]["breakdowns"]] == [
        "startingBalance", "projectedIncome", "projectedExpenses", "overdueExpenses", "endingBalance",
    ]
    assert _adds_up(f)


@pytest.mark.asyncio
async def test_overdue_credit_is_its_own_figure(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, acct, "75.25", date(2026, 11, 3), "credit", status="pending")
    await data.txn(session, test_user, test_workspace, acct, "12.10", date(2026, 11, 20), status="pending")
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    f = _figures(body["summary"])
    assert f["overdueIncome"] == Decimal("75.25")
    assert f["overdueExpenses"] == Decimal("12.10")  # dated today: the walk counts it from today too
    assert f["endingBalance"] == Decimal("1063.15")
    assert _adds_up(f)
    assert [b["key"] for b in body["summary"]["breakdowns"]][3:5] == ["overdueIncome", "overdueExpenses"]


@pytest.mark.asyncio
async def test_without_overdue_rows_the_summary_is_upstreams(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await data.txn(session, test_user, test_workspace, acct, "500", date(2026, 12, 10), status="pending")
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    assert [b["key"] for b in body["summary"]["breakdowns"]] == UPSTREAM_KEYS
    assert body["meta"]["overdue_occurrences"] is None


@pytest.mark.asyncio
async def test_connected_account_pending_row_gets_no_figure(session, test_user, test_workspace, today):
    import uuid

    from app.models.bank_connection import BankConnection

    acct = await _checking(session, test_user, test_workspace)
    connection = await data.add(session, BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, provider="test",
        external_id="synthetic", institution_name="Synthetic Bank", credentials={}, status="active",
    ))
    acct.connection_id = connection.id
    await session.commit()
    await data.txn(session, test_user, test_workspace, acct, "30", date(2026, 11, 10), status="pending")
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    assert [b["key"] for b in body["summary"]["breakdowns"]] == UPSTREAM_KEYS
    assert _adds_up(_figures(body["summary"]))


@pytest.mark.parametrize(("months", "interval", "end"), [(1, "daily", "2026-12-31"), (3, "monthly", "2027-02-28")])
@pytest.mark.asyncio
async def test_meta_dates(session, test_user, test_workspace, today, months, interval, end):
    await _checking(session, test_user, test_workspace)
    body = await _report(session, test_workspace, test_user, months=months, interval=interval)

    meta = body["meta"]
    assert (meta["start_date"], meta["forecast_start"], meta["end_date"]) == ("2026-10-01", "2026-11-20", end)
    if interval == "daily":
        assert (body["trend"][0]["date"], body["trend"][-1]["date"]) == ("2026-10-01", end)


async def _rent(session, user, ws, acct, amount="120"):
    rule = await data.recurring(session, user, ws, acct, amount, date(2026, 11, 10))
    rule.auto_generate = False
    await session.commit()
    return rule


@pytest.mark.asyncio
async def test_overdue_occurrence_counts_from_tomorrow(session, test_user, test_workspace, today):
    """#95 (Q52), the issue's example: rent 120.00 on the 10th, 11-10 not recorded, ends at 760.00."""
    acct = await _checking(session, test_user, test_workspace)
    rule = await _rent(session, test_user, test_workspace, acct)
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    f = _figures(body["summary"])
    assert f["endingBalance"] == Decimal("760") and f["overdueScheduledExpenses"] == Decimal("120")
    assert f["projectedExpenses"] == Decimal("120") and _adds_up(f)
    assert [b["key"] for b in body["summary"]["breakdowns"]] == [
        "startingBalance", "projectedIncome", "projectedExpenses", "overdueScheduledExpenses", "endingBalance",
    ]
    trend = {p["date"]: Decimal(str(p["value"])) for p in body["trend"]}
    assert (trend["2026-11-20"], trend["2026-11-21"], trend["2026-12-10"]) == (
        Decimal("1000"), Decimal("880"), Decimal("760"),
    )
    assert body["meta"]["overdue_occurrences"] == {
        "count": 1, "outflow": "120.00", "inflow": "0", "transfer": "0", "oldest_date": "2026-11-10",
        "unconverted_currencies": [],
    }

    await recurring_lifecycle.skip(session, test_workspace.id, rule.id, date(2026, 11, 10))
    after = await _report(session, test_workspace, test_user, months=1, interval="daily")
    assert after["meta"]["overdue_occurrences"] is None
    assert _figures(after["summary"])["endingBalance"] == Decimal("880")  # skipped: only December's
    assert [b["key"] for b in after["summary"]["breakdowns"]] == UPSTREAM_KEYS


@pytest.mark.asyncio
async def test_overdue_occurrence_counts_in_baseline_mode(session, test_user, test_workspace, today):
    """#95: the historical mean replaces the rules ahead, not money already owed (like overdue pending rows)."""
    acct = await _checking(session, test_user, test_workspace)
    await _rent(session, test_user, test_workspace, acct)
    body = await _report(session, test_workspace, test_user, months=1, interval="daily", baseline=True)

    f = _figures(body["summary"])
    assert f["overdueScheduledExpenses"] == Decimal("120") and _adds_up(f)
    assert body["meta"]["overdue_occurrences"]["outflow"] == "120.00"


@pytest.mark.asyncio
async def test_overdue_figure_and_meta_agree_past_the_listing_cap(session, test_user, test_workspace, today):
    """#95: a weekly 10.00 missed since 2025-06-06 is 77 occurrences; the overdue list shows 60, the figure and
    the meta count all 77."""
    acct = await _checking(session, test_user, test_workspace)
    rule = await data.recurring(session, test_user, test_workspace, acct, "10", date(2025, 6, 6))
    rule.frequency, rule.auto_generate = "weekly", False
    await session.commit()
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    assert _figures(body["summary"])["overdueScheduledExpenses"] == Decimal("770")
    assert (body["meta"]["overdue_occurrences"]["count"], body["meta"]["overdue_occurrences"]["outflow"]) == (
        77, "770.00",
    )
    assert len(await recurring_lifecycle.overdue(session, test_workspace.id, today)) == 60


@pytest.mark.asyncio
async def test_overdue_occurrence_without_an_account_counts_nowhere(session, test_user, test_workspace, today):
    """#95: a legacy schedule with no account is in no balance and not in the overdue list: not counted."""
    acct = await _checking(session, test_user, test_workspace)
    rule = await _rent(session, test_user, test_workspace, acct)
    rule.account_id = None
    await session.commit()
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    assert "overdueScheduledExpenses" not in _figures(body["summary"])
    assert body["meta"]["overdue_occurrences"] is None


@pytest.mark.asyncio
async def test_overdue_occurrence_recorded_leaves_the_report(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    rule = await _rent(session, test_user, test_workspace, acct)
    await recurring_lifecycle.record(session, test_workspace.id, rule.id, date(2026, 11, 10))
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    assert body["meta"]["overdue_occurrences"] is None
    assert _figures(body["summary"])["endingBalance"] == Decimal("760")  # the row on 11-10 plus December's


@pytest.mark.asyncio
async def test_overdue_occurrences_follow_the_account_filter(session, test_user, test_workspace, today):
    checking = await _checking(session, test_user, test_workspace)
    savings = await _checking(session, test_user, test_workspace, "400", "Savings")
    await _rent(session, test_user, test_workspace, checking)
    income = await data.recurring(session, test_user, test_workspace, savings, "50", date(2026, 11, 2), txn_type="credit")
    income.auto_generate = False
    transfer = await data.recurring(session, test_user, test_workspace, checking, "200", date(2026, 11, 15))
    transfer.destination_account_id = savings.id
    transfer.auto_generate = False
    await session.commit()

    everything = (await _report(session, test_workspace, test_user, months=1))["meta"]["overdue_occurrences"]
    assert everything == {
        "count": 3, "outflow": "120.00", "inflow": "50.00", "transfer": "200.00", "oldest_date": "2026-11-02",
        "unconverted_currencies": [],
    }
    only_checking = (await _report(session, test_workspace, test_user, months=1, account_ids=[checking.id]))
    assert only_checking["meta"]["overdue_occurrences"] == {
        "count": 2, "outflow": "320.00", "inflow": "0", "transfer": "0", "oldest_date": "2026-11-10",
        "unconverted_currencies": [],
    }
    only_savings = (await _report(session, test_workspace, test_user, months=1, account_ids=[savings.id]))
    assert only_savings["meta"]["overdue_occurrences"]["inflow"] == "250.00"


@pytest.mark.asyncio
async def test_overdue_occurrence_in_another_currency(session, test_user, test_workspace, today):
    await _checking(session, test_user, test_workspace)
    usd = await data.account(session, test_user, test_workspace, "Dollars", currency="USD")
    await _rent(session, test_user, test_workspace, usd, "10")
    no_rate = (await _report(session, test_workspace, test_user, months=1))["meta"]["overdue_occurrences"]
    assert (no_rate["count"], no_rate["outflow"], no_rate["unconverted_currencies"]) == (1, "0", ["USD"])

    await data.usd_rate(session, rate="5.50", when=date(2026, 11, 19))
    converted = (await _report(session, test_workspace, test_user, months=1))["meta"]["overdue_occurrences"]
    assert (converted["outflow"], converted["unconverted_currencies"]) == ("55.00", [])


@pytest.mark.asyncio
async def test_rest_and_mcp_agree(client, auth_headers, session, test_user, test_workspace, today):
    acct, _ = await _example(session, test_user, test_workspace)
    await _rent(session, test_user, test_workspace, acct)
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id)
    for interval in ("daily", "weekly", "monthly"):
        params = {"months": 1, "interval": interval}
        rest = (await client.get(URL, params=params, headers=auth_headers)).json()
        mcp = await mcp_get_cash_flow(session=session, ctx=ctx, **params)
        assert rest == mcp
        f = _figures(rest["summary"])
        # 1,400 + 2,000 - 500 - 30 - December rent 120 - November rent 120 (overdue, counted tomorrow, #95)
        assert f["overdueExpenses"] == Decimal("30") and f["endingBalance"] == Decimal("2630")
        assert f["overdueScheduledExpenses"] == Decimal("120")
        assert _adds_up(f)
        assert rest["meta"]["overdue_occurrences"]["count"] == 1
        assert (rest["meta"]["start_date"], rest["meta"]["end_date"]) == ("2026-10-01", "2026-12-31")


@pytest.mark.asyncio
async def test_months_is_documented():
    assert "calendar month" in REGISTRY["get_cash_flow"].parameters["properties"]["months"]["description"]
    assert "overdueExpenses" in REGISTRY["get_cash_flow"].description
    from app.main import app

    params = app.openapi()["paths"][URL]["get"]["parameters"]
    months = next(p for p in params if p["name"] == "months")
    assert "calendar month" in months["description"]


@pytest.mark.asyncio
async def test_budget_mode_keeps_both_figures(session, test_user, test_workspace, today):
    await _example(session, test_user, test_workspace)
    groceries = await data.category(session, test_user, test_workspace, "Groceries")
    await data.budget(session, test_user, test_workspace, groceries, 100)
    body = await _report(session, test_workspace, test_user, months=1, budget_forecast=True)

    keys = [b["key"] for b in body["summary"]["breakdowns"]]
    assert keys == [
        "startingBalance", "projectedIncome", "projectedExpenses", "overdueExpenses", "budgetExpenses", "endingBalance",
    ]
    assert body["meta"]["start_date"] == "2026-10-01"
    f = _figures(body["summary"])
    assert f["endingBalance"] == f["startingBalance"] + f["projectedIncome"] - f["projectedExpenses"] - f[
        "overdueExpenses"] - f["budgetExpenses"]


@pytest.mark.asyncio
async def test_row_reported_after_today_is_counted_once(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    row = await data.txn(session, test_user, test_workspace, acct, "100", date(2026, 11, 10), status="pending")
    row.reporting_date_override = date(2026, 12, 5)
    await session.commit()
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    assert _figures(body["summary"]) == {
        "startingBalance": Decimal("1000"), "projectedIncome": Decimal("0"), "projectedExpenses": Decimal("100"),
        "endingBalance": Decimal("900"),
    }


@pytest.mark.asyncio
async def test_split_row_dated_before_today_shows_whole(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    food = await data.category(session, test_user, test_workspace, "Synthetic Food")
    home = await data.category(session, test_user, test_workspace, "Synthetic Home")
    row = await data.split_txn(session, test_user, test_workspace, acct, date(2026, 11, 12), [(food, "60"), (home, "40")])
    row.status = "pending"
    await session.commit()
    await session.refresh(row, ["category_lines"])  # as a fresh read loads it
    body = await _report(session, test_workspace, test_user, months=1, interval="daily")

    f = _figures(body["summary"])
    assert (f["overdueExpenses"], f["endingBalance"]) == (Decimal("100"), Decimal("900"))
    assert _adds_up(f)
    # The donut splits the figure by the row's category.
    assert [(c["label"], c["value"], c["group"]) for c in body["composition"] if c["group"] == "overdueExpenses"] == [
        ("Synthetic Food", 60.0, "overdueExpenses"), ("Synthetic Home", 40.0, "overdueExpenses"),
    ]


@pytest.mark.asyncio
async def test_estimate_on_keeps_the_figures_and_meta(session, test_user, test_workspace, today):
    from tests.fork import _estimate_data as ex

    await ex.example(session, test_user, test_workspace)
    await ex.settings(session, test_workspace, method="median")
    acct = (await session.execute(
        select(Account).where(Account.workspace_id == test_workspace.id).order_by(Account.name)
    )).scalars().first()
    await data.txn(session, test_user, test_workspace, acct, "30", date(2026, 11, 10), status="pending")
    rep = await report_service.get_cash_flow_report(
        session, test_workspace.id, test_user.id, months=1, currency="BRL", baseline=True,
    )
    body = rep.model_dump(mode="json")

    assert "discretionary_estimate" in body
    assert _figures(body["summary"])["overdueExpenses"] == Decimal("30")
    assert body["meta"]["start_date"] == "2026-10-01" and body["meta"]["end_date"] == "2026-12-31"


@pytest.mark.asyncio
async def test_overdue_occurrence_in_an_ignored_category_is_not_reported(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    ignored = await data.category(session, test_user, test_workspace, "Synthetic Ignored", is_ignored=True)
    rule = await _rent(session, test_user, test_workspace, acct)
    rule.category_id = ignored.id
    await session.commit()
    body = await _report(session, test_workspace, test_user, months=1)

    assert body["meta"]["overdue_occurrences"] is None
