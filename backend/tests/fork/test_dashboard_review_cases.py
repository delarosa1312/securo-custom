"""#98 deep review cases: each found a gap in the views' identities. Synthetic data only; today pinned to 2026-11-20.

p1 overdue pending row from an earlier month, p2 split row with a transfer-like part, p3 pair with one leg posted,
p4 connected account's transfer-leg placeholder, p5 pair legs on two days, p6 uncategorized money in and out,
p7 internal transfer between two currencies, p8 an asset (totals equal the card), p4b the placeholder with all accounts,
p9 an overdue transfer occurrence with both legs selected and one leg on a connected account.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest

from app.fork import account_projection, category_breakdown, month_flow, upcoming_items  # noqa: F401
from app.fork.account_projection import projected_balances_by_account
from app.fork.category_breakdown import category_breakdown as breakdown
from app.fork.month_flow import month_flow as flow
from app.fork.upcoming_items import upcoming_items as upcoming
from app.services import dashboard_service
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata

NOV, OCT = date(2026, 11, 1), date(2026, 10, 1)


def say(name, **values):
    print(f"\nPROBE {name}: " + ", ".join(f"{k}={v}" for k, v in values.items()), flush=True)


async def _base(session, user, ws, monkeypatch):
    data.pin_today(monkeypatch)
    return await pdata.Base(session, user, ws).build()


@pytest.mark.asyncio
async def test_p1_overdue_pending_from_last_month(session, test_user, test_workspace, monkeypatch):
    b = await _base(session, test_user, test_workspace, monkeypatch)
    await b.txn(b.checking, "50", date(2026, 10, 15), status="pending")
    nov = await flow(session, test_workspace.id, test_user.id, NOV, [b.checking.id])
    octo = await flow(session, test_workspace.id, test_user.id, OCT, [b.checking.id])
    bal = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, [b.checking.id])
    say("p1", nov_open=nov.opening, nov_close=nov.closing, nov_exp=nov.projected.expenses, nov_fx=nov.fx_adjustment,
        oct_open=octo.opening, oct_close=octo.closing, oct_exp=octo.projected.expenses, oct_fx=octo.fx_adjustment,
        card_projected=bal.totals.projected)
    assert nov.fx_adjustment == 0 and octo.fx_adjustment == 0


@pytest.mark.asyncio
async def test_p2_split_with_transfer_like_part(session, test_user, test_workspace, monkeypatch):
    b = await _base(session, test_user, test_workspace, monkeypatch)
    groceries = await b.category("Groceries")
    invest = await b.category("Investments", treat_as_transfer=True)
    await data.split_txn(session, test_user, test_workspace, b.checking, date(2026, 11, 5), [(groceries, "70"), (invest, "30")])
    nov = await flow(session, test_workspace.id, test_user.id, NOV, [b.checking.id])
    p = nov.projected
    say("p2", open=nov.opening, close=nov.closing, exp=p.expenses, t_out=p.transfers_out, other=p.other, fx=nov.fx_adjustment)
    assert nov.fx_adjustment == 0


@pytest.mark.asyncio
async def test_p3_pair_one_leg_posted_other_pending(session, test_user, test_workspace, monkeypatch):
    b = await _base(session, test_user, test_workspace, monkeypatch)
    pair = uuid.uuid4()
    out_leg = await b.txn(b.checking, "300", date(2026, 11, 18), "debit", source="transfer")
    in_leg = await b.txn(b.savings, "300", date(2026, 11, 23), "credit", status="pending", source="transfer")
    out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
    await session.commit()
    items = await upcoming(session, test_workspace.id, test_user.id, NOV, None)
    bal = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, None)
    gap = bal.totals.confirmed + items.net + items.fx_adjustment - bal.totals.projected
    nov = await flow(session, test_workspace.id, test_user.id, NOV, None)
    listed = [(i.kind, i.transfer, i.counts, i.amount) for i in items.items]
    say("p3", confirmed=bal.totals.confirmed, projected=bal.totals.projected, net=items.net, fx=items.fx_adjustment,
        gap=gap, listed=listed, flow_in=nov.projected.transfers_in, flow_out=nov.projected.transfers_out,
        flow_internal=nov.projected.internal_transfers)
    assert gap == 0


@pytest.mark.asyncio
async def test_p4_connected_transfer_leg_placeholder(session, test_user, test_workspace, monkeypatch):
    from app.models.bank_connection import BankConnection

    b = await _base(session, test_user, test_workspace, monkeypatch)
    conn = await data.add(b.session, BankConnection(
        id=uuid.uuid4(), user_id=b.user.id, workspace_id=b.ws.id, provider="test", external_id="synthetic",
        institution_name="Synthetic Bank", credentials={}, status="active", created_at=datetime.now(timezone.utc),
    ))
    bank = await data.account(b.session, b.user, b.ws, "Bank", connection_id=conn.id)
    bank.balance = D("300")
    await session.commit()
    pair = uuid.uuid4()
    out_leg = await b.txn(bank, "25", date(2026, 11, 18), "debit", status="pending", source="recurring")
    in_leg = await b.txn(b.checking, "25", date(2026, 11, 18), "credit", status="pending", source="recurring")
    out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
    await session.commit()
    nov = await flow(session, test_workspace.id, test_user.id, NOV, [bank.id])
    p = nov.projected
    say("p4", open=nov.opening, close=nov.closing, exp=p.expenses, t_out=p.transfers_out, fx=nov.fx_adjustment)
    assert nov.fx_adjustment == 0


@pytest.mark.asyncio
async def test_p5_pair_legs_on_two_days_both_selected(session, test_user, test_workspace, monkeypatch):
    b = await _base(session, test_user, test_workspace, monkeypatch)
    pair = uuid.uuid4()
    out_leg = await b.txn(b.checking, "300", date(2026, 11, 5), "debit", source="transfer")
    in_leg = await b.txn(b.savings, "300", date(2026, 11, 6), "credit", source="transfer")
    out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
    await session.commit()
    nov = await flow(session, test_workspace.id, test_user.id, NOV, [b.checking.id, b.savings.id])
    p = nov.projected
    say("p5", t_in=p.transfers_in, t_out=p.transfers_out, internal=p.internal_transfers, fx=nov.fx_adjustment)
    assert p.transfers_in == p.transfers_out == 0 and p.internal_transfers == D("300")


@pytest.mark.asyncio
async def test_p6_uncategorized_income_and_spending_net(session, test_user, test_workspace, monkeypatch):
    b = await _base(session, test_user, test_workspace, monkeypatch)
    await b.txn(b.checking, "500", date(2026, 11, 3), "credit")
    await b.txn(b.checking, "200", date(2026, 11, 4), "debit")
    result = await breakdown(session, test_workspace.id, test_user.id, NOV, [b.checking.id])
    say("p6", income=[(line.name, line.confirmed) for line in result.income], expenses=[(line.name, line.confirmed) for line in result.expenses])
    assert result.total("expenses", "confirmed") == D("200")


@pytest.mark.asyncio
async def test_p7_cross_currency_internal_transfer(session, test_user, test_workspace, monkeypatch):
    """A pending future transfer BRL -> USD between two selected accounts, saved at 5.00 while today's is 6.00."""
    b = await _base(session, test_user, test_workspace, monkeypatch)
    await data.usd_rate(session, "BRL", "5", when=date(2026, 11, 1))
    await data.usd_rate(session, "BRL", "6", when=data.TODAY)
    usd = await data.account(session, test_user, test_workspace, "USD", currency="USD")
    pair = uuid.uuid4()
    out_leg = await b.txn(b.checking, "500", date(2026, 11, 25), "debit", status="pending", source="transfer")
    in_leg = await b.txn(usd, "100", date(2026, 11, 25), "credit", status="pending", source="transfer", amount_primary="500")
    out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
    await session.commit()
    items = await upcoming(session, test_workspace.id, test_user.id, NOV, None)
    bal = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, None)
    gap = bal.totals.confirmed + items.net + items.fx_adjustment - bal.totals.projected
    say("p7", confirmed=bal.totals.confirmed, projected=bal.totals.projected, net=items.net, fx=items.fx_adjustment, gap=gap,
        other=bal.totals.by_group["other"])
    assert gap == 0


@pytest.mark.asyncio
async def test_p8_asset_in_workspace(session, test_user, test_workspace, monkeypatch):
    from app.models.asset import Asset
    from app.models.asset_value import AssetValue

    await _base(session, test_user, test_workspace, monkeypatch)
    asset = Asset(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="House",
                  type="real_estate", currency="BRL")
    session.add(asset)
    await session.flush()
    session.add(AssetValue(id=uuid.uuid4(), asset_id=asset.id, amount=D("100000"), date=date(2026, 11, 1)))
    await session.commit()
    got = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, None)
    card = await dashboard_service.get_summary(session, test_workspace.id, test_user.id, month=NOV, account_ids=None)
    say("p8", ours=(got.totals.confirmed, got.totals.projected),
        card=(card.total_balance_primary, card.projected_balance_primary), assets=card.assets_value_primary)
    assert got.totals.projected == D(str(card.projected_balance_primary)).quantize(D("0.01"))


@pytest.mark.asyncio
async def test_p4b_connected_transfer_placeholder_all_accounts(session, test_user, test_workspace, monkeypatch):
    from app.models.bank_connection import BankConnection

    b = await _base(session, test_user, test_workspace, monkeypatch)
    conn = await data.add(b.session, BankConnection(
        id=uuid.uuid4(), user_id=b.user.id, workspace_id=b.ws.id, provider="test", external_id="synthetic",
        institution_name="Synthetic Bank", credentials={}, status="active", created_at=datetime.now(timezone.utc),
    ))
    bank = await data.account(b.session, b.user, b.ws, "Bank", connection_id=conn.id)
    bank.balance = D("300")
    await session.commit()
    pair = uuid.uuid4()
    # As recurring_generation writes a schedule's legs: pending on the connected account, posted on the manual one.
    out_leg = await b.txn(bank, "25", date(2026, 11, 18), "debit", status="pending", source="recurring")
    in_leg = await b.txn(b.checking, "25", date(2026, 11, 18), "credit", status="posted", source="recurring")
    out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
    await session.commit()
    nov = await flow(session, test_workspace.id, test_user.id, NOV, None)
    p = nov.projected
    say("p4b", open=nov.opening, close=nov.closing, inc=p.income, exp=p.expenses, t_in=p.transfers_in,
        t_out=p.transfers_out, internal=p.internal_transfers, fx=nov.fx_adjustment)
    assert nov.fx_adjustment == 0 and p.expenses >= 0


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["both", "all"])
@pytest.mark.parametrize("connected_leg", ["source", "destination"])
async def test_p9_overdue_transfer_occurrence_one_leg_connected(
    session, test_user, test_workspace, monkeypatch, connected_leg, scope,
):
    """The gate refuses the connected leg: it moves nothing, and the manual leg alone moves the selection."""
    from app.models.bank_connection import BankConnection

    b = await _base(session, test_user, test_workspace, monkeypatch)
    conn = await data.add(b.session, BankConnection(
        id=uuid.uuid4(), user_id=b.user.id, workspace_id=b.ws.id, provider="test", external_id="synthetic",
        institution_name="Synthetic Bank", credentials={}, status="active", created_at=datetime.now(timezone.utc),
    ))
    bank = await data.account(b.session, b.user, b.ws, "Bank", connection_id=conn.id)
    bank.balance = D("300")
    await session.commit()
    src, dst = (bank, b.checking) if connected_leg == "source" else (b.checking, bank)
    await b.rule(src, "40", date(2026, 11, 12), destination_account_id=dst.id, auto_generate=False)
    ids = [b.checking.id, bank.id] if scope == "both" else None
    items = await upcoming(session, test_workspace.id, test_user.id, NOV, ids)
    bal = await projected_balances_by_account(session, test_workspace.id, test_user.id, NOV, ids)
    nov = await flow(session, test_workspace.id, test_user.id, NOV, ids)
    gap = bal.totals.confirmed + items.net + items.fx_adjustment - bal.totals.projected
    legs = {i.account_id: (i.transfer, i.counts) for i in items.items if i.kind == "overdue_occurrence"}
    say("p9", leg=connected_leg, scope=scope, confirmed=bal.totals.confirmed, projected=bal.totals.projected, net=items.net,
        fx=items.fx_adjustment, gap=gap, legs=legs, close=nov.closing)
    assert legs[bank.id][1] is False and legs[bank.id][0] != "internal"
    assert legs[b.checking.id] == ("out" if connected_leg == "destination" else "in", True)
    assert items.fx_adjustment == 0 and gap == 0
    assert nov.closing == bal.totals.projected
