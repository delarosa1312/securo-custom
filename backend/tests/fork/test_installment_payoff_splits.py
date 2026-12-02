"""#27: a purchase split with a group or across categories follows the amount paid. "Synthetic Desk" 5 x 100.00 paid
off at 2/5 for 400.00 (the default) or 350.00. Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.app_clock import app_today
from app.models.group import Group, GroupMember
from app.models.transaction import Transaction
from app.models.transaction_category_line import TransactionCategoryLine
from app.models.transaction_split import TransactionSplit
from app.schemas.transaction_category_line import TransactionCategoryLineInput, TransactionCategoryLinesInput
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import category_line_service, split_service
from tests.fork import _budget_data as data
from tests.fork._delete_data import card, purchase, series_rows

pytestmark = pytest.mark.asyncio

DESK = (("100.00", "posted"),) + (("100.00", "pending"),) * 4


async def _desk(session, user, ws):
    acc = await card(session, user, ws)
    return await purchase(session, user, ws, acc, DESK, description="Synthetic Desk", start=app_today() - timedelta(days=20))


async def _group(session, ws, user):
    group = Group(id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, name="Synthetic Roomies", kind="expense",
                  default_currency="BRL")
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Me", is_self=True)
    alex = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Synthetic Alex")
    session.add_all([group, me, alex])
    await session.commit()
    return me, alex


async def _pay(client, headers, rows, **extra):
    preview = (await client.post(f"/api/transactions/{rows[1].id}/pay-off", headers=headers,
                                 json={"preview": True, **extra})).json()
    applied = await client.post(f"/api/transactions/{rows[1].id}/pay-off", headers=headers, json=preview["apply_body"])
    assert applied.status_code == 200, applied.text
    return preview


async def _shares(session, tx_id) -> list[Decimal]:
    found = await session.execute(
        select(TransactionSplit.share_amount).where(TransactionSplit.transaction_id == tx_id)
        .order_by(TransactionSplit.id).execution_options(populate_existing=True)
    )
    return list(found.scalars().all())


async def test_an_equal_group_split_follows_the_amount_paid(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    me, alex = await _group(session, test_workspace, test_user)
    equal = TransactionSplitsInput(share_type="equal", splits=[
        TransactionSplitInput(group_member_id=me.id), TransactionSplitInput(group_member_id=alex.id),
    ])
    for row in rows:
        await split_service.replace_splits(session, row, equal, test_user.id)
    await session.commit()

    preview = await _pay(client, auth_headers, rows)
    assert preview["payment"]["warning_codes"] == ["group_split"]
    assert all("group_split" in row["warning_codes"] for row in preview["removed"])
    owed = await session.scalar(
        select(func.sum(TransactionSplit.share_amount))
        .join(Transaction, Transaction.id == TransactionSplit.transaction_id)  # SQLite keeps a deleted row's shares
        .where(TransactionSplit.group_member_id == alex.id)
    )
    assert owed == Decimal("250.00")  # 50.00 for 1/5 and 200.00 for the payment, as before the payoff
    assert sorted(await _shares(session, rows[1].id)) == [Decimal("200.00"), Decimal("200.00")]


async def test_exact_shares_are_scaled(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    me, alex = await _group(session, test_workspace, test_user)
    exact = TransactionSplitsInput(share_type="exact", splits=[
        TransactionSplitInput(group_member_id=me.id, share_amount=Decimal("66.67")),
        TransactionSplitInput(group_member_id=alex.id, share_amount=Decimal("33.33")),
    ])
    await split_service.replace_splits(session, rows[1], exact, test_user.id)
    await session.commit()

    await _pay(client, auth_headers, rows, amount="350.00")
    shares = await _shares(session, rows[1].id)
    assert sum(shares) == Decimal("350.00")
    assert sorted(shares) == [Decimal("116.66"), Decimal("233.34")]


async def test_a_category_split_follows_the_amount_paid(client, auth_headers, session, test_user, test_workspace):
    rows = await _desk(session, test_user, test_workspace)
    office = await data.category(session, test_user, test_workspace, "Synthetic Office")
    home = await data.category(session, test_user, test_workspace, "Synthetic Home")
    percent = TransactionCategoryLinesInput(share_type="percent", lines=[
        TransactionCategoryLineInput(category_id=office.id, share_pct=Decimal("60")),
        TransactionCategoryLineInput(category_id=home.id, share_pct=Decimal("40")),
    ])
    for row in rows:
        row.category_id = None
        await category_line_service.replace_lines(session, row, percent)
    exact = TransactionCategoryLinesInput(share_type="exact", lines=[
        TransactionCategoryLineInput(category_id=office.id, amount=Decimal("70.00")),
        TransactionCategoryLineInput(category_id=home.id, amount=Decimal("30.00")),
    ])
    await session.commit()

    await _pay(client, auth_headers, rows)
    lines = list((await session.execute(
        select(TransactionCategoryLine.amount).where(TransactionCategoryLine.transaction_id == rows[1].id)
        .order_by(TransactionCategoryLine.position).execution_options(populate_existing=True)
    )).scalars().all())
    assert lines == [Decimal("240.00"), Decimal("160.00")]

    # Exact lines on another purchase, paid off with a discount: scaled, adding up to the amount paid.
    other = await _desk(session, test_user, test_workspace)
    await category_line_service.replace_lines(session, other[1], exact)
    await session.commit()
    await _pay(client, auth_headers, other, amount="333.33")
    lines = list((await session.execute(
        select(TransactionCategoryLine.amount).where(TransactionCategoryLine.transaction_id == other[1].id)
        .order_by(TransactionCategoryLine.position).execution_options(populate_existing=True)
    )).scalars().all())
    assert sum(lines) == Decimal("333.33") and lines == [Decimal("233.33"), Decimal("100.00")]
    left = await series_rows(session, test_workspace, other[0].installment_series_id)
    assert {(r.total_installments, r.installment_total_amount) for r in left} == {(2, Decimal("433.33"))}
