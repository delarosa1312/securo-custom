"""#39: forecasts and budgets over bank-synced rows, against a synthetic Pluggy bank (no live provider, no
credentials, no network; see `_bank_data.py`). Every figure was written by hand on the issue before the first run.

Today is 20 Nov 2026. The bank reports Checking 3,000.00, Savings 1,500.00 and a card owing 600.00. Budgets:
Groceries 600, Internet 120. Schedules: Internet 99.90 on the 15th, a transfer of 500.00 Checking to Savings on the
18th. Bank rows: a 18 Nov 150.00 (Groceries); b 19 Nov 80.00 pending (Groceries), posted on the second sync on
20 Nov at 82.50; c 19 Nov 30.00 pending (Groceries), gone on the second sync; d 15 Nov 101.20 "INTERNET SINTETICA";
e the 500.00 move on both accounts; f card parcels 1/3 (10 Oct) and 2/3 (10 Nov) of 3 x 200.00 (Electronics).

The findings posted on #39 (B1 to B3) are fixed; each test below fails on the finding's own figures without its fix.
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, update

import mcp_server.tools  # noqa: F401
from app.models.transaction import Transaction
from app.services import admin_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

from tests.fork import _bank_data as bank_data
from tests.fork import _budget_data as data

DAILY = "/api/reports/cash-flow?months=1&interval=daily"


class Scenario:
    def __init__(self, client, headers, session, user, workspace):
        self.client, self.h, self.session, self.user, self.workspace = client, headers, session, user, workspace
        self.bank = bank_data.FakePluggy()
        self.ctx = CallContext(user_id=user.id, conversation_id=uuid.uuid4())

    async def post(self, path, body):
        r = await self.client.post(path, json=body, headers=self.h)
        assert r.status_code in (200, 201), f"{path} {r.text}"
        return r.json()

    async def get(self, path):
        r = await self.client.get(path, headers=self.h)
        assert r.status_code == 200, f"{path} {r.text}"
        return r.json()

    async def sync(self):
        await bank_data.sync(self.session, self.connection, self.workspace, self.user, self.bank)

    async def rows(self):
        found = await self.session.execute(
            select(Transaction).where(Transaction.workspace_id == self.workspace.id).order_by(Transaction.date))
        return found.scalars().all()

    async def row(self, external_id):
        found = await self.session.execute(select(Transaction).where(Transaction.external_id == external_id))
        return found.scalar_one()

    async def day(self, date, query=""):
        trend = (await self.get(f"{DAILY}{query}"))["trend"]
        return Decimal(str(next(t["value"] for t in trend if t["date"] == date)))

    async def budget(self, name, month="2026-11"):
        body = await self.get(f"{DAILY}&budget_forecast=true")
        found = next(m for m in body["budget_forecast"]["months"] if m["month"] == month)
        return next(c for c in found["categories"] if c["name"] == f"Synthetic {name}")

    async def build(self):
        bank = self.bank
        bank.account("chk", "Synthetic Checking", "BANK", "3000", subtype="CHECKING_ACCOUNT")
        bank.account("sav", "Synthetic Savings", "BANK", "1500", subtype="SAVINGS_ACCOUNT")
        bank.account("card", "Synthetic Card", "CREDIT", "600", subtype="CREDIT_CARD",
                     balanceCloseDate="2026-12-05", balanceDueDate="2026-12-12", creditLimit=5000)
        self.connection, accounts = await bank_data.connect(self.session, self.user, self.workspace, bank)
        self.ids = {k: str(a.id) for k, a in accounts.items()}
        self.cats = {}
        for name in ("Groceries", "Internet", "Electronics"):
            body = {"name": f"Synthetic {name}", "icon": "circle", "color": "#3B82F6"}
            self.cats[name] = (await self.post("/api/categories", body))["id"]
        for name, amount in (("Groceries", "600"), ("Internet", "120")):
            await self.post("/api/budgets", {"category_id": self.cats[name], "amount": amount, "month": "2026-11-01",
                                             "is_recurring": True})
        self.internet = await self.post("/api/recurring-transactions", {
            "account_id": self.ids["chk"], "description": "Synthetic Internet", "amount": "99.90", "currency": "BRL",
            "type": "debit", "frequency": "monthly", "day_of_month": 15, "start_date": "2026-11-15",
            "category_id": self.cats["Internet"], "auto_generate": True})
        await self.post("/api/recurring-transactions", {
            "account_id": self.ids["chk"], "destination_account_id": self.ids["sav"],
            "description": "Synthetic move to savings", "amount": "500", "currency": "BRL", "type": "debit",
            "frequency": "monthly", "day_of_month": 18, "start_date": "2026-11-18", "auto_generate": True})
        r = await self.client.post("/api/recurring-transactions/generate", headers=self.h)
        assert r.status_code == 200, r.text

        bank.row("chk", "t-a", "2026-11-18", "-150", "SUPERMERCADO SINTETICO")
        bank.row("chk", "t-b", "2026-11-19", "-80", "PADARIA SINTETICA", pending=True)
        bank.row("chk", "t-c", "2026-11-19", "-30", "FARMACIA SINTETICA", pending=True)
        bank.row("chk", "t-d", "2026-11-15", "-101.20", "INTERNET SINTETICA")
        bank.row("chk", "t-e1", "2026-11-18", "-500", "TED POUPANCA")
        bank.row("sav", "t-e2", "2026-11-18", "500", "TED POUPANCA")
        for n, when in ((1, "2026-10-10"), (2, "2026-11-10")):
            bank.row("card", f"t-f{n}", when, "200", "LOJA ELETRONICA SINTETICA", installmentNumber=n,
                     totalInstallments=3, totalAmount=600, purchaseDate="2026-10-10T12:00:00.000Z")
        await self.sync()
        # The user files the bank rows; row d is left for the schedule to adopt.
        for key, cat in (("t-a", "Groceries"), ("t-b", "Groceries"), ("t-c", "Groceries"),
                         ("t-f1", "Electronics"), ("t-f2", "Electronics")):
            tx = await self.row(key)
            r = await self.client.patch(f"/api/transactions/{tx.id}", json={"category_id": self.cats[cat]},
                                        headers=self.h)
            assert r.status_code == 200, r.text

    async def second_sync(self):
        self.bank.row("chk", "t-b", "2026-11-20", "-82.50", "PADARIA SINTETICA")
        self.bank.drop("chk", "t-c")
        self.bank.accounts["chk"]["balance"] = 2997.50
        await self.sync()


@pytest.fixture
async def scenario(client, auth_headers, session, test_user, test_workspace, monkeypatch):
    data.pin_today(monkeypatch)
    s = Scenario(client, auth_headers, session, test_user, test_workspace)
    await s.build()
    yield s
    assert all(r.startswith("GET ") for r in s.bank.requests), "the app only reads from the bank"


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"))


@pytest.mark.asyncio
async def test_first_sync_matches_the_hand_figures(scenario):
    s = scenario
    # 1. Balances are the bank's; pending rows b and c move nothing.
    accounts = {a["name"]: money(a["current_balance"]) for a in await s.get("/api/accounts")}
    assert accounts == {"Synthetic Checking": money(3000), "Synthetic Savings": money(1500),
                        "Synthetic Card": money(-600)}
    assert money((await s.get("/api/accounts/available-balance"))["total_primary"]) == money(4500)
    assert money((await s.get("/api/dashboard/summary"))["total_balance_primary"]) == money(3900)
    assert await s.day("2026-11-20") == money(3900)

    # 3. The bank's move shows beside the generated legs (F-004 known limit); the legs, pending on connected accounts
    # and dated before today, no longer move either account (B2): the bank's figures already hold the move.
    assert await s.day("2026-11-21", f"&account_ids={s.ids['sav']}") == money(1500)

    # 4. Groceries: posted a 150.00; b and c (pending) are its scheduled payments.
    groceries = await s.budget("Groceries")
    assert (money(groceries["posted"]), money(groceries["scheduled_payments"]), money(groceries["remaining"])) == (
        money(150), money(110), money(340))

    # 5. Estimate, mean of October: the synced parcel 1/3 is ordinary spending (no series).
    r = await s.client.put("/api/forecast/settings", json={"method": "mean", "lookback_months": 1}, headers=s.h)
    assert r.status_code == 200, r.text
    estimate = await s.get("/api/forecast/discretionary-estimate?view=cash_flow&budget_forecast=true")
    assert [(h["month"], money(h["counted"])) for h in estimate["history"]] == [("2026-10", money(200))]
    months = {m["month"]: money(m["forecast"]) for m in estimate["months"]}
    assert (months["2026-11"], months["2026-12"]) == (money(0), money(200))

    # 6. Synced parcels: the bank's number and count, no series; deleting one warns about the connection.
    f1, f2 = await s.row("t-f1"), await s.row("t-f2")
    assert [(t.installment_number, t.total_installments, t.installment_series_id) for t in (f1, f2)] == [
        (1, 3, None), (2, 3, None)]
    impact = await s.get(f"/api/transactions/{f2.id}/delete-impact")
    assert impact["deleted"][0]["parcel"] == "2/3"
    assert impact["deleted"][0]["warning_codes"] == ["bank_connection"]
    assert {t.external_id for t in await s.rows()} >= {"t-f1", "t-f2"}

    # REST and MCP give the same predictive forecast.
    rest = await s.get("/api/forecast/cashflow?horizon_days=90")
    mcp = await REGISTRY["get_cashflow_forecast"].handler(session=s.session, ctx=s.ctx)
    assert money(rest["summary"]["starting_liquid_balance"]) == money(4500)
    assert mcp["summary"] == rest["summary"]


@pytest.mark.asyncio
async def test_later_syncs_and_savings_switched_off(scenario):
    s = scenario
    await s.second_sync()
    # 7. Same bank id: one row, now posted.
    b = [t for t in await s.rows() if t.external_id == "t-b"]
    assert [t.status for t in b] == ["posted"]
    # 8. Pluggy's feed is not complete, so the row it no longer sends stays pending: in Groceries' scheduled, in
    # no balance (dated before today). Nothing is removed automatically.
    c = await s.row("t-c")
    assert c.status == "pending"
    groceries = await s.budget("Groceries")
    assert money(groceries["scheduled_payments"]) == money(30)
    assert await s.day("2026-11-20") == money("3897.50")

    # A sync with nothing new changes nothing.
    before = [(t.id, t.amount, t.date, t.status) for t in await s.rows()]
    trend_before = (await s.get(f"{DAILY}&budget_forecast=true"))["trend"]
    await s.sync()
    assert [(t.id, t.amount, t.date, t.status) for t in await s.rows()] == before
    assert (await s.get(f"{DAILY}&budget_forecast=true"))["trend"] == trend_before

    # 1. Savings switched off: available and the predictive forecast leave it out, the total stays.
    r = await s.client.patch(f"/api/accounts/{s.ids['sav']}", json={"include_in_available": False}, headers=s.h)
    assert r.status_code == 200, r.text
    available = await s.get("/api/accounts/available-balance")
    assert money(available["total_primary"]) == money("2997.50")
    assert [a["name"] for a in available["excluded_accounts"]] == ["Synthetic Savings"]
    assert money((await s.get("/api/dashboard/summary"))["total_balance_primary"]) == money("3897.50")
    rest = await s.get("/api/forecast/cashflow?horizon_days=90")
    s.session.expire_all()  # an MCP call reads in its own session
    mcp = await REGISTRY["get_cashflow_forecast"].handler(session=s.session, ctx=s.ctx)
    assert money(mcp["summary"]["starting_liquid_balance"]) == money("2997.50")
    assert mcp["summary"] == rest["summary"]


@pytest.mark.asyncio
async def test_past_placeholders_on_connected_accounts_stay_out_of_projections(scenario):
    # B1, B2 (decision A): the bank's Internet row is not matched to the 15 Nov placeholder (amount and wording differ),
    # and its transfer rows sit beside the generated legs. Those rows are pending, on connected accounts, dated
    # before today: like the bank's own pending rows they move no projection. Nothing changes them: they stay pending
    # rows in Transactions for the user to delete (the Overdue list holds occurrences that are not rows yet).
    s = scenario
    internet = [t for t in await s.rows() if str(t.recurring_transaction_id) == s.internet["id"]]
    assert [(money(t.amount), t.status, t.date.isoformat()) for t in internet] == [(money("99.90"), "pending", "2026-11-15")]

    # Checking and Savings keep the bank's figures from tomorrow.
    assert await s.day("2026-11-21", f"&account_ids={s.ids['chk']}") == money(3000)
    assert await s.day("2026-11-21", f"&account_ids={s.ids['sav']}") == money(1500)
    # All accounts: today 3,900.00 less 360.10 still to spend (Groceries 340.00; Internet 120.00 less the 99.90
    # placeholder it still schedules, 20.10). The plan's 3,541.20 assumed the bank row matched (101.20 posted).
    assert await s.day("2026-11-30", "&budget_forecast=true") == money("3539.90")
    summary = await s.get("/api/dashboard/summary")
    assert money(summary["projected_balance_primary"]) == money(3900)

    # The predictive forecast, Savings switched off: only December's Internet and move leave available money.
    r = await s.client.patch(f"/api/accounts/{s.ids['sav']}", json={"include_in_available": False}, headers=s.h)
    assert r.status_code == 200, r.text
    forecast = await s.get("/api/forecast/cashflow?horizon_days=45")
    assert money(forecast["summary"]["total_projected_outflow"]) == money("599.90")


@pytest.mark.asyncio
async def test_posted_row_takes_the_bank_amount_and_date(scenario):
    # B3: the bank posts b under the same id at 82.50 on 20 Nov; the row takes both, so the ledger meets the bank's
    # 2,997.50 without the sync touching the opening balance row.
    s = scenario

    async def opening():
        rows = [t for t in await s.rows() if t.source == "opening_balance" and str(t.account_id) == s.ids["chk"]]
        return [(t.date, money(t.amount), t.type) for t in rows]

    before = await opening()
    await s.second_sync()
    b = await s.row("t-b")
    assert (money(b.amount), b.date.isoformat(), b.status) == (money("82.50"), "2026-11-20", "posted")
    assert b.effective_date.isoformat() == "2026-11-20"
    assert money((await s.budget("Groceries"))["posted"]) == money("232.50")
    assert await opening() == before


async def _calendar(s, month, account):
    body = await s.get(f"/api/transactions/calendar?month={month}&account_ids={s.ids[account]}")
    return {d["date"]: money(d["ending_balance"]) for d in body["days"]}


@pytest.mark.asyncio
async def test_calendar_past_days_follow_the_bank(scenario):
    # The calendar walks back from the bank's 3,000.00 through Checking's rows since the grid's start. Checking's
    # ledger starts with the sync's opening balance row on 14 Nov, so it reads 0.00 before. The 15 Nov placeholder
    # (99.90) and the 18 Nov leg (500.00) are not in the bank's figure, so they move no day: 14 Nov is
    # 3,000 + 150 + 80 + 30 + 101.20 + 500 = 3,861.20; 15 Nov less d (101.20); 18 Nov less a and e1; 19 Nov less b
    # and c (the bank's own pending rows keep their move).
    s = scenario
    days = await _calendar(s, "2026-11-01", "chk")
    assert [days[f"2026-11-{d}"] for d in ("01", "13", "14", "15", "17", "18", "19", "20")] == [
        money(0), money(0), money("3861.20"), money(3760), money(3760), money(3110), money(3000), money(3000)]
    # A past month's grid walks back through the same rows: October, before the ledger starts, stays at 0.00.
    assert (await _calendar(s, "2026-10-01", "chk"))["2026-10-31"] == money(0)

    # The usual case, a ledger that starts before the grid: an older bank row moves the opening row to September,
    # and November reads the same from its first day.
    s.bank.row("chk", "t-old", "2026-09-05", "-10", "PADARIA SINTETICA")
    await s.sync()
    days = await _calendar(s, "2026-11-01", "chk")
    assert [days[f"2026-11-{d}"] for d in ("01", "14", "15", "18", "19", "20")] == [
        money("3861.20"), money("3861.20"), money(3760), money(3110), money(3000), money(3000)]


@pytest.mark.asyncio
async def test_accrual_card_placeholder_counts_once(scenario):
    # A card schedule's 15 Nov placeholder beside the bank's posted 55.90: in accrual mode both would fall on the
    # 12 Dec bill. The placeholder moves nothing, so the Cash Flow is the same as with the placeholder ignored.
    s = scenario
    await s.post("/api/recurring-transactions", {
        "account_id": s.ids["card"], "description": "Synthetic Streaming", "amount": "55.90", "currency": "BRL",
        "type": "debit", "frequency": "monthly", "day_of_month": 15, "start_date": "2026-11-15",
        "auto_generate": True})
    r = await s.client.post("/api/recurring-transactions/generate", headers=s.h)
    assert r.status_code == 200, r.text
    s.bank.row("card", "t-s", "2026-11-15", "55.90", "STREAMING SINTETICO")
    s.bank.accounts["card"]["balance"] = 655.90
    await s.sync()
    await admin_service.set_app_setting(s.session, "credit_card_accounting_mode", "accrual")
    placeholder = next(t for t in await s.rows() if t.description == "Synthetic Streaming" and t.status == "pending")
    assert placeholder.date.isoformat() == "2026-11-15"
    chart = f"/api/dashboard/balance-history?month=2026-12-01&account_ids={s.ids['card']}"

    async def december():
        # The earlier months of comparison are left out: their past balance still backs the placeholder out.
        history = await s.get(chart)
        return (await s.get(DAILY))["trend"], history["opening_balance"], history["current"]

    with_placeholder = await december()
    await s.session.execute(update(Transaction).where(Transaction.id == placeholder.id).values(is_ignored=True))
    await s.session.commit()
    # The Cash Flow and the Balance Evolution chart (December, card only) read as if the placeholder was not there.
    assert await december() == with_placeholder


@pytest.mark.asyncio
async def test_posted_row_ignores_a_stale_pending_read(scenario):
    # After b posts at 82.50, the bank sends b again as pending at 80.00 under the same id: the row keeps the posted
    # figures and the opening balance row is not rewritten.
    s = scenario
    await s.second_sync()
    opening = [(t.date, money(t.amount)) for t in await s.rows() if t.source == "opening_balance"]
    s.bank.row("chk", "t-b", "2026-11-19", "-80", "PADARIA SINTETICA", pending=True)
    await s.sync()
    b = await s.row("t-b")
    assert (money(b.amount), b.date.isoformat(), b.status) == (money("82.50"), "2026-11-20", "posted")
    assert [(t.date, money(t.amount)) for t in await s.rows() if t.source == "opening_balance"] == opening
    # The bank then corrects the posted amount to 83.00 (balance 2,997.00): the row takes it, as the stale read did
    # not become what the bank sent last.
    s.bank.row("chk", "t-b", "2026-11-20", "-83", "PADARIA SINTETICA")
    s.bank.accounts["chk"]["balance"] = 2997.00
    await s.sync()
    b = await s.row("t-b")
    assert (money(b.amount), b.status) == (money(83), "posted")
    assert [(t.date, money(t.amount)) for t in await s.rows() if t.source == "opening_balance"] == opening


@pytest.mark.asyncio
async def test_pending_row_follows_the_bank_dates(scenario):
    # g: pending 17 Nov, sent again pending on 18 Nov, posted on 19 Nov: the row follows each date. k: the same
    # path, but its date was changed on our side to 16 Nov: it stays.
    s = scenario
    for key in ("t-g", "t-k"):
        s.bank.row("chk", key, "2026-11-17", "-40", "LOJA SINTETICA", pending=True)
    await s.sync()
    k = await s.row("t-k")
    await s.session.execute(update(Transaction).where(Transaction.id == k.id).values(
        date=date(2026, 11, 16), effective_date=date(2026, 11, 16)))
    await s.session.commit()
    for key in ("t-g", "t-k"):
        s.bank.row("chk", key, "2026-11-18", "-40", "LOJA SINTETICA", pending=True)
    await s.sync()
    assert (await s.row("t-g")).date.isoformat() == "2026-11-18"
    for key in ("t-g", "t-k"):
        s.bank.row("chk", key, "2026-11-19", "-40", "LOJA SINTETICA")
    await s.sync()
    g, k = await s.row("t-g"), await s.row("t-k")
    assert (g.date.isoformat(), g.effective_date.isoformat(), g.status) == ("2026-11-19", "2026-11-19", "posted")
    assert (k.date.isoformat(), k.status) == ("2026-11-16", "posted")


@pytest.mark.asyncio
async def test_card_parcel_keeps_its_month_when_posted_on_the_purchase_date(scenario):
    # Mercado Pago dates a pending parcel on its purchase; the listing moves parcel 2/3 to 10 Nov and 3/3 to 10 Dec.
    # Parcel 2 posts still dated on the purchase (10 Oct): it keeps 10 Nov. Parcel 3 posts on 19 Nov: it takes it.
    s = scenario
    purchase = "2026-10-10T12:00:00.000Z"
    for n in (2, 3):
        s.bank.row("card", f"t-h{n}", "2026-10-10", "100", "LOJA PARCELADA SINTETICA", pending=True,
                   installmentNumber=n, totalInstallments=3, totalAmount=300, purchaseDate=purchase)
    await s.sync()
    assert [(await s.row(f"t-h{n}")).date.isoformat() for n in (2, 3)] == ["2026-11-10", "2026-12-10"]
    s.bank.row("card", "t-h2", "2026-10-10", "100", "LOJA PARCELADA SINTETICA",
               installmentNumber=2, totalInstallments=3, totalAmount=300, purchaseDate=purchase)
    s.bank.row("card", "t-h3", "2026-11-19", "100", "LOJA PARCELADA SINTETICA",
               installmentNumber=3, totalInstallments=3, totalAmount=300, purchaseDate=purchase)
    await s.sync()
    h2, h3 = await s.row("t-h2"), await s.row("t-h3")
    assert [(t.date.isoformat(), t.status) for t in (h2, h3)] == [("2026-11-10", "posted"), ("2026-11-19", "posted")]
