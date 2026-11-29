"""F-007 (issue #10): an installment series' stored count and total follow its rows after a delete (Q26), and a
"This and future" edit leaves the amount of a later parcel already posted (Q25). Synthetic data."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.transaction import Transaction
from app.schemas.transaction import InstallmentSeriesCreate, TransactionUpdate
from app.services.transaction_service import (
    bulk_delete_transactions,
    create_installment_series,
    delete_transaction,
    update_transaction,
)
from tests.fork._lifecycle_data import other_workspace
from tests.fork._transfer_data import account

pytestmark = pytest.mark.asyncio


async def _laptop(session, user, ws, *, amount="150.00", parcels=10, currency="BRL") -> list[Transaction]:
    card = await account(session, user, ws, "Synthetic Card", type_="credit_card", currency=currency, opening="0")
    await session.commit()
    payload = InstallmentSeriesCreate(
        base={
            "description": "Synthetic Laptop", "amount": Decimal(amount),
            # From tomorrow, so every parcel after the first is still to come (#44).
            "date": app_today() + timedelta(days=1),
            "type": "debit", "account_id": card.id, "currency": currency,
        },
        installments=parcels,
    )
    return await create_installment_series(session, ws.id, user.id, payload)


async def _rows(session, ws, series_id) -> list[Transaction]:
    result = await session.execute(
        select(Transaction)
        .where(Transaction.workspace_id == ws.id, Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


def _state(rows) -> tuple[list[int], set[int], set[Decimal]]:
    return (
        [r.installment_number for r in rows],
        {r.total_installments for r in rows},
        {Decimal(str(r.installment_total_amount)) for r in rows},
    )


# --- A: count and total after a delete (Q26) ---------------------------------------------------------------


async def test_cancel_from_a_parcel_drops_count_and_total(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await delete_transaction(session, series[7].id, test_workspace.id, apply_to="future")

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 2, 3, 4, 5, 6, 7], {7}, {Decimal("1050.00")})


async def test_middle_parcel_deleted_alone_keeps_count_and_sums_the_rest(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await delete_transaction(session, series[1].id, test_workspace.id)

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 3, 4, 5, 6, 7, 8, 9, 10], {10}, {Decimal("1350.00")})

    # Then the rest cancelled from parcel 8: the highest number left, never renumbered.
    await delete_transaction(session, series[7].id, test_workspace.id, apply_to="future")
    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 3, 4, 5, 6, 7], {7}, {Decimal("900.00")})


async def test_last_parcel_deleted_alone_lowers_count(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await delete_transaction(session, series[9].id, test_workspace.id)

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 2, 3, 4, 5, 6, 7, 8, 9], {9}, {Decimal("1350.00")})


async def test_findings_case_reads_seven_charges_totaling_860(session, test_user, test_workspace):
    """The evidence of the findings comment: parcel 2 deleted alone, 4 on at 140, cancelled from 8."""
    series = await _laptop(session, test_user, test_workspace)
    await delete_transaction(session, series[1].id, test_workspace.id)
    await update_transaction(
        session, series[3].id, test_workspace.id, test_user.id,
        TransactionUpdate(amount=Decimal("140.00"), apply_to="future"),
    )
    await delete_transaction(session, series[7].id, test_workspace.id, apply_to="future")

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 3, 4, 5, 6, 7], {7}, {Decimal("860.00")})


async def test_delete_all_keeps_the_posted_parcel(session, test_user, test_workspace):
    """#44: "All installments" takes the parcels still to come; the posted first one stays and reads 1/1."""
    series = await _laptop(session, test_user, test_workspace)
    assert await delete_transaction(session, series[4].id, test_workspace.id, apply_to="all") is True
    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1], {1}, {Decimal("150.00")})


async def test_bulk_delete_recomputes_each_series(session, test_user, test_workspace):
    laptop = await _laptop(session, test_user, test_workspace)
    phone = await _laptop(session, test_user, test_workspace, amount="33.33", parcels=3)
    await bulk_delete_transactions(session, test_workspace.id, [laptop[8].id, laptop[9].id, phone[1].id])

    assert _state(await _rows(session, test_workspace, laptop[0].installment_series_id)) == (
        [1, 2, 3, 4, 5, 6, 7, 8], {8}, {Decimal("1200.00")},
    )
    # Decimal to the cent: two parcels of 33.33 left, count stays 3 (parcel 3 is still there).
    assert _state(await _rows(session, test_workspace, phone[0].installment_series_id)) == (
        [1, 3], {3}, {Decimal("66.66")},
    )


async def test_series_with_a_synchronized_parcel_keeps_the_bank_figures(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    # A bank sync took parcel 1 over (it keeps the series id); the bank owns the count and total.
    series[0].source = "sync"
    await session.commit()
    await delete_transaction(session, series[7].id, test_workspace.id, apply_to="future")

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 2, 3, 4, 5, 6, 7], {10}, {Decimal("1500.00")})


async def test_fingerprint_only_rows_are_left_alone(session, test_user, test_workspace):
    """Parcels with no series id (bank or legacy) keep what was stored, whatever is deleted around them."""
    card = await account(session, test_user, test_workspace, "Bank Card", type_="credit_card", opening="0")
    rows = [
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id,
            description="Synthetic Bank Purchase", amount=Decimal("50.00"), currency="BRL",
            date=app_today() + timedelta(days=31 * n), type="debit", source="manual", status="pending",
            installment_number=n, total_installments=3, installment_total_amount=Decimal("150.00"),
            installment_purchase_date=app_today() + timedelta(days=31),
        )
        for n in (1, 2, 3)
    ]
    session.add_all(rows)
    await session.commit()
    await delete_transaction(session, rows[1].id, test_workspace.id, apply_to="future")

    left = await session.get(Transaction, rows[0].id, populate_existing=True)
    assert (left.total_installments, left.installment_total_amount) == (3, Decimal("150.00"))


async def test_recompute_stays_in_the_workspace(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    other = await other_workspace(session, test_user)
    stranger = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=other.id, account_id=series[0].account_id,
        description="Other workspace row", amount=Decimal("999.00"), currency="BRL", date=date(2026, 9, 12),
        type="debit", source="manual", installment_number=11, total_installments=11,
        installment_total_amount=Decimal("999.00"), installment_purchase_date=date(2026, 9, 12),
        installment_series_id=series[0].installment_series_id,
    )
    session.add(stranger)
    await session.commit()
    await delete_transaction(session, series[7].id, test_workspace.id, apply_to="future")

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 2, 3, 4, 5, 6, 7], {7}, {Decimal("1050.00")})
    stranger_after = await session.get(Transaction, stranger.id, populate_existing=True)
    assert (stranger_after.total_installments, stranger_after.installment_total_amount) == (11, Decimal("999.00"))


async def test_rest_delete_reports_the_new_count_and_total(client, auth_headers, test_account):
    created = await client.post(
        "/api/transactions/installments",
        headers=auth_headers,
        json={
            "base": {
                "account_id": str(test_account.id), "description": "Synthetic Desk", "amount": "150.00",
                "date": (app_today() + timedelta(days=1)).isoformat(), "type": "debit",
            },
            "installments": 10,
        },
    )
    items = created.json()
    response = await client.delete(
        f"/api/transactions/{items[7]['id']}", headers=auth_headers, params={"apply_to": "future"},
    )
    assert response.status_code == 204

    read = await client.get(f"/api/transactions/{items[0]['id']}", headers=auth_headers)
    assert read.json()["total_installments"] == 7
    assert Decimal(str(read.json()["installment_total_amount"])) == Decimal("1050.00")


# --- C: "This and future" leaves a later posted parcel's amount (Q25) ------------------------------------


async def test_future_edit_leaves_a_paid_ahead_parcel(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await update_transaction(session, series[5].id, test_workspace.id, test_user.id, TransactionUpdate(status="posted"))
    await update_transaction(
        session, series[3].id, test_workspace.id, test_user.id,
        TransactionUpdate(amount=Decimal("140.00"), description="Synthetic Laptop Pro", apply_to="future"),
    )

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    amounts = {r.installment_number: r.amount for r in rows}
    assert amounts == {
        1: Decimal("150.00"), 2: Decimal("150.00"), 3: Decimal("150.00"), 4: Decimal("140.00"),
        5: Decimal("140.00"), 6: Decimal("150.00"), 7: Decimal("140.00"), 8: Decimal("140.00"),
        9: Decimal("140.00"), 10: Decimal("140.00"),
    }
    # The rest of the edit still reaches the paid parcel; the total is the sum of the rows.
    assert {r.description for r in rows if (r.installment_number or 0) >= 4} == {"Synthetic Laptop Pro"}
    assert {r.installment_total_amount for r in rows} == {Decimal("1440.00")}


async def test_future_edit_keeps_a_paid_parcels_currency_with_its_amount(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await update_transaction(session, series[5].id, test_workspace.id, test_user.id, TransactionUpdate(status="posted"))
    await update_transaction(
        session, series[3].id, test_workspace.id, test_user.id,
        TransactionUpdate(amount=Decimal("30.00"), currency="USD", apply_to="future"),
    )

    rows = {r.installment_number: r for r in await _rows(session, test_workspace, series[0].installment_series_id)}
    assert (rows[6].amount, rows[6].currency) == (Decimal("150.00"), "BRL")
    assert (rows[7].amount, rows[7].currency) == (Decimal("30.00"), "USD")


async def test_all_installments_still_reprices_paid_parcels(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await update_transaction(session, series[5].id, test_workspace.id, test_user.id, TransactionUpdate(status="posted"))
    await update_transaction(
        session, series[3].id, test_workspace.id, test_user.id,
        TransactionUpdate(amount=Decimal("140.00"), apply_to="all"),
    )

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert {r.amount for r in rows} == {Decimal("140.00")}


async def test_future_edit_from_a_posted_parcel_changes_that_parcel(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    await update_transaction(session, series[3].id, test_workspace.id, test_user.id, TransactionUpdate(status="posted"))
    await update_transaction(
        session, series[3].id, test_workspace.id, test_user.id,
        TransactionUpdate(amount=Decimal("140.00"), apply_to="future"),
    )

    rows = {r.installment_number: r.amount for r in await _rows(session, test_workspace, series[0].installment_series_id)}
    assert rows[4] == Decimal("140.00")
    assert rows[5] == Decimal("140.00")
    assert rows[3] == Decimal("150.00")


async def test_future_edit_keeps_amount_primary_and_fx_but_takes_type_and_account(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    series[5].amount_primary = Decimal("150.00")
    series[5].fx_rate_used = Decimal("1")
    await session.commit()
    await update_transaction(session, series[5].id, test_workspace.id, test_user.id, TransactionUpdate(status="posted"))
    other_card = await account(session, test_user, test_workspace, "Second Card", type_="credit_card", opening="0")
    await session.commit()
    await update_transaction(
        session, series[3].id, test_workspace.id, test_user.id,
        TransactionUpdate(
            amount=Decimal("140.00"), amount_primary=Decimal("140.00"), fx_rate_used=Decimal("1"),
            account_id=other_card.id, type="credit", apply_to="future",
        ),
    )

    paid = {r.installment_number: r for r in await _rows(session, test_workspace, series[0].installment_series_id)}[6]
    assert (paid.amount, paid.amount_primary, paid.fx_rate_used) == (Decimal("150.00"), Decimal("150.00"), Decimal("1"))
    assert (paid.account_id, paid.type) == (other_card.id, "credit")


# --- Review findings ---------------------------------------------------------------------------------------


async def test_parcel_deleted_as_the_other_transfer_leg_recomputes_its_series(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    savings = await account(session, test_user, test_workspace, "Synthetic Savings", type_="savings", opening="0")
    pair = uuid.uuid4()
    credit = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=savings.id,
        description="Synthetic transfer in", amount=Decimal("150.00"), currency="BRL", date=series[9].date,
        type="credit", source="manual", status="pending", transfer_pair_id=pair,
    )
    series[9].transfer_pair_id = pair
    session.add(credit)
    await session.commit()
    await delete_transaction(session, credit.id, test_workspace.id)

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 2, 3, 4, 5, 6, 7, 8, 9], {9}, {Decimal("1350.00")})


async def test_bulk_delete_of_the_other_transfer_leg_recomputes_its_series(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    savings = await account(session, test_user, test_workspace, "Synthetic Savings", type_="savings", opening="0")
    pair = uuid.uuid4()
    credit = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=savings.id,
        description="Synthetic transfer in", amount=Decimal("150.00"), currency="BRL", date=series[9].date,
        type="credit", source="manual", status="pending", transfer_pair_id=pair,
    )
    series[9].transfer_pair_id = pair
    session.add(credit)
    await session.commit()
    await bulk_delete_transactions(session, test_workspace.id, [credit.id])

    rows = await _rows(session, test_workspace, series[0].installment_series_id)
    assert _state(rows) == ([1, 2, 3, 4, 5, 6, 7, 8, 9], {9}, {Decimal("1350.00")})


async def test_deleting_the_synchronized_parcel_still_keeps_the_bank_figures(session, test_user, test_workspace):
    series = await _laptop(session, test_user, test_workspace)
    series[0].source = "sync"
    await session.commit()
    await delete_transaction(session, series[0].id, test_workspace.id)

    rows = await _rows(session, test_workspace, series[1].installment_series_id)
    assert _state(rows) == ([2, 3, 4, 5, 6, 7, 8, 9, 10], {10}, {Decimal("1500.00")})


async def test_future_split_edit_leaves_a_paid_ahead_parcels_split(client, auth_headers, test_categories):
    food, home, _ = test_categories
    acct = (await client.post(
        "/api/accounts", headers=auth_headers,
        json={"name": "Synthetic Wallet", "type": "checking", "balance": 0, "currency": "USD"},
    )).json()

    def exact(a, b):
        return {"share_type": "exact", "lines": [
            {"category_id": str(food.id), "amount": a}, {"category_id": str(home.id), "amount": b},
        ]}

    created = (await client.post(
        "/api/transactions/installments", headers=auth_headers,
        json={"installments": 10, "base": {
            "account_id": acct["id"], "description": "Synthetic Sofa", "amount": 150, "date": "2026-09-12",
            "type": "debit", "currency": "USD", "category_lines": exact(100, 50),
        }},
    )).json()
    assert (await client.patch(
        f"/api/transactions/{created[5]['id']}", headers=auth_headers, json={"status": "posted"},
    )).status_code == 200

    resp = await client.patch(
        f"/api/transactions/{created[3]['id']}", headers=auth_headers,
        json={"amount": 200, "category_lines": exact(130, 70), "category_id": None, "apply_to": "future"},
    )
    assert resp.status_code == 200, resp.text

    def lines(row_id):
        return client.get(f"/api/transactions/{row_id}", headers=auth_headers)

    paid = (await lines(created[5]["id"])).json()
    later = (await lines(created[6]["id"])).json()
    assert Decimal(str(paid["amount"])) == Decimal("150")
    assert [Decimal(str(line["amount"])) for line in paid["category_lines"]] == [Decimal("100"), Decimal("50")]
    assert Decimal(str(later["amount"])) == Decimal("200")
    assert [Decimal(str(line["amount"])) for line in later["category_lines"]] == [Decimal("130"), Decimal("70")]


async def test_rest_bulk_delete_reports_the_new_count_and_total(client, auth_headers, test_account):
    items = (await client.post(
        "/api/transactions/installments", headers=auth_headers,
        json={"base": {
            "account_id": str(test_account.id), "description": "Synthetic Lamp", "amount": "20.00",
            "date": "2026-09-12", "type": "debit",
        }, "installments": 5},
    )).json()
    response = await client.post(
        "/api/transactions/bulk-delete", headers=auth_headers,
        json={"transaction_ids": [items[3]["id"], items[4]["id"]]},
    )
    assert response.json() == {"deleted": 2}

    read = (await client.get(f"/api/transactions/{items[0]['id']}", headers=auth_headers)).json()
    assert (read["total_installments"], Decimal(str(read["installment_total_amount"]))) == (3, Decimal("60.00"))
