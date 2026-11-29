"""Synthetic history for the F-003 estimate tests (issue #9). Never real data.

Today is 2026-11-20. Checking (BRL) opened with 20,000 in January. Window May to October 2026.
"Living" spending per month: May 1,180; Jun 1,240; Jul 1,210; Aug 1,200; Sep 1,150; Oct 1,300.
Wedding catering 5,200 in "Events" on Aug 14. Rent 1,500 on the 5th from an active rule (its rows
are linked to it). Salary 4,000 on the 1st, typed by hand (no rule). November so far: Living 900.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.fork.discretionary_estimate_schemas import DiscretionaryEstimateExplanation
from app.fork.models import ForecastCategoryExclusion, ForecastSettings, ForecastTransactionExclusion
from app.models.account import Account
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction

from tests.fork import _budget_data as data

TODAY = data.TODAY
LIVING = {5: "1180", 6: "1240", 7: "1210", 8: "1200", 9: "1150", 10: "1300"}
# A different shop each month, so the recurring detector sees no pattern in the spending.
SHOPS = {5: "Bakery Alpha", 6: "Pharmacy Beta", 7: "Market Gamma", 8: "Garden Delta", 9: "Bookshop Epsilon",
         10: "Cinema Zeta", 11: "Hardware Eta"}


@dataclass
class Example:
    checking: Account
    living: Category
    events: Category
    salary: Category
    housing: Category
    rent_rule: RecurringTransaction
    catering: Transaction


async def example(session, user, ws) -> Example:
    checking = await data.account(session, user, ws)
    living = await data.category(session, user, ws, "Living")
    events = await data.category(session, user, ws, "Events")
    salary = await data.category(session, user, ws, "Salary")
    housing = await data.category(session, user, ws, "Housing")
    await data.txn(session, user, ws, checking, "20000", date(2026, 1, 1), "credit", source="opening_balance")
    rent = await data.recurring(session, user, ws, checking, "1500", date(2026, 12, 5), cat=housing)
    rent.start_date = date(2026, 1, 5)
    await session.commit()
    for month, amount in LIVING.items():
        spent = await data.txn(session, user, ws, checking, amount, date(2026, month, 10), cat=living)
        spent.description = spent.payee = SHOPS[month]
        await data.txn(session, user, ws, checking, "4000", date(2026, month, 1), "credit", cat=salary)
        paid = await data.txn(session, user, ws, checking, "1500", date(2026, month, 5), cat=housing)
        paid.recurring_transaction_id = rent.id
    await data.txn(session, user, ws, checking, "4000", date(2026, 11, 1), "credit", cat=salary)
    paid = await data.txn(session, user, ws, checking, "1500", date(2026, 11, 5), cat=housing)
    paid.recurring_transaction_id = rent.id
    spent = await data.txn(session, user, ws, checking, "900", date(2026, 11, 3), cat=living)
    spent.description = spent.payee = SHOPS[11]
    catering = await data.txn(session, user, ws, checking, "5200", date(2026, 8, 14), cat=events)
    catering.description = catering.payee = "Wedding catering"
    await session.commit()
    return Example(checking, living, events, salary, housing, rent, catering)


async def named(session, tx, name):
    tx.description = tx.payee = name
    await session.commit()
    return tx


async def settings(session, ws, method="median", lookback=6, fixed=None, currency="BRL"):
    row = ForecastSettings(
        id=uuid.uuid4(), workspace_id=ws.id, method=method, lookback_months=lookback,
        fixed_amount=Decimal(fixed) if fixed is not None else None,
        fixed_currency=currency if fixed is not None else None,
    )
    return await data.add(session, row)


async def exclude_transaction(session, ws, tx):
    return await data.add(session, ForecastTransactionExclusion(
        id=uuid.uuid4(), workspace_id=ws.id, transaction_id=tx.id,
    ))


async def exclude_category(session, ws, cat):
    return await data.add(session, ForecastCategoryExclusion(
        id=uuid.uuid4(), workspace_id=ws.id, category_id=cat.id,
    ))


def explanation(response) -> DiscretionaryEstimateExplanation:
    """The response's F-003 explanation; fails when the response is upstream's plain one."""
    value = getattr(response, "discretionary_estimate", None)
    assert isinstance(value, DiscretionaryEstimateExplanation)
    return value
