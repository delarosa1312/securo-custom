"""#28 with #27: paying off a recognized series keeps the parcels never imported in its total. Its stored total moves
by what the payoff changes (the parcels removed go, the paid parcel counts at the amount paid) and the count ends at
the last parcel left; it is never recomputed from the rows Securo holds. Synthetic data."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.fork import installment_payoff as payoff
from app.fork import installment_recognition as recognition
from app.models.transaction import Transaction
from tests.fork._delete_data import card
from tests.fork.test_installment_recognition import STORE, imported


@pytest.mark.asyncio
async def test_paying_off_a_recognized_series_keeps_the_parcels_never_imported(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    today = app_today()
    # Parcels 3 and 4 of 10 posted, 5 and 6 still to come; 1 and 2 never imported.
    rows = []
    for n, offset in ((3, -60), (4, -30), (5, 1), (6, 31)):
        row = await imported(session, test_user, test_workspace, acc, f"{STORE} PARC 0{n}/10", on=today + timedelta(days=offset))
        row.status = "posted" if offset < 0 else "pending"
        rows.append(row)
    await session.commit()
    ws_id, user_id, ids = test_workspace.id, test_user.id, [row.id for row in rows]
    applied = await recognition.apply(session, ws_id, ids)
    assert applied["estimated_total"] == Decimal("450.00")

    # From 5/10 for 80.00: 6/10 goes. 450.00 - 45.00 (6) - 45.00 (5 as it was) + 80.00 = 440.00; the count ends at 5.
    preview = await payoff.preview_payoff(session, ws_id, ids[2], amount=Decimal("80.00"))
    assert (preview["series_after"]["parcels"], preview["series_after"]["total"]) == (5, Decimal("440.00"))
    await payoff.apply_payoff(
        session, ws_id, user_id, ids[2], paid_on=None, amount=Decimal("80.00"), transaction_ids=[ids[3]],
    )

    left = (await session.execute(
        select(Transaction.installment_number, Transaction.amount, Transaction.total_installments, Transaction.installment_total_amount)
        .where(Transaction.installment_series_id.is_not(None), Transaction.workspace_id == ws_id)
        .order_by(Transaction.installment_number).execution_options(populate_existing=True)
    )).all()
    assert [tuple(row) for row in left] == [
        (3, Decimal("45.00"), 5, Decimal("440.00")),
        (4, Decimal("45.00"), 5, Decimal("440.00")),
        (5, Decimal("80.00"), 5, Decimal("440.00")),
    ]
