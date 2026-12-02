"""#38 (Q48, D-019): the spending estimate reads split rows at the user's share and rows ahead at today's rate,
without losing what it already knew. Synthetic data; today is pinned to 2026-11-20; figures worked by hand.

History (method mean, two months, September and October):
- "Synthetic Rent" 1,000 typed by hand on 5 Sep and 5 Oct, split in halves, under an active 1,000 rule of the same
  name: the rule projects the bill, so both rows are left out (the rule check compares the whole 1,000).
- Electronics 300 on 10 Sep, split in halves: counts 150.
- Hobbies 200 on 12 Oct paid by another workspace member, split 100 / 100 with the user: counts 100, as in budgets.
- "Synthetic gift" 80 on 15 Oct, all of it the roommate's share: the user's share is nothing, so it is left out
  (and never listed among the largest expenses).
- A settlement credit of 50 in Hobbies on 20 Oct (the roommate paying back): left out, as budgets leave it out.
  September 150, October 100: the monthly amount is 125.

Already in December's projection (all Electronics, pending):
- 10,000 ARS on an ARS account saved as 50.00, no ARS rate known: keeps 50.00 (never a 1:1 stand-in);
- USD 20 on the BRL card saved as 100.00: a row in another currency than its account keeps its saved conversion,
  as the Cash Flow's balance walk does;
- USD 10 on a USD account saved as 50.00: today's rate, 5.50, so 55.00. The account keeps its code as typed,
  "usd ", and still counts as the row's currency.
  December scheduled 205.00.

The predictive forecast reads the same shares. Its converter reads a row's own amount, never the saved conversion:
the ARS row has no rate and drops out, the card's USD 20 reads at 20 Nov's 5.50 (110.00), the charger 55.00:
December scheduled 165.00.

MCP's budget comparison: a budget changed to 0 has no remaining (null), as a category with no budget.
"""
import uuid
from datetime import date
from decimal import Decimal as D

import pytest
import pytest_asyncio
from sqlalchemy import update

import mcp_server.tools  # noqa: F401
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

from app.models.account import Account
from app.models.fx_rate import FxRate
from app.models.group import Group, GroupMember
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.models.user import User
from app.models.workspace import WorkspaceMember

from tests.fork import _budget_data as data


async def _post(client, headers, path, body):
    r = await client.post(path, json=body, headers=headers)
    assert r.status_code in (200, 201), f"{path}: {r.status_code} {r.text}"
    return r.json()


@pytest_asyncio.fixture
async def ids(client, auth_headers, session, test_user, test_workspace, monkeypatch):
    data.pin_today(monkeypatch)
    h, ids = auth_headers, {}
    for when, rate in ((date(2026, 11, 1), "5.00"), (data.TODAY, "5.50")):
        await data.add(session, FxRate(id=uuid.uuid4(), base_currency="USD", quote_currency="BRL", date=when,
                                       rate=D(rate), source="test"))
    for name, extra in (("Checking", {"balance": "10000", "balance_date": "2026-08-01"}),
                        ("ARS Account", {"currency": "ARS"}), ("USD Account", {"currency": "USD"}),
                        ("Card", {"type": "credit_card", "statement_close_day": 5, "payment_due_day": 12})):
        ids[name] = (await _post(client, h, "/api/accounts", {"name": name, "type": "checking", "currency": "BRL",
                                                               **extra}))["id"]
    for name in ("Electronics", "Rent", "Hobbies"):
        ids[name] = (await _post(client, h, "/api/categories", {"name": f"Synthetic {name}", "icon": "circle",
                                                                "color": "#3B82F6"}))["id"]
    group = await _post(client, h, "/api/groups", {"name": "Synthetic Flat", "kind": "social",
                                                   "default_currency": "BRL"})
    me = await _post(client, h, f"/api/groups/{group['id']}/members", {"name": "Me", "is_self": True})
    mate = await _post(client, h, f"/api/groups/{group['id']}/members", {"name": "Synthetic Roommate"})
    halves = {"share_type": "equal", "splits": [{"group_member_id": me["id"]}, {"group_member_id": mate["id"]}]}
    await _post(client, h, "/api/recurring-transactions", {
        "account_id": ids["Checking"], "description": "Synthetic Rent", "amount": "1000", "currency": "BRL",
        "type": "debit", "frequency": "monthly", "day_of_month": 5, "start_date": "2026-09-05",
        "category_id": ids["Rent"], "auto_generate": False,
    })

    async def row(account, amount, when, category, description, **extra):
        return (await _post(client, h, "/api/transactions", {
            "account_id": ids[account], "description": description, "amount": amount, "date": when,
            "type": "debit", "category_id": ids[category], **extra,
        }))["id"]

    for when in ("2026-09-05", "2026-10-05"):
        await row("Checking", "1000", when, "Rent", "Synthetic Rent", splits=halves)
    await row("Checking", "300", "2026-09-10", "Electronics", "Synthetic headphones", splits=halves)
    await row("ARS Account", "10000", "2026-12-10", "Electronics", "Synthetic cable", status="pending",
              currency="ARS", amount_primary="50.00")
    await row("Card", "20", "2026-12-02", "Electronics", "Synthetic adapter", status="pending", currency="USD",
              amount_primary="100.00")
    await row("USD Account", "10", "2026-12-03", "Electronics", "Synthetic charger", status="pending",
              amount_primary="50.00")
    gift = await row("Checking", "80", "2026-10-15", "Electronics", "Synthetic gift")
    await data.add(session, TransactionSplit(id=uuid.uuid4(), transaction_id=uuid.UUID(gift),
                                             workspace_id=test_workspace.id, group_member_id=uuid.UUID(mate["id"]),
                                             share_amount=D("80.00"), share_type="exact"))
    await data.add(session, Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=uuid.UUID(ids["Checking"]),
        description="Synthetic settle up", amount=D("50"), amount_primary=D("50"), currency="BRL", type="credit",
        status="posted", date=date(2026, 10, 20), effective_date=date(2026, 10, 20),
        category_id=uuid.UUID(ids["Hobbies"]), source="settlement",
    ))
    await session.execute(update(Account).where(Account.id == uuid.UUID(ids["USD Account"])).values(currency="usd "))
    await session.commit()
    budget = await _post(client, h, "/api/budgets", {"category_id": ids["Hobbies"], "amount": "40",
                                                     "month": "2026-10-01"})
    r = await client.patch(f"/api/budgets/{budget['id']}", json={"amount": "0"}, headers=h)
    assert r.status_code == 200, r.text

    # Another member of the workspace pays a 200 hobby and splits it with the user.
    partner = User(id=uuid.uuid4(), email="partner@example.invalid", hashed_password="x", is_active=True)
    await data.add(session, partner)
    await data.add(session, WorkspaceMember(id=uuid.uuid4(), workspace_id=test_workspace.id, user_id=partner.id,
                                            role="editor"))
    shared = Group(id=uuid.uuid4(), user_id=partner.id, workspace_id=test_workspace.id, name="Synthetic Club",
                   default_currency="BRL")
    await data.add(session, shared)
    own = GroupMember(id=uuid.uuid4(), group_id=shared.id, workspace_id=test_workspace.id, name="Partner",
                      linked_user_id=partner.id, is_self=True)
    viewer = GroupMember(id=uuid.uuid4(), group_id=shared.id, workspace_id=test_workspace.id, name="User",
                         linked_user_id=test_user.id, is_self=False)
    await data.add(session, own, viewer)
    account = Account(id=uuid.uuid4(), user_id=partner.id, workspace_id=test_workspace.id, name="Partner Checking",
                      type="checking", balance=D("0"), currency="BRL")
    await data.add(session, account)
    hobby = Transaction(
        id=uuid.uuid4(), user_id=partner.id, workspace_id=test_workspace.id, account_id=account.id,
        description="Synthetic climbing", amount=D("200"), amount_primary=D("200"), currency="BRL", type="debit",
        status="posted", date=date(2026, 10, 12), effective_date=date(2026, 10, 12),
        category_id=uuid.UUID(ids["Hobbies"]), source="manual",
    )
    await data.add(session, hobby)
    await data.add(session, *[TransactionSplit(
        id=uuid.uuid4(), transaction_id=hobby.id, workspace_id=test_workspace.id, group_member_id=m.id,
        share_amount=D("100.00"), share_type="exact") for m in (own, viewer)])
    r = await client.put("/api/forecast/settings", json={"method": "mean", "lookback_months": 2}, headers=h)
    assert r.status_code == 200, r.text
    return ids


@pytest.mark.asyncio
async def test_estimate_reads_shares_rules_and_rates_by_hand(client, auth_headers, ids):
    r = await client.get("/api/forecast/discretionary-estimate?view=cash_flow", headers=auth_headers)
    assert r.status_code == 200, r.text
    estimate = r.json()
    history = {m["month"]: m for m in estimate["history"]}
    assert (D(history["2026-09"]["counted"]), D(history["2026-10"]["counted"])) == (D("150"), D("100"))
    assert D(history["2026-09"]["scheduled"]) == D("500")  # the rent, at the user's half, left out as the rule's
    months = {m["month"]: m for m in estimate["months"]}
    assert D(months["2026-12"]["estimate"]) == D("125")
    assert D(months["2026-12"]["scheduled"]) == D("205")
    assert "Synthetic gift" not in {e["description"] for e in estimate["largest_expenses"]}

    # Budgets count the same shares.
    for month, name, amount in (("2026-09-01", "Electronics", "150"), ("2026-10-01", "Hobbies", "100")):
        r = await client.get(f"/api/budgets/comparison?month={month}", headers=auth_headers)
        rows = {row["category_name"]: row for row in r.json()}
        assert D(rows[f"Synthetic {name}"]["actual_amount"]) == D(amount), month


@pytest.mark.asyncio
async def test_predictive_estimate_reads_the_same_shares(client, auth_headers, ids):
    r = await client.get("/api/forecast/discretionary-estimate?view=predictive", headers=auth_headers)
    assert r.status_code == 200, r.text
    estimate = r.json()
    history = {m["month"]: m for m in estimate["history"]}
    assert (D(history["2026-09"]["counted"]), D(history["2026-10"]["counted"])) == (D("150"), D("100"))
    months = {m["month"]: m for m in estimate["months"]}
    assert D(months["2026-12"]["scheduled"]) == D("165")


@pytest.mark.asyncio
async def test_mcp_zero_budget_has_no_remaining(client, auth_headers, session, test_user, ids):
    result = await REGISTRY["get_budget_vs_actual"].handler(
        session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()), month="2026-10-01")
    hobbies = {item["category_name"]: item for item in result["items"]}["Synthetic Hobbies"]
    assert (hobbies["budget_amount"], hobbies["actual_amount"], hobbies["remaining"]) == (0.0, 100.0, None)
