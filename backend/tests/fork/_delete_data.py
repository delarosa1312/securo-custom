"""Synthetic installment purchases for the #33 delete and cancel tests."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.transaction import Transaction
from app.schemas.transaction import InstallmentSeriesCreate, TransactionCreate
from app.services.transaction_service import create_installment_series
from tests.fork._transfer_data import account

# The issue's example: two parcels paid, two pending.
APPLIANCE = (("75.04", "posted"), ("75.03", "posted"), ("74.90", "pending"), ("74.90", "pending"))


async def card(session, user, ws, name="Synthetic Card"):
    acc = await account(session, user, ws, name, type_="credit_card", opening="0")
    await session.commit()
    return acc


async def purchase(
    session, user, ws, acc, parcels=APPLIANCE, *, description="Synthetic Appliance", start: date | None = None,
    category_id=None,
) -> list[Transaction]:
    """A series made in Securo (series id), then each parcel set to its own amount and status."""
    rows = await create_installment_series(
        session, ws.id, user.id,
        InstallmentSeriesCreate(
            base=TransactionCreate(
                account_id=acc.id, description=description, amount=Decimal(parcels[0][0]),
                date=start or app_today() - timedelta(days=45), type="debit", currency=acc.currency,
                category_id=category_id,
            ),
            installments=len(parcels),
        ),
    )
    total = sum((Decimal(amount) for amount, _ in parcels), Decimal("0"))
    for row, (amount, status) in zip(rows, parcels):
        row.amount = Decimal(amount)
        row.amount_primary = Decimal(amount)
        row.status = status
        row.installment_total_amount = total
    await session.commit()
    return rows


async def series_rows(session, ws, series_id) -> list[Transaction]:
    found = await session.execute(
        select(Transaction)
        .where(Transaction.workspace_id == ws.id, Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number)
        .execution_options(populate_existing=True)
    )
    return list(found.scalars().all())


async def snapshot(session, ws) -> list[tuple]:
    """Every row of the workspace with the fields a delete or a recompute would touch."""
    found = await session.execute(
        select(
            Transaction.id, Transaction.amount, Transaction.status, Transaction.total_installments,
            Transaction.installment_total_amount, Transaction.transfer_pair_id,
        ).where(Transaction.workspace_id == ws.id).order_by(Transaction.id)
    )
    return [tuple(row) for row in found.all()]


def ids(rows) -> list[str]:
    return [str(row.id) for row in rows]


def new_id() -> str:
    return str(uuid.uuid4())
