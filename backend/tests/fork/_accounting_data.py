"""The #38 accounting workspace, built through the REST API. Synthetic data only.

Today is pinned to 2026-11-20. The figures it must produce were written by hand before the first run:
https://github.com/delarosa1312/securo-custom/issues/38#issuecomment-7274198570
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.models.fx_rate import FxRate

from tests.fork import _budget_data as data

TODAY = data.TODAY


@dataclass
class Workspace:
    ids: dict[str, str] = field(default_factory=dict)  # name -> id (accounts, categories, rows)


async def _post(client, headers, path, body):
    response = await client.post(path, json=body, headers=headers)
    assert response.status_code in (200, 201), f"{path}: {response.status_code} {response.text}"
    return response.json()


async def _rate(session, when: date, rate: str):
    await data.add(session, FxRate(
        id=uuid.uuid4(), base_currency="USD", quote_currency="BRL", date=when, rate=Decimal(rate), source="test",
    ))


async def build(client, headers, session) -> Workspace:
    ws = Workspace()
    ids = ws.ids
    await _rate(session, date(2026, 11, 1), "5.00")

    async def account(name, kind="checking", currency="BRL", **extra):
        ids[name] = (await _post(client, headers, "/api/accounts", {
            "name": name, "type": kind, "currency": currency, **extra,
        }))["id"]

    await account("Checking", balance="10000", balance_date="2026-09-01")
    await account("Savings", "savings")
    await account("Card", "credit_card", statement_close_day=5, payment_due_day=12)
    await account("USD Account", currency="USD")

    household = (await _post(client, headers, "/api/category-groups", {
        "name": "Synthetic Household", "icon": "home", "color": "#10B981",
    }))["id"]
    for name, group in (("Groceries", household), ("Cleaning", household), ("Restaurants", None),
                        ("Clothing", None), ("Electronics", None), ("Reimbursements", None)):
        body = {"name": f"Synthetic {name}", "icon": "circle", "color": "#3B82F6"}
        if group:
            body["group_id"] = group
        ids[name] = (await _post(client, headers, "/api/categories", body))["id"]
    for name, amount in (("Groceries", "800"), ("Cleaning", "200"), ("Restaurants", "300"), ("Clothing", "150")):
        await _post(client, headers, "/api/budgets", {
            "category_id": ids[name], "amount": amount, "month": "2026-11-01", "is_recurring": True,
        })

    group = await _post(client, headers, "/api/groups", {
        "name": "Synthetic Dinners", "kind": "social", "default_currency": "BRL",
    })
    me = await _post(client, headers, f"/api/groups/{group['id']}/members", {"name": "Me", "is_self": True})
    friend = await _post(client, headers, f"/api/groups/{group['id']}/members", {"name": "Synthetic Friend"})
    halves = {"share_type": "equal", "splits": [{"group_member_id": me["id"]}, {"group_member_id": friend["id"]}]}

    async def row(key, acct, amount, when, kind="debit", cat=None, status="posted", **extra):
        body = {
            "account_id": ids[acct], "description": f"Synthetic {key}", "amount": amount, "date": when.isoformat(),
            "type": kind, "status": status, **extra,
        }
        if cat:
            body["category_id"] = ids[cat]
        ids[key] = (await _post(client, headers, "/api/transactions", body))["id"]

    # History for the estimate (September and October).
    await row("sep electronics", "Checking", "400", date(2026, 9, 10), cat="Electronics")
    await row("sep electronics refund", "Checking", "100", date(2026, 9, 22), "credit", cat="Electronics")
    await row("oct electronics", "Checking", "150", date(2026, 10, 5), cat="Electronics")
    await row("oct restaurants", "Checking", "120", date(2026, 10, 8), cat="Restaurants")
    await row("oct cleaning", "Checking", "90", date(2026, 10, 20), cat="Cleaning")
    await row("oct electronics refund", "Checking", "200", date(2026, 10, 25), "credit", cat="Electronics")
    await row("oct reimbursement", "Checking", "50", date(2026, 10, 28), "credit", cat="Reimbursements")
    # November cases.
    await row("split purchase", "Checking", "500", date(2026, 11, 10), category_lines={
        "share_type": "exact",
        "lines": [{"category_id": ids["Groceries"], "amount": "300.00"},
                  {"category_id": ids["Electronics"], "amount": "200.00"}],
    })
    await row("shared dinner", "Checking", "120", date(2026, 11, 12), cat="Restaurants", splits=halves)
    await row("dinner reimbursement", "Checking", "40", date(2026, 11, 14), "credit", cat="Restaurants")
    await row("groceries reimbursement", "Checking", "100", date(2026, 11, 15), "credit", cat="Reimbursements")
    await row("clothing", "Checking", "250", date(2026, 11, 6), cat="Clothing")
    await row("clothing refund", "Checking", "50", date(2026, 11, 17), "credit", cat="Clothing")
    await row("cleaning", "Checking", "70", date(2026, 11, 8), cat="Cleaning")
    await row("cleaning refund of october", "Checking", "30", date(2026, 11, 9), "credit", cat="Cleaning")
    await row("card groceries", "Card", "240", date(2026, 11, 18), cat="Groceries")
    # Scheduled.
    await row("cleaning refund expected", "Checking", "25", date(2026, 12, 3), "credit", cat="Cleaning", status="pending")
    await row("cleaning order", "Checking", "80", date(2026, 12, 10), cat="Cleaning", status="pending")
    await row("shared dinner planned", "Checking", "100", date(2026, 12, 15), cat="Restaurants", status="pending",
              splits=halves)
    await row("usd dinner", "USD Account", "20", date(2026, 12, 20), cat="Restaurants", status="pending",
              currency="USD")
    await _post(client, headers, "/api/transactions/transfer", {
        "from_account_id": ids["Checking"], "to_account_id": ids["Savings"], "amount": "1000",
        "date": "2026-12-01", "description": "Synthetic move to savings",
    })
    await _post(client, headers, "/api/recurring-transactions", {
        "account_id": ids["Checking"], "description": "Synthetic dinner club", "amount": "45", "currency": "BRL",
        "type": "debit", "frequency": "monthly", "day_of_month": 25, "start_date": "2026-11-25",
        "category_id": ids["Restaurants"], "auto_generate": False,
    })
    # Today's rate arrives after the USD row was saved at 5.00 (R$ 100.00): D-019 reads it at 5.50.
    await _rate(session, TODAY, "5.50")
    return ws
