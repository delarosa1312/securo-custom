"""#37: applying a transfer conversion with an unknown or other-workspace series id answers 404 and writes
nothing; a series that changed since its preview still answers 409. REST and MCP. Synthetic data."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

import mcp_server.tools  # noqa: F401
from app.fork import transfer_conversion
from app.fork.models import RecurringOccurrence
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._transfer_data import account, next_month_day

PREVIEW = "/api/recurring-transactions/transfer-conversions"


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _url(series_id) -> str:
    return f"{PREVIEW}/{series_id}/apply"


def _monthly(day: int, count: int):
    dates = [next_month_day(day)]
    for _ in range(count - 1):
        dates.append((dates[-1].replace(day=1) + timedelta(days=32)).replace(day=day))
    return dates


async def _series(session, user, ws, *, description="Rent reserve", count=3):
    """Checking -> Savings, one future transfer pair a month: the accounts and the dates."""
    checking = await account(session, user, ws, f"Checking {uuid.uuid4().hex[:6]}")
    savings = await account(session, user, ws, f"Savings {uuid.uuid4().hex[:6]}", type_="savings")
    dates = _monthly(5, count)
    for day in dates:
        pair = uuid.uuid4()
        for acc, tx_type in ((checking, "debit"), (savings, "credit")):
            session.add(Transaction(
                id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id,
                description=description, amount=Decimal("300"), currency="BRL", date=day, effective_date=day,
                type=tx_type, source="transfer", status="posted", transfer_pair_id=pair,
            ))
    await session.commit()
    return checking, savings, dates


async def _written(session) -> tuple[int, int, int]:
    session.expire_all()
    return (
        await session.scalar(select(func.count()).select_from(RecurringTransaction)),
        await session.scalar(select(func.count()).select_from(RecurringOccurrence)),
        await session.scalar(
            select(func.count()).select_from(Transaction).where(Transaction.recurring_transaction_id.is_not(None))
        ),
    )


async def _other_workspace_series_id(session, test_user):
    other = Workspace(id=uuid.uuid4(), name="Other synthetic", created_by_user_id=test_user.id)
    session.add(other)
    await session.flush()
    await _series(session, test_user, other, description="Other reserve")
    [series] = (await transfer_conversion.preview(session, other.id)).series
    return series.series_id


@pytest.mark.asyncio
async def test_series_ids_are_stable_uuids(session, test_user, test_workspace):
    await _series(session, test_user, test_workspace)
    first = (await transfer_conversion.preview(session, test_workspace.id)).series[0].series_id
    again = (await transfer_conversion.preview(session, test_workspace.id)).series[0].series_id
    assert first == again and first.version == 8
    assert uuid.UUID(str(first)) == first


@pytest.mark.asyncio
async def test_rest_unknown_series_is_404(client, auth_headers, session, test_user, test_workspace):
    await _series(session, test_user, test_workspace)
    before = await _written(session)
    response = await client.post(_url(uuid.uuid4()), headers=auth_headers)
    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Transfer series not found"
    assert await _written(session) == before


@pytest.mark.asyncio
async def test_rest_other_workspace_series_is_404(client, auth_headers, session, test_user, test_workspace):
    await _series(session, test_user, test_workspace)
    foreign = await _other_workspace_series_id(session, test_user)
    before = await _written(session)
    response = await client.post(_url(foreign), headers=auth_headers)
    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Transfer series not found"
    assert await _written(session) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["amount", "deleted-first", "linked-elsewhere", "closed-account", "renamed", "applied"])
async def test_rest_changed_series_is_409(client, auth_headers, session, test_user, test_workspace, change):
    checking, _, dates = await _series(session, test_user, test_workspace)
    [series] = (await client.get(PREVIEW, headers=auth_headers)).json()["series"]
    url = _url(series["series_id"])

    rows = (await session.execute(select(Transaction).where(Transaction.description == "Rent reserve"))).scalars()
    by_date = {}
    for row in rows:
        by_date.setdefault(row.date, []).append(row)
    if change == "amount":
        for row in by_date[dates[1]]:
            row.amount = Decimal("310")
    elif change == "deleted-first":
        await session.execute(delete(Transaction).where(Transaction.id.in_([r.id for r in by_date[dates[0]]])))
    elif change == "linked-elsewhere":
        other = RecurringTransaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
            description="Elsewhere", amount=Decimal("1"), currency="BRL", type="debit", frequency="monthly",
            day_of_month=5, start_date=dates[0], next_occurrence=dates[0],
        )
        session.add(other)
        await session.flush()
        by_date[dates[2]][0].recurring_transaction_id = other.id
    elif change == "closed-account":
        checking.is_closed = True
    elif change == "renamed":
        for day_rows in by_date.values():
            for row in day_rows:
                row.description = "Renamed reserve"
    else:
        assert (await client.post(url, headers=auth_headers)).status_code == 201
    await session.commit()
    before = await _written(session)

    response = await client.post(url, headers=auth_headers)
    assert response.status_code == 409, response.text
    assert "preview again" in response.json()["detail"]
    assert await _written(session) == before


@pytest.mark.asyncio
async def test_mcp_unknown_other_workspace_and_stale(session, ext_ctx, test_user, test_workspace):
    _, _, dates = await _series(session, test_user, test_workspace)
    [series] = (await transfer_conversion.preview(session, test_workspace.id)).series
    stale_id = str(series.series_id)
    foreign = await _other_workspace_series_id(session, test_user)
    convert = REGISTRY["propose_convert_transfer_series"].handler

    for series_id in (str(uuid.uuid4()), str(foreign), "not-a-uuid"):
        before = await _written(session)
        result = await convert(session=session, ctx=ext_ctx, series_id=series_id, apply=True)
        assert result == {"error": "Transfer series not found"}
        assert await _written(session) == before

    last = (await session.execute(
        select(Transaction).where(Transaction.description == "Rent reserve", Transaction.date == dates[-1])
    )).scalars().all()
    for row in last:
        row.amount = Decimal("310")
    await session.commit()
    before = await _written(session)
    result = await convert(session=session, ctx=ext_ctx, series_id=stale_id, apply=True)
    assert result == {"error": transfer_conversion.STALE_SERIES}
    assert await _written(session) == before


@pytest.mark.asyncio
async def test_a_change_between_the_read_and_the_lock_is_409(monkeypatch, session, test_user, test_workspace):
    """Another request edits a transfer after apply read the series but before it locked the rows."""
    from sqlalchemy import update

    _, _, dates = await _series(session, test_user, test_workspace)
    [series] = (await transfer_conversion.preview(session, test_workspace.id)).series
    real_locate = transfer_conversion.locate

    async def locate_then_edit(*args, **kwargs):
        found = await real_locate(*args, **kwargs)
        await session.execute(
            update(Transaction).where(Transaction.date == dates[1]).values(amount=Decimal("310"))
            .execution_options(synchronize_session=False)
        )
        return found

    monkeypatch.setattr(transfer_conversion, "locate", locate_then_edit)
    with pytest.raises(transfer_conversion.ConversionConflict, match="preview again"):
        await transfer_conversion.apply(session, test_workspace.id, test_user.id, series.series_id)
