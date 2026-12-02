"""#33 acceptance scenario, synthetic: a purchase in four parcels is returned. The two paid parcels are refunded
(150.07), the two pending ones cancelled through MCP (149.80). Afterwards the purchase nets 0.00 and no view
(balances, card, dashboard, balance history, Cash Flow, calendar, predictive) holds anything of it; REST and MCP
read the same."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.category import Category
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork import _projection_views as views
from tests.fork._delete_data import card, purchase, series_rows, snapshot
from tests.fork._transfer_data import account

ZERO = Decimal("0.00")


def _month_end(year: int, month: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def _month_ends(count: int) -> list[date]:
    today = app_today()
    out = []
    for offset in range(count):
        index = today.month - 1 + offset
        out.append(_month_end(today.year + index // 12, index % 12 + 1))
    return out


async def _card_views(session, ws, user, acc, ends) -> dict[str, dict[str, Decimal | None]]:
    return {on.isoformat(): await views.read_all(session, ws, user, on, [acc.id]) for on in ends}


async def _predictive(session, ws, user, ends) -> dict[str, Decimal | None]:
    return {on.isoformat(): await views.predictive(session, ws, user, on) for on in ends if on > app_today()}


async def _bills(client, headers, acc) -> dict[str, str]:
    """The card's rows summed per bill (its bill date), as the API lists them: debt positive."""
    response = (await client.get(f"/api/transactions?account_id={acc.id}&limit=100", headers=headers)).json()
    items = response["items"] if isinstance(response, dict) else response
    out: dict[str, Decimal] = {}
    for t in items:
        key = t.get("effective_bill_date") or t["date"]
        sign = 1 if t["type"] == "debit" else -1
        out[key] = out.get(key, ZERO) + sign * Decimal(str(t["amount"]))
    return {key: str(value) for key, value in sorted(out.items())}


@pytest.mark.asyncio
async def test_returned_purchase_leaves_nothing_behind(
    session, client, auth_headers, test_user, test_workspace
):
    await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    home = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Synthetic Home")
    session.add(home)
    await session.commit()
    acc = await card(session, test_user, test_workspace)
    acc.statement_close_day, acc.payment_due_day = 1, 10
    await session.commit()
    rows = await purchase(session, test_user, test_workspace, acc, category_id=home.id)
    ends = _month_ends(4)
    ext = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)
    call = lambda name, **kw: REGISTRY[name].handler(session=session, ctx=ext, **kw)  # noqa: E731

    before_bills = await _bills(client, auth_headers, acc)
    before_card = await _card_views(session, test_workspace, test_user, acc, ends)
    before_predictive = await _predictive(session, test_workspace, test_user, ends)

    # 1. Refunds of the two paid parcels, as credits in the purchase's category.
    for row in rows[:2]:
        out = await call(
            "propose_create_transaction", description=f"Refund {row.description}", amount=float(row.amount),
            type="credit", account_id=str(acc.id), category_id=str(home.id), apply=True,
        )
        assert out["applied"] is True
    # A retried refund is flagged and refused (Matheus, 2026-11-29); nothing is written.
    written = await snapshot(session, test_workspace)
    again = await call(
        "propose_create_transaction", description=f"Refund {rows[0].description}", amount=float(rows[0].amount),
        type="credit", account_id=str(acc.id), category_id=str(home.id), apply=True,
    )
    assert again["error"].startswith("Already recorded:") and "applied" not in again
    assert len(again["already_recorded"]) == 1
    assert await snapshot(session, test_workspace) == written
    # 2. Preview the cancellation: 149.80, nothing written.
    written = await snapshot(session, test_workspace)
    preview = await call("propose_cancel_installments", transaction_id=str(rows[2].id))
    assert preview["amount_cancelled"] == 149.80
    assert await snapshot(session, test_workspace) == written
    # 3. Confirm.
    applied = await call("propose_cancel_installments", transaction_id=str(rows[2].id), apply=True)
    assert applied["applied"] is True

    # 4. Paid parcels and refunds as they were.
    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.installment_number, r.amount, r.status) for r in left] == [
        (1, Decimal("75.04"), "posted"), (2, Decimal("75.03"), "posted"),
    ]
    listed = await call("list_transactions", account_ids=[str(acc.id)], limit=50)
    items = listed["items"] if isinstance(listed, dict) else listed
    debits = sum((Decimal(str(t["amount"])) for t in items if t["type"] == "debit"), ZERO)
    credits = sum((Decimal(str(t["amount"])) for t in items if t["type"] == "credit"), ZERO)
    rest = (await client.get(f"/api/transactions?account_id={acc.id}&limit=50", headers=auth_headers)).json()
    rest_items = rest["items"] if isinstance(rest, dict) else rest
    rest_net = sum(
        (Decimal(str(t["amount"])) * (1 if t["type"] == "debit" else -1) for t in rest_items), ZERO
    )
    # 6. Net cost 0.00, over MCP and REST.
    assert (debits, credits) == (Decimal("150.07"), Decimal("150.07"))
    assert debits - credits == rest_net == ZERO

    # 5. No obligation left. Before: the card owed 299.87 by the last parcel in every view, the predictive
    # forecast spent 149.80 of the checking money. After: 0.00 everywhere, the checking money untouched.
    last = ends[-1].isoformat()
    assert {v for v in before_card[last].values() if v is not None} == {Decimal("-299.87")}
    assert before_predictive[last] == Decimal("850.20")
    after_card = await _card_views(session, test_workspace, test_user, acc, ends)
    assert {v for day in after_card.values() for v in day.values() if v is not None} == {ZERO}
    assert all(len([v for v in day.values() if v is not None]) >= 3 for day in after_card.values())
    after_predictive = await _predictive(session, test_workspace, test_user, ends)
    assert set(after_predictive.values()) == {Decimal("1000.00")}
    horizon = (ends[-1] - app_today()).days
    forecast = await call("get_cashflow_forecast", horizon_days=horizon, include_discretionary=False)
    assert Decimal(str(forecast["daily_trajectory"][-1]["ending_balance"])) == Decimal("1000.00")

    # Card: balance 0.00 over REST and MCP; no bill after today holds anything; the bills net to 0.00.
    rest_card = (await client.get(f"/api/accounts/{acc.id}", headers=auth_headers)).json()
    mcp_card = next(a for a in (await call("list_accounts"))["items"] if a["id"] == str(acc.id))
    assert rest_card["current_balance"] == mcp_card["current_balance"] == 0.0
    today = app_today().isoformat()
    assert [key for key in before_bills if key > today]  # the two pending parcels were in later bills
    after_bills = await _bills(client, auth_headers, acc)
    assert not [key for key in after_bills if key > today]
    assert sum((Decimal(value) for value in after_bills.values()), ZERO) == ZERO

    # Upcoming payments: nothing projected in any month ahead.
    for on in ends[1:]:
        projected = await client.get(
            f"/api/dashboard/projected-transactions?month={on.replace(day=1)}", headers=auth_headers
        )
        assert projected.status_code == 200 and projected.json() == []


@pytest.mark.asyncio
async def test_partial_refund_nets_once_and_leaves_the_purchase(
    session, client, auth_headers, test_user, test_workspace, monkeypatch
):
    """#86: 30.00 of a 4 x 75.00 purchase refunded, nothing cancelled. The card nets 270.00 over REST and MCP, the
    purchase keeps its four parcels and 300.00, a retried refund is refused, and the estimate nets the 30.00 once in
    its month and category (Q21)."""
    from tests.fork import _budget_data as data
    from tests.fork import _estimate_data as ex

    data.pin_today(monkeypatch)
    home = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Synthetic Home")
    session.add(home)
    await session.commit()
    acc = await card(session, test_user, test_workspace)
    rows = await purchase(session, test_user, test_workspace, acc, (("75.00", "posted"),) * 4,
                          start=date(2026, 8, 15), category_id=home.id)
    await ex.settings(session, test_workspace, method="mean")
    ext = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)
    call = lambda name, **kw: REGISTRY[name].handler(session=session, ctx=ext, **kw)  # noqa: E731
    refund = dict(description=f"Partial refund {rows[0].description}", amount=30.0, type="credit",
                  account_id=str(acc.id), category_id=str(home.id), date="2026-10-20")

    assert (await call("propose_create_transaction", apply=True, **refund))["applied"] is True
    written = await snapshot(session, test_workspace)
    again = await call("propose_create_transaction", apply=True, **refund)
    assert again["error"].startswith("Already recorded:") and await snapshot(session, test_workspace) == written

    left = await series_rows(session, test_workspace, rows[0].installment_series_id)
    assert [(r.installment_number, r.amount, r.installment_total_amount) for r in left] == [
        (n, Decimal("75.00"), Decimal("300.00")) for n in (1, 2, 3, 4)
    ]
    rest = (await client.get(f"/api/transactions?account_id={acc.id}&limit=50", headers=auth_headers)).json()
    listed = await call("list_transactions", account_ids=[str(acc.id)], limit=50)
    for items in (rest["items"] if isinstance(rest, dict) else rest, listed["items"] if isinstance(listed, dict) else listed):
        net = sum((Decimal(str(t["amount"])) * (1 if t["type"] == "debit" else -1) for t in items), ZERO)
        credits = [Decimal(str(t["amount"])) for t in items if t["type"] == "credit"]
        assert (net, credits) == (Decimal("270.00"), [Decimal("30.00")])
    rest_card = (await client.get(f"/api/accounts/{acc.id}", headers=auth_headers)).json()
    assert rest_card["current_balance"] == -270.0

    estimate = await call("get_discretionary_estimate", months=1)
    october = next(m for m in estimate["history"] if m["month"] == "2026-10")
    assert Decimal(str(october["refunds"])) == Decimal("30.00")
    assert sum(Decimal(str(m["refunds"])) for m in estimate["history"]) == Decimal("30.00")
