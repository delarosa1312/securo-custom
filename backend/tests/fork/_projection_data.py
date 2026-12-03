"""F-006 reconciliation dataset: one base plus one component at a time. Synthetic data only.

Today is pinned to Friday 2026-11-20. The base is a checking account opened
with 1,000.00 and a savings account opened with 500.00 on 2026-09-01, so every
view starts from 1,500.00 and a component's effect is the difference from it.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from app.models.invoice import Invoice

from tests.fork import _budget_data as data

OPENED = date(2026, 9, 1)
BASE_TOTAL = Decimal("1500.00")


class Base:
    def __init__(self, session, user, ws):
        self.session, self.user, self.ws = session, user, ws

    async def build(self) -> "Base":
        s, u, w = self.session, self.user, self.ws
        self.checking = await data.account(s, u, w, "Checking")
        self.savings = await data.account(s, u, w, "Savings", acct_type="savings")
        await data.txn(s, u, w, self.checking, "1000", OPENED, "credit", source="opening_balance")
        await data.txn(s, u, w, self.savings, "500", OPENED, "credit", source="opening_balance")
        return self

    async def txn(self, acct, amount, when, txn_type="debit", **extra):
        return await data.txn(self.session, self.user, self.ws, acct, amount, when, txn_type, **extra)

    async def category(self, name, **flags):
        return await data.category(self.session, self.user, self.ws, name, **flags)

    async def rule(self, acct, amount, next_occurrence, txn_type="debit", cat=None, **extra):
        rule = await data.recurring(self.session, self.user, self.ws, acct, amount, next_occurrence, cat, txn_type)
        for key, value in extra.items():
            setattr(rule, key, value)
        await self.session.commit()
        return rule

    async def transfer(self, src, dst, amount, when, status="posted"):
        pair = uuid.uuid4()
        out_leg = await self.txn(src, amount, when, "debit", status=status, source="transfer")
        in_leg = await self.txn(dst, amount, when, "credit", status=status, source="transfer")
        out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
        await self.session.commit()
        return out_leg, in_leg

    async def invoice(self, amount, due, direction="receivable"):
        row = Invoice(
            id=uuid.uuid4(), workspace_id=self.ws.id, user_id=self.user.id, status="open", origin="imported",
            direction=direction, issue_date=date(2026, 11, 1), due_date=due, currency="BRL",
            total=Decimal(amount), created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
        )
        return await data.add(self.session, row)


async def _pending_future(b: Base):
    await b.txn(b.checking, "100", date(2026, 11, 25), status="pending")


async def _pending_overdue(b: Base):
    await b.txn(b.checking, "50", date(2026, 11, 10), status="pending")


async def _future_posted_installment(b: Base):
    await b.txn(b.checking, "80", date(2026, 12, 5))


async def _recurring(b: Base):
    await b.rule(b.checking, "30", date(2026, 11, 28))


async def _recurring_materialized(b: Base):
    rule = await b.rule(b.checking, "30", date(2026, 11, 28))
    row = await b.txn(b.checking, "30", date(2026, 11, 28), source="recurring")
    row.recurring_transaction_id = rule.id
    await b.session.commit()


async def _recurring_overdue(b: Base):
    await b.rule(b.checking, "30", date(2026, 11, 15), auto_generate=False)


async def _recurring_due_today(b: Base):
    await b.rule(b.checking, "30", date(2026, 11, 20), auto_generate=False)


async def _transfer_future(b: Base):
    await b.transfer(b.checking, b.savings, "200", date(2026, 12, 3), status="pending")


async def _transfer_past(b: Base):
    await b.transfer(b.checking, b.savings, "300", date(2026, 11, 5))


async def _recurring_transfer_like(b: Base):
    investments = await b.category("Investments", treat_as_transfer=True)
    await b.rule(b.checking, "500", date(2026, 11, 25), cat=investments)


async def _ignored_rule(b: Base):
    ignored = await b.category("Ignored", is_ignored=True)
    await b.rule(b.checking, "70", date(2026, 11, 26), cat=ignored)


async def _closed_account_rule(b: Base):
    closed = await data.account(b.session, b.user, b.ws, "Old", is_closed=True)
    await b.rule(closed, "40", date(2026, 11, 26))


async def _investment_account_rule(b: Base):
    broker = await data.account(b.session, b.user, b.ws, "Broker", acct_type="investment")
    await b.rule(broker, "40", date(2026, 11, 26), txn_type="credit")


async def _excluded_from_pnl_past(b: Base):
    row = await b.txn(b.checking, "60", date(2026, 11, 5))
    row.exclude_from_pnl = True
    await b.session.commit()


async def _card_purchase_and_installment(b: Base):
    card = await data.account(
        b.session, b.user, b.ws, "Card", acct_type="credit_card", statement_close_day=1, payment_due_day=10,
    )
    await b.txn(card, "120", date(2026, 11, 18), effective_date=date(2026, 12, 10))
    await b.txn(card, "70", date(2026, 11, 25), status="pending", effective_date=date(2026, 12, 10))
    await b.txn(card, "120", date(2026, 12, 18), effective_date=date(2027, 1, 10))


async def _card_rule(b: Base):
    """A monthly card purchase from a schedule: due on the bill after it in accrual mode."""
    card = await data.account(
        b.session, b.user, b.ws, "Card", acct_type="credit_card", statement_close_day=1, payment_due_day=10,
    )
    await b.rule(card, "60", date(2026, 11, 28))


async def _invoice_claim(b: Base):
    await b.invoice("400", date(2026, 11, 27))


async def _foreign_pending(b: Base):
    usd = await data.account(b.session, b.user, b.ws, "USD", currency="USD")
    await data.usd_rate(b.session, "BRL", "5")
    await b.txn(usd, "100", OPENED, "credit", source="opening_balance", amount_primary="500")
    await b.txn(usd, "10", date(2026, 11, 25), status="pending", amount_primary="50")


async def _foreign_rate_moved(b: Base):
    """#20: the rate moves from 5.00 to 6.00 today; past days at their own rate, the future at today's."""
    usd = await data.account(b.session, b.user, b.ws, "USD", currency="USD")
    await data.usd_rate(b.session, "BRL", "5", when=OPENED)
    await data.usd_rate(b.session, "BRL", "6", when=data.TODAY)
    await b.txn(usd, "100", OPENED, "credit", source="opening_balance", amount_primary="500")
    await b.txn(usd, "10", date(2026, 11, 25), status="pending", amount_primary="50")


async def _connected_bank(b: Base):
    from app.models.bank_connection import BankConnection

    conn = await data.add(b.session, BankConnection(
        id=uuid.uuid4(), user_id=b.user.id, workspace_id=b.ws.id, provider="test", external_id="synthetic",
        institution_name="Synthetic Bank", credentials={}, status="active",
        created_at=datetime.now(timezone.utc),
    ))
    bank = await data.account(b.session, b.user, b.ws, "Bank", connection_id=conn.id)
    bank.balance = Decimal("300")  # the provider's figure
    await b.session.commit()
    return bank


async def _connected_pending(b: Base):
    # The provider's 300.00 holds its own pending row below (and, #39, the bank's row for the placeholder).
    bank = await _connected_bank(b)
    await b.txn(bank, "15", date(2026, 11, 18), status="pending")
    await b.txn(bank, "25", date(2026, 11, 18), status="pending", source="recurring")


async def _pending_overdue_and_today(b: Base):
    await b.txn(b.checking, "50", date(2026, 11, 10), status="pending")
    await b.txn(b.checking, "20", date(2026, 11, 20), status="pending")


async def _pending_overdue_reported_later(b: Base):
    """#85: a pending row dated before today, reported after it: in the walk from tomorrow, its bar in December."""
    row = await b.txn(b.checking, "100", date(2026, 11, 10), status="pending")
    row.reporting_date_override = date(2026, 12, 5)
    await b.session.commit()


async def _month_edges(b: Base):
    """Items on the last day of a month and the first of the next: each lands in its own month."""
    await b.rule(b.checking, "20", date(2026, 11, 30))
    await b.rule(b.checking, "10", date(2026, 12, 1))
    await b.txn(b.checking, "5", date(2026, 11, 30), status="pending")
    await b.txn(b.checking, "7", date(2026, 12, 1), status="pending")


async def _bill_date_and_override(b: Base):
    """Rows whose reporting date is after their own date: they still move the balance on their own date."""
    card = await data.account(
        b.session, b.user, b.ws, "Card", acct_type="credit_card", statement_close_day=1, payment_due_day=10,
    )
    billed = await b.txn(card, "70", date(2026, 11, 25), status="pending")
    billed.effective_bill_date = date(2026, 12, 10)
    reported = await b.txn(b.checking, "100", date(2026, 11, 26), status="pending")
    reported.reporting_date_override = date(2027, 1, 5)
    await b.session.commit()


async def _transfer_schedule(b: Base):
    """A monthly transfer schedule (F-004): two legs, one on each account."""
    await b.rule(b.checking, "200", date(2026, 11, 27), destination_account_id=b.savings.id)


async def _transfer_schedule_overdue(b: Base):
    await b.rule(b.checking, "200", date(2026, 11, 15), destination_account_id=b.savings.id, auto_generate=False)


async def _transfer_schedule_materialized(b: Base):
    rule = await b.rule(b.checking, "200", date(2026, 11, 27), destination_account_id=b.savings.id)
    out_leg, in_leg = await b.transfer(b.checking, b.savings, "200", date(2026, 11, 27), status="pending")
    out_leg.recurring_transaction_id = in_leg.recurring_transaction_id = rule.id
    await b.session.commit()


async def _ledger(b: Base, rule, when, state, transaction_id=None):
    from app.fork.models import RecurringOccurrence

    await data.add(b.session, RecurringOccurrence(
        workspace_id=b.ws.id, recurring_transaction_id=rule.id, occurrence_date=when, state=state,
        transaction_id=transaction_id,
    ))


async def _recurring_skipped(b: Base):
    """F-005: December's occurrence skipped."""
    rule = await b.rule(b.checking, "30", date(2026, 11, 28))
    await _ledger(b, rule, date(2026, 12, 28), "skipped")


async def _recurring_edited(b: Base):
    """F-005: December's occurrence recorded ahead with its own amount and date."""
    rule = await b.rule(b.checking, "30", date(2026, 11, 28))
    row = await b.txn(b.checking, "45", date(2026, 12, 29), status="pending", source="recurring")
    row.recurring_transaction_id = rule.id
    await _ledger(b, rule, date(2026, 12, 28), "overridden", row.id)


async def _recurring_split(b: Base):
    """F-005: changed from December on: the first part ends the day before, its successor carries on."""
    first = await b.rule(b.checking, "30", date(2026, 11, 28), end_date=date(2026, 11, 30))
    await b.rule(b.checking, "45", date(2026, 12, 28), predecessor_id=first.id)


async def _recurring_deleted(b: Base):
    """F-005: deleted (recoverable): nothing projected."""
    await b.rule(b.checking, "30", date(2026, 11, 28), is_active=False, active_before_delete=True,
                 deleted_at=datetime(2026, 11, 19, tzinfo=timezone.utc))


async def _transfer_schedule_skipped(b: Base):
    rule = await b.rule(b.checking, "200", date(2026, 11, 27), destination_account_id=b.savings.id)
    await _ledger(b, rule, date(2026, 12, 27), "skipped")


async def _overdue_skipped(b: Base):
    """#95: November's overdue occurrence skipped: only December's counts."""
    rule = await b.rule(b.checking, "30", date(2026, 11, 15), auto_generate=False)
    await _ledger(b, rule, date(2026, 11, 15), "skipped")


async def _overdue_recorded(b: Base):
    """#95: recorded on its date (a posted row linked to the schedule and the ledger): counted once, as that row."""
    rule = await b.rule(b.checking, "30", date(2026, 11, 15), auto_generate=False)
    row = await b.txn(b.checking, "30", date(2026, 11, 15), source="recurring")
    row.recurring_transaction_id = rule.id
    await _ledger(b, rule, date(2026, 11, 15), "generated", row.id)


async def _overdue_linked(b: Base):
    """#95: paid by a row typed by hand a day late and linked to the occurrence: counted once, on the row's date."""
    rule = await b.rule(b.checking, "30", date(2026, 11, 15), auto_generate=False)
    row = await b.txn(b.checking, "30", date(2026, 11, 16))
    await _ledger(b, rule, date(2026, 11, 15), "generated", row.id)


async def _overdue_since_last_month(b: Base):
    """#95: October's and November's occurrences both overdue: both count tomorrow."""
    await b.rule(b.checking, "30", date(2026, 10, 15), auto_generate=False)


async def _overdue_ignored(b: Base):
    """#95: an overdue occurrence in an ignored category counts nowhere, like the rule's later ones."""
    ignored = await b.category("Ignored", is_ignored=True)
    await b.rule(b.checking, "70", date(2026, 11, 15), cat=ignored, auto_generate=False)


async def _overdue_connected(b: Base):
    """#95: overdue on a connected account counts nowhere, as its overdue pending rows (#39): the provider's
    balance may hold the charge already. December's counts."""
    bank = await _connected_bank(b)
    await b.rule(bank, "30", date(2026, 11, 15), auto_generate=False)


async def _installment_payoff(b: Base, start: date, close_day: int, due_day: int, amount: str | None = None):
    """#27: a card purchase in 5 x 100.00 paid off at 2/5 today through the payoff's own code."""
    from app.fork import installment_payoff
    from tests.fork._delete_data import purchase

    card = await data.account(
        b.session, b.user, b.ws, "Card", acct_type="credit_card", statement_close_day=close_day,
        payment_due_day=due_day,
    )
    desk = (("100.00", "posted"),) + (("100.00", "pending"),) * 4
    rows = await purchase(b.session, b.user, b.ws, card, desk, description="Synthetic Desk", start=start)
    await installment_payoff.apply_payoff(
        b.session, b.ws.id, b.user.id, rows[1].id, paid_on=None,
        amount=Decimal(amount) if amount else None, transaction_ids=None,
    )


async def _installment_payoff_discount(b: Base):
    """Paid 350.00 instead of the 400.00 left."""
    await _installment_payoff(b, date(2026, 10, 25), close_day=1, due_day=10, amount="350")


async def _installment_payoff_closed_bill(b: Base):
    """Paid today while the bill holding parcel 1 is closed (15th) and not yet due (25th)."""
    await _installment_payoff(b, date(2026, 10, 28), close_day=15, due_day=25)


COMPONENTS = {
    "base": None,
    "pending_future": _pending_future,
    "pending_overdue": _pending_overdue,
    "future_posted_installment": _future_posted_installment,
    "recurring": _recurring,
    "recurring_materialized": _recurring_materialized,
    "recurring_overdue": _recurring_overdue,
    "recurring_due_today": _recurring_due_today,
    "transfer_future": _transfer_future,
    "transfer_past": _transfer_past,
    "recurring_transfer_like": _recurring_transfer_like,
    "ignored_rule": _ignored_rule,
    "closed_account_rule": _closed_account_rule,
    "investment_account_rule": _investment_account_rule,
    "excluded_from_pnl_past": _excluded_from_pnl_past,
    "card_purchase_and_installment": _card_purchase_and_installment,
    "card_rule": _card_rule,
    "invoice_claim": _invoice_claim,
    "foreign_pending": _foreign_pending,
    "foreign_rate_moved": _foreign_rate_moved,
    "connected_pending": _connected_pending,
    "pending_overdue_and_today": _pending_overdue_and_today,
    "pending_overdue_reported_later": _pending_overdue_reported_later,
    "month_edges": _month_edges,
    "bill_date_and_override": _bill_date_and_override,
    "transfer_schedule": _transfer_schedule,
    "transfer_schedule_overdue": _transfer_schedule_overdue,
    "transfer_schedule_materialized": _transfer_schedule_materialized,
    "recurring_skipped": _recurring_skipped,
    "recurring_edited": _recurring_edited,
    "recurring_split": _recurring_split,
    "recurring_deleted": _recurring_deleted,
    "transfer_schedule_skipped": _transfer_schedule_skipped,
    "overdue_skipped": _overdue_skipped,
    "overdue_recorded": _overdue_recorded,
    "overdue_linked": _overdue_linked,
    "overdue_since_last_month": _overdue_since_last_month,
    "overdue_ignored": _overdue_ignored,
    "overdue_connected": _overdue_connected,
    "installment_payoff_discount": _installment_payoff_discount,
    "installment_payoff_closed_bill": _installment_payoff_closed_bill,
}


async def build(session, user, ws, component: str) -> Base:
    base = await Base(session, user, ws).build()
    builder = COMPONENTS[component]
    if builder is not None:
        await builder(base)
    return base

