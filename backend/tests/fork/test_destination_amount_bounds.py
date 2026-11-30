"""#43: a recurring transfer's destination amount takes upstream's bounds on ``amount`` (#1873): greater than
zero, at most 9999999999999.99, rounded to cents (a value that rounds to zero is refused). REST answers 422 with
``bounded_money``'s messages, MCP returns them as its error, and nothing is written. Synthetic data."""

import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._lifecycle_data import month_day
from tests.fork._transfer_data import account, next_month_day, transfer_schedule

BAD = [
    pytest.param("0", "destination_amount must be greater than zero", id="zero"),
    pytest.param("-5", "destination_amount must be greater than zero", id="negative"),
    pytest.param("10000000000000.00", "destination_amount must be at most 9999999999999.99", id="too-large"),
    pytest.param("0.001", "destination_amount must be at least 0.01", id="too-many-decimals"),
]


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def _accounts(session, user, ws):
    checking = await account(session, user, ws, "Checking")
    broker = await account(session, user, ws, "Broker", type_="investment", currency="USD", opening="0")
    await session.commit()
    return checking, broker


def _body(source, destination, received):
    return {
        "description": "Broker plan", "amount": "200.00", "currency": source.currency, "type": "debit",
        "frequency": "monthly", "day_of_month": 10, "start_date": next_month_day(10).isoformat(),
        "account_id": str(source.id), "destination_account_id": str(destination.id),
        "destination_amount": received,
    }


async def _counts(session) -> tuple[int, int]:
    session.expire_all()
    return (
        await session.scalar(select(func.count()).select_from(RecurringTransaction)),
        await session.scalar(select(func.count()).select_from(Transaction)),
    )


def _messages(response) -> str:
    return " ".join(str(error.get("msg")) for error in response.json()["detail"])


# --- REST ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "message"), BAD)
async def test_rest_create_refuses(client, auth_headers, session, test_user, test_workspace, value, message):
    checking, broker = await _accounts(session, test_user, test_workspace)
    body = _body(checking, broker, value)
    before = await _counts(session)
    response = await client.post("/api/recurring-transactions", json=body, headers=auth_headers)
    assert response.status_code == 422, response.text
    assert message in _messages(response)
    assert await _counts(session) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "message"), BAD)
async def test_rest_update_refuses(client, auth_headers, session, test_user, test_workspace, value, message):
    checking, broker = await _accounts(session, test_user, test_workspace)
    rec = await transfer_schedule(session, test_user, test_workspace, checking, broker, destination_amount="40.00")
    rec_id = rec.id
    await session.commit()
    response = await client.patch(
        f"/api/recurring-transactions/{rec_id}", json={"destination_amount": value}, headers=auth_headers
    )
    assert response.status_code == 422, response.text
    assert message in _messages(response)
    session.expire_all()
    assert (await session.get(RecurringTransaction, rec_id)).destination_amount == Decimal("40.00")


@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "message"), BAD)
async def test_rest_record_occurrence_refuses(client, auth_headers, session, test_user, test_workspace, value, message):
    checking, broker = await _accounts(session, test_user, test_workspace)
    rec = await transfer_schedule(
        session, test_user, test_workspace, checking, broker, start=month_day(1, 10), destination_amount="40.00"
    )
    rec_id = rec.id
    await session.commit()
    before = await _counts(session)
    response = await client.post(
        f"/api/recurring-transactions/{rec_id}/occurrences/{month_day(1, 10).isoformat()}/record",
        json={"amount": "250.00", "destination_amount": value}, headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    assert message in _messages(response)
    assert await _counts(session) == before


@pytest.mark.asyncio
async def test_rest_keeps_cents_like_amount_and_null_stays_allowed(client, auth_headers, session, test_user, test_workspace):
    checking, broker = await _accounts(session, test_user, test_workspace)
    created = await client.post(
        "/api/recurring-transactions", json=_body(checking, broker, "36.005"), headers=auth_headers
    )
    assert created.status_code == 201, created.text
    assert created.json()["destination_amount"] == "36.01"
    largest = await client.patch(
        f"/api/recurring-transactions/{created.json()['id']}",
        json={"destination_amount": "9999999999999.99"}, headers=auth_headers,
    )
    assert largest.status_code == 200, largest.text
    savings = await account(session, test_user, test_workspace, "Savings", type_="savings")
    await session.commit()
    same_currency = await client.post(
        "/api/recurring-transactions", json={**_body(checking, savings, None), "description": "Savings plan"},
        headers=auth_headers,
    )
    assert same_currency.status_code == 201, same_currency.text
    assert same_currency.json()["destination_amount"] is None


# --- MCP ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "message"), BAD)
async def test_mcp_refuses_everywhere(session, ext_ctx, test_user, test_workspace, value, message):
    checking, broker = await _accounts(session, test_user, test_workspace)
    rec = await transfer_schedule(
        session, test_user, test_workspace, checking, broker, start=month_day(1, 10), destination_amount="40.00"
    )
    rec_id = str(rec.id)
    await session.commit()
    received = float(value)
    calls = {
        "propose_create_recurring_transfer": dict(
            description="Broker plan", amount=200, from_account_id=str(checking.id), to_account_id=str(broker.id),
            frequency="monthly", day_of_month=12, start_date=next_month_day(12).isoformat(),
            destination_amount=received,
        ),
        "propose_update_recurring_transfer": dict(recurring_id=rec_id, destination_amount=received),
        "propose_record_occurrence": dict(
            recurring_id=rec_id, nominal_date=month_day(1, 10).isoformat(), amount=250, destination_amount=received,
        ),
        "propose_change_recurring_from": dict(
            recurring_id=rec_id, from_date=month_day(2, 10).isoformat(), changes={"destination_amount": value},
        ),
    }
    for name, args in calls.items():
        before = await _counts(session)
        result = await REGISTRY[name].handler(session=session, ctx=ext_ctx, apply=True, **args)
        assert message in result.get("error", ""), (name, result)
        assert "applied" not in result, name
        assert await _counts(session) == before, name
    session.expire_all()
    assert (await session.get(RecurringTransaction, uuid.UUID(rec_id))).destination_amount == Decimal("40.00")


# --- the service itself (MCP reaches it without the route schema) ------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("amount", "received", "message"),
    [
        pytest.param(None, "0.001", "destination_amount must be at least 0.01", id="received-rounds-to-zero"),
        pytest.param(None, "10000000000000", "destination_amount must be at most 9999999999999.99", id="received-too-large"),
        pytest.param("0.001", "40.00", "amount must be at least 0.01", id="amount-rounds-to-zero"),
        pytest.param("10000000000000", "40.00", "amount must be at most 9999999999999.99", id="amount-too-large"),
    ],
)
async def test_record_bounds_its_values(session, test_user, test_workspace, amount, received, message):
    from app.fork import recurring_lifecycle as lifecycle

    checking, broker = await _accounts(session, test_user, test_workspace)
    rec = await transfer_schedule(
        session, test_user, test_workspace, checking, broker, start=month_day(1, 10), destination_amount="40.00"
    )
    rec_id, ws_id = rec.id, test_workspace.id
    await session.commit()
    before = await _counts(session)
    with pytest.raises(ValueError, match=message):
        await lifecycle.record(
            session, ws_id, rec_id, month_day(1, 10),
            amount=Decimal(amount) if amount else None, received=Decimal(received),
        )
    await session.rollback()
    assert await _counts(session) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param(0.001, "amount must be at least 0.01", id="rounds-to-zero"),
        pytest.param(1e13, "amount must be at most 9999999999999.99", id="too-large"),
    ],
)
async def test_mcp_record_bounds_the_amount(session, ext_ctx, test_user, test_workspace, value, message):
    checking, broker = await _accounts(session, test_user, test_workspace)
    rec = await transfer_schedule(
        session, test_user, test_workspace, checking, broker, start=month_day(1, 10), destination_amount="40.00"
    )
    rec_id = str(rec.id)
    await session.commit()
    before = await _counts(session)
    result = await REGISTRY["propose_record_occurrence"].handler(
        session=session, ctx=ext_ctx, recurring_id=rec_id, nominal_date=month_day(1, 10).isoformat(),
        amount=value, destination_amount=45, apply=True,
    )
    assert message in result.get("error", ""), result
    assert await _counts(session) == before
