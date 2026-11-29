"""#33: an identical transaction already recorded is found; alike ones within three days are listed apart. Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.app_clock import app_today
from app.fork import repeat_guard
from app.models.transaction import Transaction
from tests.fork._delete_data import card
from tests.fork._lifecycle_data import other_workspace


def _credit(user, ws, acc, *, description="Refund Synthetic Appliance", amount="75.04", days=0, type_="credit"):
    return Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id, description=description,
        amount=Decimal(amount), currency="BRL", date=app_today() + timedelta(days=days), type=type_,
        source="manual", status="posted",
    )


async def _find(session, ws, acc, description="Refund Synthetic Appliance", amount="75.04", currency="BRL"):
    return await repeat_guard.find_repeats(
        session, ws.id, account_id=acc.id, type_="credit", amount=Decimal(amount), currency=currency,
        on=app_today(), description=description,
    )


@pytest.mark.asyncio
async def test_exact_repeat_is_refused_and_alike_rows_are_listed(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    same = _credit(test_user, test_workspace, acc, description="  refund synthetic appliance ")
    renamed = _credit(test_user, test_workspace, acc, description="Synthetic store credit")
    near = _credit(test_user, test_workspace, acc, days=-3)
    far = _credit(test_user, test_workspace, acc, days=4)
    debit = _credit(test_user, test_workspace, acc, type_="debit")
    other_amount = _credit(test_user, test_workspace, acc, amount="75.03")
    session.add_all([same, renamed, near, far, debit, other_amount])
    await session.commit()

    found = await _find(session, test_workspace, acc)
    assert [row.id for row in found.exact] == [same.id]
    assert {row.id for row in found.similar} == {renamed.id, near.id}
    fields = repeat_guard.preview_fields(found)
    assert [item["id"] for item in fields["already_recorded"]] == [str(same.id)]
    assert len(fields["similar_recorded"]) == 2
    message = repeat_guard.refusal(found)
    assert message is not None and message.startswith("Already recorded:") and "allow_duplicate=true" in message


@pytest.mark.asyncio
async def test_nothing_alike_adds_nothing(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    stranger = await other_workspace(session, test_user)
    elsewhere = await card(session, test_user, stranger, name="Other card")
    session.add(_credit(test_user, stranger, elsewhere))
    other_card = await card(session, test_user, test_workspace, name="Second card")
    session.add(_credit(test_user, test_workspace, other_card))
    await session.commit()

    found = await _find(session, test_workspace, acc)
    assert (found.exact, found.similar) == ([], [])
    assert repeat_guard.preview_fields(found) == {} and repeat_guard.refusal(found) is None


@pytest.mark.asyncio
async def test_another_currency_is_alike_not_identical(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    row = _credit(test_user, test_workspace, acc)
    session.add(row)
    await session.commit()
    found = await _find(session, test_workspace, acc, currency="USD")
    assert found.exact == [] and [r.id for r in found.similar] == [row.id]
