"""#38: the budget-aware forecast against figures worked out by hand. Synthetic data only.

The workspace (`_accounting_data.py`) holds a purchase split over two categories, a shared expense, reimbursements
into the same and another category, refunds in the same and a later month, an over-budget category, a card purchase
billed next month, a transfer, a category group, a recurring payment and one USD row (D-019). Every figure below
was written on the issue before the first run:
https://github.com/delarosa1312/securo-custom/issues/38#issuecomment-7274198570
Findings: https://github.com/delarosa1312/securo-custom/issues/38#issuecomment-7274315304
"""
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.services import admin_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

from tests.fork import _accounting_data as acc
from tests.fork import _budget_data as data

D = Decimal
CASH_FLOW = "/api/reports/cash-flow?months=1&interval=daily"
PARTS = ("budget", "posted", "scheduled_payments", "recurring", "refunds_posted", "scheduled", "remaining")

# (budget, posted, scheduled payments, recurring, refunds posted, scheduled, remaining) per mode, month, category.
EXPLANATION = {
    "cash": {
        "2026-11": {
            "Groceries": (800, 540, 0, 0, 0, 0, 260),  # 300 of the split + 240 card purchase
            "Cleaning": (200, 40, 0, 0, 0, 0, 160),  # 70 - 30 refund of an October purchase
            "Restaurants": (300, 20, 0, 45, 0, 45, 235),  # 120 - 40 reimbursement - the friend's 60
            "Clothing": (150, 200, 0, 0, 0, 0, 0),  # 250 - 50 refund, over budget
        },
        "2026-12": {
            "Groceries": (800, 0, 0, 0, 0, 0, 800),
            "Cleaning": (200, 0, 55, 0, 0, 55, 145),  # 80 pending - 25 expected refund
            "Restaurants": (300, 0, 160, 45, 0, 205, 95),  # 50 share + USD 20 at 5.50, recurring 45
            "Clothing": (150, 0, 0, 0, 0, 0, 150),
        },
    },
}
EXPLANATION["accrual"] = {
    "2026-11": {**EXPLANATION["cash"]["2026-11"], "Groceries": (800, 300, 0, 0, 0, 0, 500)},
    "2026-12": {**EXPLANATION["cash"]["2026-12"], "Groceries": (800, 0, 240, 0, 0, 240, 560)},
}
# (budget, posted, scheduled, remaining) per month.
MONTHS = {
    "cash": {"2026-11": (1450, 800, 45, 655), "2026-12": (1450, 0, 260, 1190)},
    "accrual": {"2026-11": (1450, 560, 45, 895), "2026-12": (1450, 0, 500, 950)},
}
# Balances, all accounts: today, 30 Nov and 31 Dec with budgets off and on.
BALANCES = {
    "cash": {"start": 8630, "nov_off": 8585, "dec_off": 8275, "nov_on": 7930, "dec_on": 6430},
    "accrual": {"start": 8870, "nov_off": 8825, "dec_off": 8275, "nov_on": 7930, "dec_on": 6430},
}
OUTFLOW = {"cash": {"2026-11-21": 65.5, "2026-12-01": 38.40, "2026-12-31": 38.36}, "accrual": {"2026-11-21": 89.5}}


@pytest_asyncio.fixture
async def ws(client, auth_headers, session, monkeypatch):
    data.pin_today(monkeypatch)
    return await acc.build(client, auth_headers, session)


async def _accrual(session, mode):
    if mode == "accrual":
        await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")


async def _get(client, headers, path):
    response = await client.get(path, headers=headers)
    assert response.status_code == 200, f"{path}: {response.text}"
    return response.json()


def _ctx(user) -> CallContext:
    return CallContext(user_id=user.id, conversation_id=uuid.uuid4())


def _point(report, label):
    return next(p for p in report["trend"] if p["date"] == label)


def _breakdown(report, key):
    return next((b["value"] for b in report["summary"]["breakdowns"] if b["key"] == key), None)


def _by_name(rows, key="category_name"):
    return {row[key].removeprefix("Synthetic "): row for row in rows}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["cash", "accrual"])
async def test_views_match_the_hand_figures(client, auth_headers, session, test_user, ws, mode):
    await _accrual(session, mode)
    off = await _get(client, auth_headers, CASH_FLOW)
    on = await _get(client, auth_headers, CASH_FLOW + "&budget_forecast=true")

    # The budget explanation, category by category and month by month.
    for month in on["budget_forecast"]["months"]:
        expected = EXPLANATION[mode][month["month"]]
        got = {name: tuple(D(str(c[part])) for part in PARTS) for name, c in _by_name(month["categories"], "name").items()}
        assert got == {name: tuple(D(v) for v in parts) for name, parts in expected.items()}, month["month"]
        assert tuple(D(str(month[k])) for k in ("budget", "posted", "scheduled", "remaining")) == tuple(
            D(v) for v in MONTHS[mode][month["month"]]
        )
        # The Household group is Groceries + Cleaning: the panel names it on each row.
        household = {c["name"] for c in month["categories"] if c["group_name"] == "Synthetic Household"}
        assert household == {"Synthetic Groceries", "Synthetic Cleaning"}
    assert _breakdown(on, "budgetExpenses") == 1845.0
    for day, amount in OUTFLOW[mode].items():
        assert _point(on, day)["breakdowns"]["budget_outflow"] == amount

    # Balances with all accounts; the transfer to Savings on 1 Dec moves no total.
    b = BALANCES[mode]
    assert _breakdown(off, "startingBalance") == _breakdown(on, "startingBalance") == b["start"]
    assert (_point(off, "2026-11-30")["value"], _point(off, "2026-12-31")["value"]) == (b["nov_off"], b["dec_off"])
    assert (_point(on, "2026-11-30")["value"], _point(on, "2026-12-31")["value"]) == (b["nov_on"], b["dec_on"])
    assert _point(off, "2026-12-01")["value"] == _point(off, "2026-11-30")["value"]

    # A Checking filter leaves its balance alone and shows the budgets apart (Q5).
    checking = await _get(client, auth_headers, CASH_FLOW + f"&budget_forecast=true&account_ids={ws.ids['Checking']}")
    plain = await _get(client, auth_headers, CASH_FLOW + f"&account_ids={ws.ids['Checking']}")
    assert checking["budget_forecast"]["placement"] == "unallocated"
    assert _breakdown(checking, "unallocatedBudget") == 1845.0
    assert [p["value"] for p in checking["trend"]] == [p["value"] for p in plain["trend"]]

    # The comparison API gives the same posted and projected figures as the explanation.
    for month in ("2026-11", "2026-12"):
        rows = _by_name(await _get(client, auth_headers, f"/api/budgets/comparison?month={month}-01"))
        for name, parts in EXPLANATION[mode][month].items():
            posted, scheduled = D(parts[1]), D(parts[5])
            assert (D(rows[name]["actual_amount"]), D(rows[name]["projected_amount"])) == (posted, posted + scheduled), name

    # Dashboard: rows on their own date in the card; the chart follows the bill date in accrual (D-018).
    summary = await _get(client, auth_headers, "/api/dashboard/summary")
    assert (summary["total_balance_primary"], summary["projected_balance_primary"]) == (8630.0, 8585.0)
    chart = await _get(client, auth_headers, "/api/dashboard/balance-history")
    assert next(p["balance"] for p in chart["current"] if p["day"] == 20) == b["start"]

    # MCP gives the same explanation and balances as REST.
    mcp = await REGISTRY["get_cash_flow"].handler(session=session, ctx=_ctx(test_user), months=1, budget_forecast=True)
    assert mcp["budget_forecast"] == on["budget_forecast"]
    assert [p["value"] for p in mcp["trend"]] == [p["value"] for p in on["trend"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["cash", "accrual"])
async def test_estimate_with_budgets_matches_the_hand_figures(client, auth_headers, session, test_user, ws, mode):
    await _accrual(session, mode)
    saved = await client.put("/api/forecast/settings", json={"method": "mean", "lookback_months": 2}, headers=auth_headers)
    assert saved.status_code == 200, saved.text
    both = await _get(client, auth_headers, CASH_FLOW + "&budget_forecast=true&baseline=true")
    estimate = await _get(client, auth_headers, "/api/forecast/discretionary-estimate?view=cash_flow&budget_forecast=true")

    # History without the budgeted categories: September Electronics 400 - 100 = 300; October Electronics
    # 150 - 200 floored at 0 and Reimbursements +50 floored at 0 (Q21). Mean of the two months: 150.
    assert [(m["month"], D(m["counted"])) for m in estimate["history"]] == [("2026-09", D("300")), ("2026-10", D("0"))]
    months = {m["month"]: m for m in estimate["months"]}
    assert D(months["2026-11"]["estimate"]) == D("150")
    assert D(months["2026-11"]["forecast"]) == 0  # 200 Electronics already spent (Q22)
    assert D(months["2026-12"]["forecast"]) == D("150")
    assert _point(both, "2026-11-30")["value"] == BALANCES[mode]["nov_on"]
    assert _point(both, "2026-12-31")["value"] == 6280.0
    mcp = await REGISTRY["get_discretionary_estimate"].handler(session=session, ctx=_ctx(test_user), budget_forecast=True)
    assert mcp == estimate


@pytest.mark.asyncio
async def test_budgets_page_spending_nets_refunds(client, auth_headers, ws):
    # F1 (Q9): with every account the Budgets page shows the comparison's projected amount, net of refunds and
    # reimbursements. The dashboard's spending by category (its donut) stays upstream's debits only.
    for month, expected, debits in (("2026-11", {"Cleaning": 40, "Restaurants": 65, "Clothing": 200},
                                     {"Cleaning": 70, "Restaurants": 105, "Clothing": 250}),
                                    ("2026-12", {"Cleaning": 55}, {"Cleaning": 80})):
        page = _by_name(await _get(client, auth_headers, f"/api/budgets/comparison?month={month}-01"))
        assert {name: D(page[name]["projected_amount"]) for name in expected} == expected, month
        donut = _by_name(await _get(client, auth_headers, f"/api/dashboard/spending-by-category?month={month}-01"))
        assert {name: donut[name]["projected_total"] for name in debits} == debits, month


@pytest.mark.asyncio
async def test_mcp_budget_comparison_matches_rest(client, auth_headers, session, test_user, ws):
    rest = _by_name(await _get(client, auth_headers, "/api/budgets/comparison?month=2026-12-01"))
    mcp = await REGISTRY["get_budget_vs_actual"].handler(session=session, ctx=_ctx(test_user), month="2026-12-01")
    restaurants = _by_name(mcp["items"])["Restaurants"]
    assert restaurants["actual_amount"] == float(rest["Restaurants"]["actual_amount"]) == 0.0
    assert restaurants.get("projected_amount") == 205.0
    assert restaurants["remaining"] == 95.0
    # Q47: every category carries the REST figures; remaining is the budget less the projection, floored at zero.
    for month in ("2026-11-01", "2026-12-01"):
        rest = _by_name(await _get(client, auth_headers, f"/api/budgets/comparison?month={month}"))
        mcp = await REGISTRY["get_budget_vs_actual"].handler(session=session, ctx=_ctx(test_user), month=month)
        assert set(_by_name(mcp["items"])) == set(rest)
        for name, item in _by_name(mcp["items"]).items():
            row = rest[name]
            budget = None if row["budget_amount"] is None else D(row["budget_amount"])
            assert (item["actual_amount"], item["projected_amount"], item["percentage_used"]) == (
                float(row["actual_amount"]), float(row["projected_amount"]), row["percentage_used"]), (month, name)
            assert item["budget_amount"] == (None if budget is None else float(budget))
            expected = None if budget is None else float(max(budget - D(row["projected_amount"]), 0))
            assert item["remaining"] == expected, (month, name)


@pytest.mark.asyncio
async def test_estimate_alone_counts_december_as_the_cash_flow(client, auth_headers, ws):
    saved = await client.put("/api/forecast/settings", json={"method": "mean", "lookback_months": 2}, headers=auth_headers)
    assert saved.status_code == 200, saved.text
    report = await _get(client, auth_headers, CASH_FLOW + "&baseline=true")
    estimate = await _get(client, auth_headers, "/api/forecast/discretionary-estimate?view=cash_flow")
    months = {m["month"]: m for m in estimate["months"]}
    assert D(months["2026-11"]["estimate"]) == D("255")  # September 300, October 120 + 90 + 0
    # Already in December's projection: Cleaning 80 - 25, shared 100 at the user's half, USD 20 at today's 5.50.
    assert D(months["2026-12"]["scheduled"]) == D("215")
    assert D(months["2026-12"]["forecast"]) == D("40")
    assert _point(report, "2026-12-31")["value"] == 8235.0
    # The predictive forecast reads the same rows the same way.
    predictive = await _get(client, auth_headers, "/api/forecast/discretionary-estimate?view=predictive")
    assert D({m["month"]: m for m in predictive["months"]}["2026-12"]["scheduled"]) == D("215")
