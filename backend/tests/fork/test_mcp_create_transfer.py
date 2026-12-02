"""#87 (review H): a one-off transfer over MCP, the same service as REST `POST /api/transactions/transfer`. Synthetic."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._lifecycle_data import other_workspace
from tests.fork._transfer_data import account

TRANSFER = REGISTRY["propose_create_transfer"].handler


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


@pytest_asyncio.fixture
async def accounts(session, test_user, test_workspace):
    checking = await account(session, test_user, test_workspace, "Synthetic Checking", opening="1000.00")
    reserve = await account(session, test_user, test_workspace, "Synthetic Reserve", type_="savings",
                            opening="0", include=False)
    await session.commit()
    return checking, reserve


async def _available(client, headers) -> Decimal:
    got = await client.get("/api/accounts/available-balance", headers=headers)
    assert got.status_code == 200, got.text
    return Decimal(str(got.json()["total_primary"]))


async def _rows(session, ws) -> list[Transaction]:
    found = await session.execute(
        select(Transaction).where(Transaction.workspace_id == ws.id, Transaction.source == "transfer")
        .order_by(Transaction.type)
    )
    return list(found.scalars().all())


def _args(source, destination, **extra):
    return {"description": "Synthetic reserve top-up", "amount": 200.0, "from_account_id": str(source.id),
            "to_account_id": str(destination.id), **extra}


@pytest.mark.asyncio
async def test_preview_shows_both_legs_and_available_effect_then_apply_matches_rest(
    client, auth_headers, session, test_user, test_workspace, ext, accounts,
):
    checking, reserve = accounts
    preview = await TRANSFER(session=session, ctx=ext, **_args(checking, reserve))
    assert "applied" not in preview and "error" not in preview, preview
    assert preview["proposed"]["debit"] == {
        "account_id": str(checking.id), "account_name": "Synthetic Checking", "amount": 200.0, "currency": "BRL",
    }
    assert preview["proposed"]["credit"]["amount"] == 200.0 and preview["proposed"]["status"] == "posted"
    assert preview["available_balance"] == {
        "currency": "BRL", "as_of": app_today().isoformat(), "before": 1000.0, "after": 800.0, "change": -200.0,
        "counts_today": True, "changes_when_bank_reports": [], "unconverted_currencies": [],
    }
    assert await _rows(session, test_workspace) == []  # a preview writes nothing

    applied = await TRANSFER(session=session, ctx=ext, apply=True, **_args(checking, reserve))
    assert applied["applied"] is True, applied
    credit, debit = await _rows(session, test_workspace)
    assert (debit.account_id, debit.amount, debit.status) == (checking.id, Decimal("200.00"), "posted")
    assert (credit.account_id, credit.amount, credit.status) == (reserve.id, Decimal("200.00"), "posted")
    assert debit.transfer_pair_id == credit.transfer_pair_id == uuid.UUID(applied["transfer_pair_id"])
    assert await _available(client, auth_headers) == Decimal("800.00")
    worth = await client.get("/api/accounts", headers=auth_headers)
    assert sum(Decimal(str(a["current_balance"])) for a in worth.json()) == Decimal("1000.00")

    # REST parity: the route makes the same two legs.
    rest = await client.post("/api/transactions/transfer", headers=auth_headers, json={
        "from_account_id": str(checking.id), "to_account_id": str(reserve.id), "amount": "200.00",
        "date": app_today().isoformat(), "description": "Synthetic reserve top-up REST",
    })
    assert rest.status_code == 201, rest.text
    body = rest.json()
    assert (Decimal(body["debit"]["amount"]), body["debit"]["status"]) == (debit.amount, debit.status)
    assert (Decimal(body["credit"]["amount"]), body["credit"]["status"]) == (credit.amount, credit.status)


@pytest.mark.asyncio
async def test_repeat_is_refused_until_acknowledged_and_a_stale_acknowledgement_is_refused(
    session, test_workspace, ext, accounts,
):
    checking, reserve = accounts
    first = await TRANSFER(session=session, ctx=ext, apply=True, **_args(checking, reserve))
    assert first["applied"] is True

    preview = await TRANSFER(session=session, ctx=ext, **_args(checking, reserve))
    assert [row["id"] for row in preview["already_recorded"]] == [first["debit_id"]]
    refused = await TRANSFER(session=session, ctx=ext, apply=True, **_args(checking, reserve))
    assert "Already recorded" in refused["error"] and "acknowledged" in refused["error"]
    assert len(await _rows(session, test_workspace)) == 2

    seen = [first["debit_id"]]
    second = await TRANSFER(session=session, ctx=ext, apply=True, acknowledged=seen, **_args(checking, reserve))
    assert second["applied"] is True
    # The same confirmation sent again (a retry) meets the copy it made, which the user never saw.
    retry = await TRANSFER(session=session, ctx=ext, apply=True, acknowledged=seen, **_args(checking, reserve))
    assert "Already recorded" in retry["error"]
    assert len(await _rows(session, test_workspace)) == 4


@pytest.mark.asyncio
async def test_future_transfer_changes_nothing_today(client, auth_headers, session, test_workspace, ext, accounts):
    checking, reserve = accounts
    when = (app_today() + timedelta(days=10)).isoformat()
    preview = await TRANSFER(session=session, ctx=ext, date=when, **_args(checking, reserve))
    assert preview["available_balance"]["counts_today"] is False
    assert preview["available_balance"]["change"] == 0.0
    assert (await TRANSFER(session=session, ctx=ext, apply=True, date=when, **_args(checking, reserve)))["applied"]
    assert await _available(client, auth_headers) == Decimal("1000.00")


@pytest.mark.asyncio
async def test_currencies_and_refusals(session, test_user, test_workspace, ext, accounts):
    checking, reserve = accounts
    broker = await account(session, test_user, test_workspace, "Synthetic Broker", currency="USD", opening="0")
    stranger_ws = await other_workspace(session, test_user)
    stranger = await account(session, test_user, stranger_ws, "Synthetic Elsewhere", opening="0")
    await session.commit()

    cross = await TRANSFER(session=session, ctx=ext, apply=True, destination_amount=37.5, **_args(checking, broker))
    assert cross["applied"] is True and cross["proposed"]["credit"]["currency"] == "USD"
    assert cross["credit_amount"] == 37.5 and cross["proposed"]["credit"]["amount_from_market_rate"] is False

    refusals = [
        (_args(checking, checking), "same account"),
        (_args(checking, reserve, destination_amount=10.0), "same-currency"),
        (_args(checking, stranger), "destination account not found"),
        (_args(stranger, checking), "source account not found"),
        (_args(checking, reserve, amount=0), "greater than 0"),
        (_args(checking, reserve, description="  "), "description"),
    ]
    for args, expected in refusals:
        assert expected in (await TRANSFER(session=session, ctx=ext, apply=True, **args))["error"]

    before = len(await _rows(session, test_workspace))
    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    viewer = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True, role="viewer")
    for ctx in (internal, viewer):
        assert "applied" not in await TRANSFER(session=session, ctx=ctx, apply=True, **_args(checking, reserve))
    assert len(await _rows(session, test_workspace)) == before
    assert await session.scalar(select(func.count()).select_from(Transaction).where(
        Transaction.workspace_id == stranger_ws.id, Transaction.source == "transfer")) == 0


@pytest.mark.asyncio
async def test_bank_connected_source_moves_when_the_bank_reports_it(
    client, auth_headers, session, test_user, test_workspace, ext, accounts,
):
    """The bank's balance is shown for a connected account; a manual row does not move it (review finding 1)."""
    from datetime import datetime, timezone

    from app.models.bank_connection import BankConnection
    from app.models.account import Account

    _, reserve = accounts
    connection = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, provider="pluggy",
        external_id="synthetic-item", institution_name="Synthetic Bank", credentials={}, status="active",
        settings={}, created_at=datetime.now(timezone.utc),
    )
    session.add(connection)
    await session.flush()
    bank = Account(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, connection_id=connection.id,
                   external_id="synthetic-acc", name="Synthetic Bank Checking", type="checking",
                   balance=Decimal("500.00"), currency="BRL")
    session.add(bank)
    await session.commit()
    before = await _available(client, auth_headers)
    preview = await TRANSFER(session=session, ctx=ext, **_args(bank, reserve))
    assert preview["available_balance"]["change"] == 0.0
    assert preview["available_balance"]["changes_when_bank_reports"] == [str(bank.id)]
    assert (await TRANSFER(session=session, ctx=ext, apply=True, **_args(bank, reserve)))["applied"] is True
    assert await _available(client, auth_headers) == before


@pytest.mark.asyncio
async def test_cross_currency_without_a_rate_is_refused_and_the_preview_writes_no_rate(
    session, test_user, test_workspace, ext, accounts, monkeypatch,
):
    """Upstream converts at 1:1 when no rate exists; this tool refuses instead (review finding 2). The preview uses
    stored rates only, so it fetches and stores none (finding 3)."""
    from app.models.fx_rate import FxRate
    from app.services import fx_rate_service

    async def no_provider(*args, **kwargs):
        return None

    monkeypatch.setattr(fx_rate_service, "_resolve_rate", no_provider)
    checking, _ = accounts
    broker = await account(session, test_user, test_workspace, "Synthetic Broker", currency="USD", opening="0")
    await session.commit()
    rates_before = await session.scalar(select(func.count()).select_from(FxRate))
    preview = await TRANSFER(session=session, ctx=ext, **_args(checking, broker))
    assert preview["proposed"]["credit"]["amount"] is None
    assert preview["proposed"]["credit"]["amount_from_market_rate"] is True
    refused = await TRANSFER(session=session, ctx=ext, apply=True, **_args(checking, broker))
    assert "pass destination_amount" in refused["error"]
    assert await _rows(session, test_workspace) == []
    assert await session.scalar(select(func.count()).select_from(FxRate)) == rates_before
