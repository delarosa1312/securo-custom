"""#121: a provision may count its category's whole group. Off by default (exact category); never counts the same
money twice with a provision of one category inside the group. Synthetic data; today is pinned to 2026-11-20."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.fork import provisions
from tests.fork import _budget_data as data

D = Decimal
TODAY = data.TODAY
NOV = date(2026, 11, 1)


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _world(session, user, ws):
    checking = await data.account(session, user, ws, "Synthetic Checking")
    group = await data.group(session, user, ws, "Leisure group")
    leisure = await data.category(session, user, ws, "Leisure", group_id=group.id)
    entertainment = await data.category(session, user, ws, "Entertainment", group_id=group.id)
    other = await data.category(session, user, ws, "Groceries")
    return checking, leisure, entertainment, other


async def _provision(session, user, ws, account, cat, amount, name, *, group=None):
    rule = await data.recurring(session, user, ws, account, str(amount), NOV, cat=cat)
    rule.start_date, rule.day_of_month, rule.description = date(2026, 10, 1), 1, name
    rule.is_provision, rule.provision_include_group = True, group
    await session.commit()
    return rule


async def _left(session, rules, rule):
    ledger = await provisions.load(session, rule.workspace_id, rules, NOV, NOV + timedelta(days=40), TODAY)
    counted = ledger.count(rule, NOV)
    assert counted is not None
    return counted.amount


@pytest.mark.asyncio
async def test_default_counts_the_exact_category_only(session, test_user, test_workspace, today):
    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    rule = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure")
    await data.txn(session, test_user, ws, checking, "100", date(2026, 11, 5), cat=entertainment)
    assert await _left(session, [rule], rule) == D("300.00")  # a child's spending is not the exact category's


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", [True])
async def test_group_scope_counts_the_whole_group_and_is_what_the_issue_asks(session, test_user, test_workspace, today, flag):
    ws = test_workspace
    checking, leisure, entertainment, other = await _world(session, test_user, ws)
    rule = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure", group=flag)
    await data.txn(session, test_user, ws, checking, "100", date(2026, 11, 5), cat=entertainment)
    await data.txn(session, test_user, ws, checking, "50", date(2026, 11, 6), cat=leisure)
    await data.txn(session, test_user, ws, checking, "80", date(2026, 11, 7), cat=other)  # another group: not counted
    assert await _left(session, [rule], rule) == D("150.00")


@pytest.mark.asyncio
async def test_group_scope_refunds_pending_and_floor(session, test_user, test_workspace, today):
    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    rule = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure", group=True)
    await data.txn(session, test_user, ws, checking, "100", date(2026, 11, 5), cat=entertainment)
    await data.txn(session, test_user, ws, checking, "30", date(2026, 11, 8), "credit", cat=entertainment)  # refund
    await data.txn(session, test_user, ws, checking, "20", date(2026, 11, 25), cat=leisure, status="pending")
    assert await _left(session, [rule], rule) == D("210.00")
    await data.txn(session, test_user, ws, checking, "500", date(2026, 11, 9), cat=entertainment)
    assert await _left(session, [rule], rule) == D("0.00")


@pytest.mark.asyncio
async def test_a_category_without_a_group_falls_back_to_exact(session, test_user, test_workspace, today):
    ws = test_workspace
    checking, _, _, other = await _world(session, test_user, ws)
    rule = await _provision(session, test_user, ws, checking, other, 200, "Groceries", group=True)
    await data.txn(session, test_user, ws, checking, "60", date(2026, 11, 5), cat=other)
    assert await _left(session, [rule], rule) == D("140.00")


@pytest.mark.asyncio
async def test_a_group_and_an_inner_provision_never_count_the_same_money_twice(session, test_user, test_workspace, today):
    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    wide = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure", group=True)
    inner = await _provision(session, test_user, ws, checking, entertainment, 100, "Entertainment")
    both = [wide, inner]
    await data.txn(session, test_user, ws, checking, "40", date(2026, 11, 5), cat=entertainment)
    # Entertainment keeps 60 of its own 100; the group has 260 left, 60 of it already counted by Entertainment.
    assert await _left(session, both, inner) == D("60.00")
    assert await _left(session, both, wide) == D("200.00")
    # The same through the group provision alone: another view reads the same figures.
    assert await _left(session, [wide], wide) == D("200.00")
    await data.txn(session, test_user, ws, checking, "60", date(2026, 11, 6), cat=entertainment)
    assert (await _left(session, both, inner), await _left(session, both, wide)) == (D("0.00"), D("200.00"))


@pytest.mark.asyncio
async def test_two_group_provisions_share_the_group_once(session, test_user, test_workspace, today):
    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    first = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure A", group=True)
    second = await _provision(session, test_user, ws, checking, entertainment, 100, "Leisure B", group=True)
    await data.txn(session, test_user, ws, checking, "320", date(2026, 11, 5), cat=entertainment)
    both = [first, second]
    # Taken in a fixed order (date, then id): together they leave 400 - 320, never 300 + 100 twice over.
    assert sorted([await _left(session, both, first), await _left(session, both, second)]) == [D("0.00"), D("80.00")]


@pytest.mark.asyncio
async def test_the_estimate_leaves_out_the_whole_group_of_a_group_provision(session, test_user, test_workspace, today):
    from app.fork.discretionary_estimate_service import load_settings

    ws = test_workspace
    checking, leisure, entertainment, other = await _world(session, test_user, ws)
    ids = (leisure.id, entertainment.id, other.id)
    exact = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure")
    assert (await load_settings(session, ws.id)).provision_category_ids == {ids[0]}
    exact.provision_include_group = True
    await session.commit()
    assert (await load_settings(session, ws.id)).provision_category_ids == {ids[0], ids[1]}


@pytest.mark.asyncio
async def test_rest_and_mcp_carry_the_scope(session, client, auth_headers, test_user, test_workspace, today):
    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY

    ws = test_workspace
    checking, leisure, _, _ = await _world(session, test_user, ws)
    account_id, category_id = str(checking.id), str(leisure.id)
    body = {
        "description": "Leisure allowance", "amount": 300, "currency": "BRL", "type": "debit", "frequency": "monthly",
        "start_date": "2026-12-01", "account_id": account_id, "category_id": category_id, "is_provision": True,
    }
    on = await client.post("/api/recurring-transactions", json={**body, "provision_include_group": True}, headers=auth_headers)
    assert on.status_code == 201 and on.json()["provision_include_group"] is True
    patched = await client.patch(
        f"/api/recurring-transactions/{on.json()['id']}", json={"provision_include_group": None}, headers=auth_headers
    )
    assert patched.status_code == 200 and patched.json()["provision_include_group"] is None  # back to exact

    external = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)
    update = REGISTRY["propose_update_recurring_transaction"].handler
    preview = await update(session=session, ctx=external, recurring_id=on.json()["id"], provision_include_group=True)
    assert preview["changes"] == {"provision_include_group": True}
    applied = await update(session=session, ctx=external, recurring_id=on.json()["id"], provision_include_group=True, apply=True)
    assert applied.get("applied") is True


# #136 ---------------------------------------------------------------------------------------------------------------


async def _eur_group_usd_inner(session, user, ws, today_rate="0.9"):
    checking, leisure, entertainment, _ = await _world(session, user, ws)
    wide = await _provision(session, user, ws, checking, leisure, 300, "Leisure", group=True)
    inner = await _provision(session, user, ws, checking, entertainment, 100, "Entertainment")
    wide.currency, inner.currency = "EUR", "USD"
    await data.usd_rate(session, quote="EUR", rate=today_rate, when=date(2026, 11, 1))
    await session.commit()
    return checking, entertainment, wide, inner


@pytest.mark.asyncio
async def test_an_inner_allowance_in_another_currency_is_not_counted_twice(session, test_user, test_workspace, today):
    """Group 300 EUR; Entertainment 100 USD with 40 USD spent (36.00 EUR at 0.9): the inner provision keeps 60 USD,
    54.00 EUR, which the group must not count again: 300 - 36 - 54 = 210.00."""
    ws = test_workspace
    checking, entertainment, wide, inner = await _eur_group_usd_inner(session, test_user, ws)
    await data.txn(session, test_user, ws, checking, "40", date(2026, 11, 5), cat=entertainment, currency="USD")
    both = [wide, inner]
    assert await _left(session, both, inner) == D("60.00")
    assert await _left(session, both, wide) == D("210.00")
    assert await _left(session, [wide], wide) == D("210.00")  # another view reads the same figures


@pytest.mark.asyncio
async def test_without_a_rate_the_cross_currency_inner_is_reported_not_guessed(session, test_user, test_workspace, today):
    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    wide = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure", group=True)
    inner = await _provision(session, test_user, ws, checking, entertainment, 100, "Entertainment")
    wide.currency, inner.currency = "EUR", "USD"
    await session.commit()
    ledger = await provisions.load(session, ws.id, [wide, inner], NOV, NOV + timedelta(days=40), TODAY)
    assert "USD" in ledger.unconverted_currencies
    counted = ledger.count(wide, NOV)
    assert counted is not None and counted.amount == D("300.00")  # nothing to convert with: the group is not reduced by a guess


@pytest.mark.asyncio
async def test_a_skipped_inner_occurrence_is_not_taken_out_of_the_group(session, test_user, test_workspace, today):
    from app.fork import recurring_lifecycle

    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    wide = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure", group=True)
    inner = await _provision(session, test_user, ws, checking, entertainment, 100, "Entertainment")
    both = [wide, inner]
    assert await _left(session, both, wide) == D("200.00")  # the inner 100 is counted by Entertainment
    inner.is_provision = False
    await session.commit()
    await recurring_lifecycle.skip(session, ws.id, inner.id, NOV)
    await session.refresh(inner)
    inner.is_provision = True
    await session.commit()
    ledger = await provisions.load(session, ws.id, both, NOV, NOV + timedelta(days=40), TODAY)
    counted = ledger.count(wide, NOV)
    assert counted is not None and counted.amount == D("300.00")  # November's Entertainment occurrence counts nothing
    assert provisions.dated(inner, ledger, NOV, NOV + timedelta(days=30)) == []


@pytest.mark.asyncio
async def test_two_group_provisions_in_two_currencies_do_not_both_take_out_the_inner(session, test_user, test_workspace, today):
    """Leisure 300 EUR and 100 USD, Entertainment 100 USD, nothing spent: the inner 100 USD leaves out of the USD
    group provision only (its own currency), so the three allowances still add up to 300 EUR + 0 USD + 100 USD."""
    ws = test_workspace
    checking, leisure, entertainment, _ = await _world(session, test_user, ws)
    eur = await _provision(session, test_user, ws, checking, leisure, 300, "Leisure EUR", group=True)
    usd = await _provision(session, test_user, ws, checking, leisure, 100, "Leisure USD", group=True)
    inner = await _provision(session, test_user, ws, checking, entertainment, 100, "Entertainment")
    eur.currency, usd.currency, inner.currency = "EUR", "USD", "USD"
    await data.usd_rate(session, quote="EUR", rate="0.9", when=date(2026, 11, 1))
    await session.commit()
    rules = [eur, usd, inner]
    assert await _left(session, rules, eur) == D("300.00")
    assert await _left(session, rules, usd) == D("0.00")
    assert await _left(session, rules, inner) == D("100.00")
