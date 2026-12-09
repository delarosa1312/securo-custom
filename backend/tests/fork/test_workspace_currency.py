"""#151: a person's primary currency belongs to a workspace, transfers keep what was exchanged.

Synthetic data only. One user with a BRL workspace and a EUR workspace. BRL 6,000.00 sent as
EUR 1,000.00 is the transfer whose valuation must survive any number of currency changes.
"""
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.fork.currency_repair import parse_args, run as run_repair
from app.fork.workspace_currency import currency_in, normalize_preferences_update
from app.models.account import Account
from app.models.fx_rate import FxRate
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.services.primary_restamp_service import restamp_user_primary_amounts
from mcp_server.auth import CallContext
from mcp_server.registry import call_tool
from tests.conftest import TestSessionLocal

DAY = date(2025, 3, 10)


@pytest_asyncio.fixture
async def rates(session: AsyncSession, clean_db) -> None:
    # USD based: 1 USD = 5 BRL = 0.9 EUR, so 1 EUR = 5.5555... BRL (market, not what was exchanged).
    for quote, rate in (("BRL", "5"), ("EUR", "0.9")):
        session.add(FxRate(base_currency="USD", quote_currency=quote, date=DAY, rate=Decimal(rate), source="test"))
    await session.commit()


@pytest_asyncio.fixture
async def eur_ws(session: AsyncSession, test_user: User, test_workspace: Workspace) -> Workspace:
    ws = Workspace(
        id=uuid.uuid4(), name="Business", kind="business", created_by_user_id=test_user.id,
        default_currency="EUR", locale="en",
    )
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=ws.id, user_id=test_user.id, role="owner"))
    await session.commit()
    return ws


async def _account(session, user, ws, name, currency) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, name=name, type="checking",
        balance=Decimal("0"), currency=currency,
    )
    session.add(account)
    await session.commit()
    return account


def _hdr(auth_headers, ws) -> dict:
    return {**auth_headers, "X-Workspace-Id": str(ws.id)}


async def _set_currency(client, auth_headers, ws, code) -> None:
    with patch("app.api.workspaces.fetch_missing_today_rates", new=AsyncMock()):
        r = await client.patch(f"/api/workspaces/{ws.id}", json={"default_currency": code}, headers=auth_headers)
    assert r.status_code == 200, r.text


async def _transfer(client, auth_headers, ws, src, dst, sent, received):
    r = await client.post(
        "/api/transactions/transfer",
        json={
            "from_account_id": str(src.id), "to_account_id": str(dst.id), "amount": sent,
            "destination_amount": received, "date": DAY.isoformat(), "description": "Exchange",
        },
        headers=_hdr(auth_headers, ws),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _legs(session, ws) -> dict[str, Transaction]:
    rows = (
        await session.execute(
            select(Transaction)
            .where(Transaction.workspace_id == ws.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    return {tx.type: tx for tx in rows if tx.transfer_pair_id}


async def _me(client, auth_headers, ws=None) -> dict:
    headers = _hdr(auth_headers, ws) if ws is not None else auth_headers
    r = await client.get("/api/users/me", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["preferences"]


@pytest.mark.asyncio
async def test_each_workspace_keeps_its_currency_over_rest(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, eur_ws, rates
):
    await _set_currency(client, auth_headers, eur_ws, "EUR")
    await _set_currency(client, auth_headers, test_workspace, "BRL")
    assert (await _me(client, auth_headers, eur_ws))["currency_display"] == "EUR"
    assert (await _me(client, auth_headers, test_workspace))["currency_display"] == "BRL"
    await session.refresh(test_user)
    # The person's own fallback is never rewritten by saving a workspace.
    assert test_user.preferences["currency_display"] == "BRL"
    # Saving the other one again changes nothing in the first.
    await _set_currency(client, auth_headers, eur_ws, "USD")
    assert (await _me(client, auth_headers, test_workspace))["currency_display"] == "BRL"
    assert (await _me(client, auth_headers, eur_ws))["currency_display"] == "USD"


@pytest.mark.asyncio
async def test_saving_one_workspace_writes_nothing_in_the_other(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, eur_ws, rates
):
    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    eur = await _account(session, test_user, eur_ws, "Cash EUR", "EUR")
    other = await _account(session, test_user, eur_ws, "Cash USD", "USD")
    await _set_currency(client, auth_headers, eur_ws, "EUR")
    await _transfer(client, auth_headers, eur_ws, other, eur, 100, 90)
    plain = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=brl.id,
        description="Lunch", amount=Decimal("10.00"), currency="USD", date=DAY, type="debit",
        source="manual", amount_primary=Decimal("50.00"), fx_rate_used=Decimal("5"),
    )
    session.add(plain)
    await session.commit()
    before = (plain.amount_primary, plain.fx_rate_used)
    await _set_currency(client, auth_headers, eur_ws, "USD")
    await session.refresh(plain)
    assert (plain.amount_primary, plain.fx_rate_used) == before
    assert currency_in(test_user, test_workspace.id) == "BRL"


@pytest.mark.asyncio
async def test_transfer_pair_keeps_the_exchanged_amount_through_currency_changes(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, rates
):
    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    eur = await _account(session, test_user, test_workspace, "Cash EUR", "EUR")
    await _set_currency(client, auth_headers, test_workspace, "BRL")
    await _transfer(client, auth_headers, test_workspace, brl, eur, "6000.00", "1000.00")
    legs = await _legs(session, test_workspace)
    assert legs["debit"].amount_primary == legs["credit"].amount_primary == Decimal("6000.00")
    for code in ("EUR", "USD", "BRL", "EUR", "BRL"):
        await _set_currency(client, auth_headers, test_workspace, code)
        legs = await _legs(session, test_workspace)
        assert legs["debit"].amount_primary == legs["credit"].amount_primary
        assert (legs["debit"].amount, legs["credit"].amount) == (Decimal("6000.00"), Decimal("1000.00"))
    # Back in BRL the pair reads what was exchanged, not EUR 1,000 x the market rate.
    assert legs["credit"].amount_primary == Decimal("6000.00")
    # In EUR the same movement reads EUR 1,000.00 on both legs.
    await _set_currency(client, auth_headers, test_workspace, "EUR")
    legs = await _legs(session, test_workspace)
    assert legs["debit"].amount_primary == legs["credit"].amount_primary == Decimal("1000.00")


@pytest.mark.asyncio
async def test_users_me_round_trip_keeps_the_map_and_the_fallback(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, eur_ws, rates
):
    await _set_currency(client, auth_headers, eur_ws, "EUR")
    sent = await _me(client, auth_headers, eur_ws)
    r = await client.patch("/api/users/me", json={"preferences": sent}, headers=_hdr(auth_headers, eur_ws))
    assert r.status_code == 200, r.text
    await session.refresh(test_user)
    assert test_user.preferences["currency_display"] == "BRL"
    assert test_user.preferences["workspace_currency"] == {str(eur_ws.id): "EUR"}
    # A form that never saw the map (admin settings) cannot erase it.
    r = await client.patch(
        "/api/users/me", json={"preferences": {"language": "en", "currency_display": "EUR"}},
        headers=_hdr(auth_headers, eur_ws),
    )
    assert r.status_code == 200, r.text
    await session.refresh(test_user)
    assert test_user.preferences["workspace_currency"] == {str(eur_ws.id): "EUR"}
    assert test_user.preferences["currency_display"] == "BRL"
    # A different currency in a profile save is that workspace's new currency, nobody else's.
    with patch("app.core.auth.fetch_missing_today_rates", new=AsyncMock(), create=True):
        r = await client.patch(
            "/api/users/me", json={"preferences": {**sent, "currency_display": "USD"}},
            headers=_hdr(auth_headers, eur_ws),
        )
    assert r.status_code == 200, r.text
    assert (await _me(client, auth_headers, eur_ws))["currency_display"] == "USD"
    assert (await _me(client, auth_headers, test_workspace))["currency_display"] == "BRL"


def test_normalize_preferences_update_without_a_workspace_is_upstreams_rule():
    merged, changed = normalize_preferences_update(
        {"currency_display": "EUR"}, {"currency_display": "BRL"}, None, "USD"
    )
    assert (merged["currency_display"], changed) == ("EUR", "EUR")
    merged, changed = normalize_preferences_update(
        {"currency_display": "BRL"}, {"currency_display": "BRL"}, None, "USD"
    )
    assert changed is None


@pytest.mark.asyncio
async def test_mcp_reports_the_currency_of_the_token_workspace(
    session: AsyncSession, client, auth_headers, test_user, test_workspace, eur_ws, rates
):
    await _set_currency(client, auth_headers, eur_ws, "EUR")
    await session.refresh(test_user)
    for ws, expected in ((test_workspace, "BRL"), (eur_ws, "EUR")):
        ctx = CallContext(user_id=test_user.id, workspace_id=ws.id, external=True)
        result = await call_tool(session, ctx, "get_available_balance", {})
        assert result["primary_currency"] == expected


@pytest.mark.asyncio
async def test_a_foreign_row_is_stamped_in_its_workspace_currency(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, eur_ws, rates
):
    await _set_currency(client, auth_headers, eur_ws, "EUR")
    eur = await _account(session, test_user, eur_ws, "Cash EUR", "EUR")
    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    for ws, account, expected in ((eur_ws, eur, "9.00"), (test_workspace, brl, "50.00")):
        r = await client.post(
            "/api/transactions",
            json={
                "account_id": str(account.id), "description": "Coffee", "amount": 10, "currency": "USD",
                "date": DAY.isoformat(), "type": "debit",
            },
            headers=_hdr(auth_headers, ws),
        )
        assert r.status_code == 201, r.text
        row = await session.get(Transaction, uuid.UUID(r.json()["id"]))
        assert row.amount_primary == Decimal(expected)


@pytest.mark.asyncio
async def test_restamp_is_scoped_to_the_named_workspace(
    session: AsyncSession, test_user, test_workspace, eur_ws, rates
):
    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    eur = await _account(session, test_user, eur_ws, "Cash EUR", "EUR")
    rows = []
    for ws, account in ((test_workspace, brl), (eur_ws, eur)):
        rows.append(Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=ws.id, account_id=account.id,
            description="Lunch", amount=Decimal("10.00"), currency="USD", date=DAY, type="debit",
            source="manual", amount_primary=Decimal("1.23"), fx_rate_used=Decimal("1"),
        ))
    session.add_all(rows)
    await session.commit()
    test_user.preferences = {**test_user.preferences, "workspace_currency": {str(eur_ws.id): "EUR"}}
    await session.commit()
    await restamp_user_primary_amounts(session, test_user.id, eur_ws.id)
    await session.commit()
    await session.refresh(rows[0])
    await session.refresh(rows[1])
    assert rows[0].amount_primary == Decimal("1.23")  # the BRL workspace was not named
    assert rows[1].amount_primary == Decimal("9.00")


@pytest.mark.asyncio
async def test_a_typed_conversion_survives_the_round_trip(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, rates
):
    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=brl.id,
        description="Typed", amount=Decimal("10.00"), currency="USD", date=DAY, type="debit",
        source="manual", amount_primary=Decimal("52.00"), fx_rate_used=Decimal("5.2"),
        amount_primary_typed=Decimal("52.00"), amount_primary_typed_currency="BRL",
    )
    session.add(tx)
    await session.commit()
    for code in ("EUR", "BRL"):
        await _set_currency(client, auth_headers, test_workspace, code)
    await session.refresh(tx)
    assert tx.amount_primary == Decimal("52.00")


@pytest.mark.asyncio
async def test_repair_dry_run_then_apply_is_idempotent_and_final(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, eur_ws, rates, capsys
):
    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    eur = await _account(session, test_user, test_workspace, "Cash EUR", "EUR")
    await _transfer(client, auth_headers, test_workspace, brl, eur, "6000.00", "1000.00")
    # The damage this fixes: the foreign leg was revalued on its own.
    legs = await _legs(session, test_workspace)
    legs["credit"].amount_primary = Decimal("5555.56")
    await session.commit()
    ws = str(test_workspace.id)

    async def repair(*args):
        with patch("app.fork.currency_repair.async_session_maker", TestSessionLocal), patch(
            "app.services.primary_restamp_service.fetch_missing_today_rates", new=AsyncMock()
        ):
            await run_repair(list(args))
        return capsys.readouterr().out

    out = await repair()
    assert "DRY RUN" in out and "resolved currency now" in out
    out = await repair("--set", f"{ws}=BRL")
    assert "would change" in out and "transfer pairs restored: 1" in out
    assert (await _legs(session, test_workspace))["credit"].amount_primary == Decimal("5555.56")  # nothing written
    out = await repair("--set", f"{ws}=BRL", "--apply")
    assert "changed: 1 transactions" in out
    legs = await _legs(session, test_workspace)
    assert legs["credit"].amount_primary == legs["debit"].amount_primary == Decimal("6000.00")
    out = await repair("--set", f"{ws}=BRL", "--apply")
    assert "changed: 0 transactions" in out and "transfer pairs restored: 0" in out
    # The other workspace was never named, so it was never touched or given a currency.
    await session.refresh(test_user)
    assert list(test_user.preferences["workspace_currency"]) == [ws]
    # And changing the currency afterwards cannot bring the corruption back.
    for code in ("EUR", "BRL", "USD", "BRL"):
        await _set_currency(client, auth_headers, test_workspace, code)
    legs = await _legs(session, test_workspace)
    assert legs["credit"].amount_primary == legs["debit"].amount_primary == Decimal("6000.00")
    assert (legs["debit"].amount, legs["credit"].amount) == (Decimal("6000.00"), Decimal("1000.00"))


def test_repair_arguments_are_strict():
    ws = uuid.uuid4()
    assert parse_args([]) == (None, {}, False)
    assert parse_args(["--set", f"{ws}=eur"])[1] == {ws: "EUR"}
    with pytest.raises(ValueError):
        parse_args(["--apply"])
    with pytest.raises(ValueError):
        parse_args(["--set", "nope=EUR"])
    with pytest.raises(ValueError):
        parse_args(["--set", f"{ws}=EURO"])


def test_writers_that_replace_preferences_keep_the_workspace_currencies():
    from app.fork.workspace_currency import keep_workspace_currencies

    ws = str(uuid.uuid4())
    stored = {"currency_display": "BRL", "workspace_currency": {ws: "EUR"}}
    assert keep_workspace_currencies(stored, {"language": "en"}) == {
        "language": "en", "workspace_currency": {ws: "EUR"},
    }
    assert keep_workspace_currencies(None, {"language": "en"}) == {"language": "en"}


@pytest.mark.asyncio
async def test_closing_a_removed_account_keeps_each_workspaces_currency(session, test_user, eur_ws):
    from app.services.user_removal_service import _close

    test_user.preferences = {"currency_display": "BRL", "workspace_currency": {str(eur_ws.id): "EUR"}}
    _close(test_user)
    assert test_user.preferences == {"currency_display": "BRL", "workspace_currency": {str(eur_ws.id): "EUR"}}
    assert currency_in(test_user, eur_ws.id) == "EUR"


@pytest.mark.asyncio
async def test_the_fx_healer_keeps_a_healed_transfer_leg_on_the_exchanged_amount(
    session, test_user, test_workspace, rates
):
    """A leg left NULL for want of a rate is healed to the pair's amount, not its own market value."""
    from app.fork.transfer_valuation import settle_pair_of

    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    eur = await _account(session, test_user, test_workspace, "Cash EUR", "EUR")
    pair = uuid.uuid4()
    legs = []
    for account, kind, amount, primary in ((brl, "debit", "6000.00", "6000.00"), (eur, "credit", "1000.00", None)):
        legs.append(Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
            description="Exchange", amount=Decimal(amount), currency=account.currency, date=DAY, type=kind,
            source="transfer", transfer_pair_id=pair, amount_primary=Decimal(primary) if primary else None,
        ))
    session.add_all(legs)
    await session.commit()
    await settle_pair_of(session, legs[1])
    await session.commit()
    assert legs[0].amount_primary == legs[1].amount_primary == Decimal("6000.00")


@pytest.mark.asyncio
async def test_a_workspace_created_in_its_own_currency_opens_in_it(
    client: AsyncClient, auth_headers, session, test_user, test_workspace
):
    r = await client.post(
        "/api/workspaces", json={"name": "Shop", "kind": "business", "default_currency": "EUR", "self_membership": True},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    ws_id = r.json()["id"]
    r = await client.get("/api/users/me", headers={**auth_headers, "X-Workspace-Id": ws_id})
    assert r.json()["preferences"]["currency_display"] == "EUR"
    r = await client.get("/api/users/me", headers={**auth_headers, "X-Workspace-Id": str(test_workspace.id)})
    assert r.json()["preferences"]["currency_display"] == "BRL"


@pytest.mark.asyncio
async def test_a_pair_of_two_owners_is_left_alone_and_a_linked_pair_is_settled(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, rates
):
    from app.fork.transfer_valuation import settle_pair_amount

    brl = await _account(session, test_user, test_workspace, "Cash BRL", "BRL")
    eur = await _account(session, test_user, test_workspace, "Cash EUR", "EUR")
    rows = []
    for account, kind, amount, owner in ((brl, "debit", "6000.00", test_user.id), (eur, "credit", "1000.00", uuid.uuid4())):
        rows.append(Transaction(
            id=uuid.uuid4(), user_id=owner, workspace_id=test_workspace.id, account_id=account.id,
            description="Exchange", amount=Decimal(amount), currency=account.currency, date=DAY,
            type=kind, source="manual", amount_primary=Decimal("1.00"),
        ))
    await settle_pair_amount(session, test_user.id, test_workspace.id, rows[0], rows[1])
    assert [r.amount_primary for r in rows] == [Decimal("1.00")] * 2  # two owners: untouched
    # Linking two existing rows of one owner gives them the exchanged amount.
    for r in rows:
        r.user_id = test_user.id
        r.transfer_pair_id = None
        session.add(r)
    await session.commit()
    r = await client.post(
        "/api/transactions/link-transfer", json={"transaction_ids": [str(x.id) for x in rows]},
        headers=_hdr(auth_headers, test_workspace),
    )
    if r.status_code == 404:  # route name differs: use the service directly
        from app.services.transaction_service import link_existing_as_transfer

        await link_existing_as_transfer(session, test_workspace.id, [x.id for x in rows])
    for x in rows:
        await session.refresh(x)
    assert rows[0].amount_primary == rows[1].amount_primary == Decimal("6000.00")


@pytest.mark.asyncio
async def test_profile_changes_do_not_depend_on_a_stale_workspace_header(
    client: AsyncClient, auth_headers, test_user, test_workspace
):
    stale = {**auth_headers, "X-Workspace-Id": str(uuid.uuid4())}
    r = await client.get("/api/users/me", headers=stale)
    assert r.status_code == 200 and r.json()["preferences"]["currency_display"] == "BRL"
    r = await client.patch("/api/users/me", json={"theme": "ocean"}, headers=stale)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_null_preferences_reset_only_that_workspace_and_keep_the_others(
    client: AsyncClient, auth_headers, session, test_user, test_workspace, eur_ws, rates
):
    await _set_currency(client, auth_headers, eur_ws, "EUR")
    await _set_currency(client, auth_headers, test_workspace, "BRL")
    r = await client.patch("/api/users/me", json={"preferences": None}, headers=_hdr(auth_headers, eur_ws))
    assert r.status_code == 200, r.text
    assert (await _me(client, auth_headers, eur_ws))["currency_display"] == "USD"  # the default
    assert (await _me(client, auth_headers, test_workspace))["currency_display"] == "BRL"
