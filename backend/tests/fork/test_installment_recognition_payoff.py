"""#28 with #27: paying off a recognized series ends it at the paid parcel, and its total is those parcels: the ones
before it, recorded or never imported (at the amount recognition used for them), plus the amount paid. Neither the
rows Securo holds alone (which drop the parcels never imported) nor the stored total less what was removed (which
keeps the parcels after it that the payoff settles). Synthetic data."""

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

    # From 5/10 for 80.00: 6/10 goes and the series reads 5/5: 1 and 2 never imported (90.00), 3 and 4 (90.00), 5 paid
    # (80.00) = 260.00. Not 170.00 (the rows alone) and not 440.00 (which still holds 7 to 10).
    preview = await payoff.preview_payoff(session, ws_id, ids[2], amount=Decimal("80.00"))
    assert (preview["series_after"]["parcels"], preview["series_after"]["total"]) == (5, Decimal("260.00"))
    await payoff.apply_payoff(
        session, ws_id, user_id, ids[2], paid_on=None, amount=Decimal("80.00"), transaction_ids=[ids[3]],
    )

    left = (await session.execute(
        select(Transaction.installment_number, Transaction.amount, Transaction.total_installments, Transaction.installment_total_amount)
        .where(Transaction.installment_series_id.is_not(None), Transaction.workspace_id == ws_id)
        .order_by(Transaction.installment_number).execution_options(populate_existing=True)
    )).all()
    assert [tuple(row) for row in left] == [
        (3, Decimal("45.00"), 5, Decimal("260.00")),
        (4, Decimal("45.00"), 5, Decimal("260.00")),
        (5, Decimal("80.00"), 5, Decimal("260.00")),
    ]
    # Review #86 R3: an undo now would bring the rows back without what the payoff settled, and the payoff could not be
    # done again (5/10 is posted), so Undo is refused and the list says why.
    series_id = applied["series_id"]
    listed = (await recognition.preview(session, ws_id))["recognized"]
    assert [(s["series_id"], s["can_undo"]) for s in listed] == [(series_id, False)]
    import uuid as _uuid

    with pytest.raises(recognition.RecognitionRefused) as refused:
        await recognition.undo(session, ws_id, _uuid.UUID(series_id))
    assert refused.value.code == "not_undoable"
    assert await recognition.keeps_own_figures(session, ws_id, _uuid.UUID(series_id))
