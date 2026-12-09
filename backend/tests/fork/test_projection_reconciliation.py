"""F-006: every projection view gives the same balance for the same day (issue #8). Synthetic data only.

One base (checking 1,000.00, savings 500.00) plus one component at a time;
each view is read at the same seven dates with all accounts and with checking only.
A component lists the balance moves it should cause; a view may leave one out
only where `docs/fork/PROJECTIONS.md` says so (``LEFT_OUT``).
"""
from __future__ import annotations

from datetime import date
from typing import Optional
from decimal import Decimal

import pytest

from app.services import admin_service
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata
from tests.fork import _projection_views as views

D = date
DATES = (
    D(2026, 10, 31), D(2026, 11, 10), D(2026, 11, 20), D(2026, 11, 25), D(2026, 11, 30), D(2026, 12, 1),
    D(2026, 12, 31),
)
BASE = {"all": Decimal("1500.00"), "checking": Decimal("1000.00")}

# component -> [(date, amount, account)]; "checking" moves show in both scopes, anything else only in "all".
MOVES: dict[str, list[tuple[date, str, str]]] = {
    "base": [],
    "pending_future": [(D(2026, 11, 25), "-100", "checking")],
    "future_posted_installment": [(D(2026, 12, 5), "-80", "checking")],
    "recurring": [(D(2026, 11, 28), "-30", "checking"), (D(2026, 12, 28), "-30", "checking")],
    "recurring_materialized": [(D(2026, 11, 28), "-30", "checking"), (D(2026, 12, 28), "-30", "checking")],
    # Q12: an occurrence dated today or earlier counts only once it is a row; the next one counts on its date.
    # #95 (Q52): an occurrence dated today or earlier that is not a row counts tomorrow.
    "recurring_overdue": [(D(2026, 11, 21), "-30", "checking"), (D(2026, 12, 15), "-30", "checking")],
    "recurring_due_today": [(D(2026, 11, 21), "-30", "checking"), (D(2026, 12, 20), "-30", "checking")],
    "transfer_future": [(D(2026, 12, 3), "-200", "checking"), (D(2026, 12, 3), "200", "savings")],
    "transfer_past": [(D(2026, 11, 5), "-300", "checking"), (D(2026, 11, 5), "300", "savings")],
    "recurring_transfer_like": [(D(2026, 11, 25), "-500", "checking"), (D(2026, 12, 25), "-500", "checking")],
    "ignored_rule": [],
    "closed_account_rule": [],
    "investment_account_rule": [(D(2026, 11, 26), "40", "broker"), (D(2026, 12, 26), "40", "broker")],
    "excluded_from_pnl_past": [(D(2026, 11, 5), "-60", "checking")],
    "card_purchase_and_installment": [
        (D(2026, 11, 18), "-120", "card"), (D(2026, 11, 25), "-70", "card"), (D(2026, 12, 18), "-120", "card"),
    ],
    "card_rule": [(D(2026, 11, 28), "-60", "card"), (D(2026, 12, 28), "-60", "card")],
    "invoice_claim": [(D(2026, 11, 27), "400", "claim")],
    "foreign_pending": [(D(2026, 9, 1), "500", "usd"), (D(2026, 11, 25), "-50", "usd")],
    # #20: 100 USD held when the rate moves to 6.00 today; the pending 10 USD moves at today's rate.
    "foreign_rate_moved": [(D(2026, 9, 1), "500", "usd"), (D(2026, 11, 20), "100", "usd"), (D(2026, 11, 25), "-60", "usd")],
    # Not in the balance yet: counted from tomorrow, the first projected day.
    "pending_overdue_and_today": [(D(2026, 11, 21), "-50", "checking"), (D(2026, 11, 21), "-20", "checking")],
    # #85: dated before today, reported after it; only the accrual chart (reporting dates) moves it in December.
    "pending_overdue_reported_later": [(D(2026, 11, 21), "-100", "checking")],
    # The provider's 300 holds its own pending 15; our recurring placeholder of 25, dated before today, moves no
    # projection either (#39: the bank's own row for it is usually in that figure).
    "connected_pending": [(D(2026, 9, 1), "300", "bank")],
    "month_edges": [
        (D(2026, 11, 30), "-20", "checking"), (D(2026, 11, 30), "-5", "checking"),
        (D(2026, 12, 1), "-10", "checking"), (D(2026, 12, 1), "-7", "checking"), (D(2026, 12, 30), "-20", "checking"),
    ],
    # Billed or reported after their own date (a manual bill date, a reporting override): balances move on the date.
    "bill_date_and_override": [(D(2026, 11, 25), "-70", "card"), (D(2026, 11, 26), "-100", "checking")],
    # F-004 transfer schedules: each leg on its own account; overdue and materialized like any rule.
    "transfer_schedule": [
        (D(2026, 11, 27), "-200", "checking"), (D(2026, 11, 27), "200", "savings"),
        (D(2026, 12, 27), "-200", "checking"), (D(2026, 12, 27), "200", "savings"),
    ],
    "transfer_schedule_overdue": [
        (D(2026, 11, 21), "-200", "checking"), (D(2026, 11, 21), "200", "savings"),
        (D(2026, 12, 15), "-200", "checking"), (D(2026, 12, 15), "200", "savings"),
    ],
    "transfer_schedule_materialized": [
        (D(2026, 11, 27), "-200", "checking"), (D(2026, 11, 27), "200", "savings"),
        (D(2026, 12, 27), "-200", "checking"), (D(2026, 12, 27), "200", "savings"),
    ],
    # F-005: a skipped occurrence moves nothing; an edited one moves its own amount on its own date; a split
    # series counts each part on its own dates; a deleted one counts nowhere.
    "recurring_skipped": [(D(2026, 11, 28), "-30", "checking")],
    "recurring_edited": [(D(2026, 11, 28), "-30", "checking"), (D(2026, 12, 29), "-45", "checking")],
    "recurring_split": [(D(2026, 11, 28), "-30", "checking"), (D(2026, 12, 28), "-45", "checking")],
    "recurring_deleted": [],
    "transfer_schedule_skipped": [(D(2026, 11, 27), "-200", "checking"), (D(2026, 11, 27), "200", "savings")],
    # #95 (Q52): Skip, Record and Link take an overdue occurrence out; two overdue ones both count tomorrow.
    "overdue_skipped": [(D(2026, 12, 15), "-30", "checking")],
    "overdue_recorded": [(D(2026, 11, 15), "-30", "checking"), (D(2026, 12, 15), "-30", "checking")],
    "overdue_linked": [(D(2026, 11, 16), "-30", "checking"), (D(2026, 12, 15), "-30", "checking")],
    "overdue_since_last_month": [(D(2026, 11, 21), "-60", "checking"), (D(2026, 12, 15), "-30", "checking")],
    "overdue_ignored": [],
    "overdue_connected": [(D(2026, 9, 1), "300", "bank"), (D(2026, 12, 15), "-30", "bank")],
    # #27: parcel 1 on its date, the payoff on the day paid; the parcels removed move nothing.
    "installment_payoff_discount": [(D(2026, 10, 25), "-100", "card"), (D(2026, 11, 20), "-350", "card")],
    "installment_payoff_closed_bill": [(D(2026, 10, 28), "-100", "card"), (D(2026, 11, 20), "-400", "card")],
}

# Moves a view leaves out by design (docs/fork/PROJECTIONS.md), keyed by (component, view).
LEFT_OUT = {
    # Liquid accounts only: an investment account is not money to spend.
    ("investment_account_rule", "predictive"): {"broker"},
    # A claim has no account until it is paid.
    ("invoice_claim", "predictive"): {"claim"},
}
# A connected account's past days depend on what its provider figure holds, which each view guesses
# differently (docs/fork/PROJECTIONS.md, known differences): compared from tomorrow on.
FROM_TOMORROW = {"connected_pending", "overdue_connected"}

# Card debt already owed is not due today: the predictive forecast starts without it.
PREDICTIVE_SKIPS_PAST = {"card"}


# In accrual mode the dashboard chart is a reporting-date view (upstream #1930, D-018): a row moves on its
# reporting override, else its bill date, else its card's due date, and so does a schedule's card purchase;
# transfers and card payments stay on their own date (docs/fork/PROJECTIONS.md).
CHART_ACCRUAL_MOVES = {
    "pending_overdue_reported_later": [(D(2026, 12, 5), "-100", "checking")],
    "card_purchase_and_installment": [
        (D(2026, 12, 10), "-120", "card"), (D(2026, 12, 10), "-70", "card"), (D(2027, 1, 10), "-120", "card"),
    ],
    "bill_date_and_override": [(D(2026, 12, 10), "-70", "card"), (D(2027, 1, 5), "-100", "checking")],
    "card_rule": [(D(2026, 12, 10), "-60", "card"), (D(2027, 1, 10), "-60", "card")],
    # #27: the payoff joins the open bill (closing Dec 1 or Dec 15), so it is due on that bill's date.
    "installment_payoff_discount": [(D(2026, 11, 10), "-100", "card"), (D(2026, 12, 10), "-350", "card")],
    "installment_payoff_closed_bill": [(D(2026, 11, 25), "-100", "card"), (D(2026, 12, 25), "-400", "card")],
}


def expected(component: str, scope: str, view: str, on: date, mode: str = "cash") -> Decimal:
    today = data.TODAY
    total = BASE[scope]
    left_out = LEFT_OUT.get((component, view), set())
    moves = MOVES[component]
    if mode == "accrual" and view == "balance_history" and component in CHART_ACCRUAL_MOVES:
        moves = CHART_ACCRUAL_MOVES[component]
    for when, amount, account in moves:
        if when > on or account in left_out:
            continue
        if scope == "checking" and account != "checking":
            continue
        if view == "predictive" and account in PREDICTIVE_SKIPS_PAST and when <= today:
            continue
        total += Decimal(amount)
    return total


# The Cash Flow is a bill-date cash view: a row with a bill date (every card row in accrual mode, a manual bill
# date in either mode) leaves on that date (docs/fork/PROJECTIONS.md). Only that view is skipped for those rows.
CASH_FLOW_BILL_DATE = {("bill_date_and_override", "cash"), ("bill_date_and_override", "accrual"),
                       ("card_purchase_and_installment", "accrual"), ("installment_payoff_discount", "accrual"),
                       ("installment_payoff_closed_bill", "accrual")}
ACCRUAL_CASES = list(MOVES)


# CI hands a whole test file to one worker (`--dist loadfile`), so this sweep is cut into part files
# (`test_projection_reconciliation_part<n>.py`), each running a slice of the components (D-052).
PARTS = 4


def sweep(part: int, parts: int):
    """The two component sweeps over slice `part` (1-based) of `parts`."""
    cases = list(MOVES)[part - 1 :: parts]
    accrual = [c for c in ACCRUAL_CASES if c in cases]

    @pytest.mark.parametrize("component", cases)
    @pytest.mark.parametrize("scope", ["all", "checking"])
    @pytest.mark.asyncio
    async def test_views_reconcile(session, test_user, test_workspace, monkeypatch, component, scope):
        await _reconcile(session, test_user, test_workspace, monkeypatch, component, scope)

    @pytest.mark.parametrize("component", accrual)
    @pytest.mark.asyncio
    async def test_views_reconcile_in_accrual_mode(session, test_user, test_workspace, monkeypatch, component):
        await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
        await _reconcile(session, test_user, test_workspace, monkeypatch, component, "all", mode="accrual")

    return test_views_reconcile, test_views_reconcile_in_accrual_mode


test_views_reconcile, test_views_reconcile_in_accrual_mode = sweep(1, PARTS)


async def _reconcile(session, test_user, test_workspace, monkeypatch, component, scope, mode="cash"):
    data.pin_today(monkeypatch)
    base = await pdata.build(session, test_user, test_workspace, component)
    account_ids = None if scope == "all" else [base.checking.id]
    wrong = []
    for on in DATES:
        if component in FROM_TOMORROW and on <= data.TODAY:
            continue
        got = await views.read_all(session, test_workspace, test_user, on, account_ids)
        for view, value in got.items():
            if value is None or (view == "cash_flow" and (component, mode) in CASH_FLOW_BILL_DATE):
                continue
            want = expected(component, scope, view, on, mode)
            if value != want:
                wrong.append(f"{on} {view}: {value} != {want}")
    assert not wrong, "\n".join(wrong)


# #85: the Cash Flow summary adds up. Left out by design (docs/fork/PROJECTIONS.md): transfers and
# transfer-like rules move the balance with no income or expense figure; a reporting override after the
# horizon moves the balance inside it while its bar is reported outside.
SUMMARY_LEFT_OUT = {
    "bill_date_and_override", "transfer_future", "recurring_transfer_like", "transfer_schedule", "transfer_schedule_overdue",
    "transfer_schedule_materialized", "transfer_schedule_skipped",
}


def _summary_adds_up(summary) -> Optional[str]:
    f = {b.key: Decimal(str(b.value)) for b in summary.breakdowns}
    parts = (
        f["startingBalance"] + f["projectedIncome"] - f["projectedExpenses"]
        + f.get("overdueIncome", Decimal("0")) - f.get("overdueExpenses", Decimal("0"))
        + f.get("overdueScheduledIncome", Decimal("0")) - f.get("overdueScheduledExpenses", Decimal("0"))  # #95
    )
    return None if parts == f["endingBalance"] else f"{f} adds up to {parts}"


@pytest.mark.parametrize("component", [c for c in MOVES if c not in SUMMARY_LEFT_OUT])
@pytest.mark.parametrize(("scope", "mode"), [("all", "cash"), ("checking", "cash"), ("all", "accrual")])
@pytest.mark.asyncio
async def test_cash_flow_summary_adds_up(session, test_user, test_workspace, monkeypatch, component, scope, mode):
    from app.services import report_service

    if mode == "accrual":
        await admin_service.set_app_setting(session, "credit_card_accounting_mode", "accrual")
    data.pin_today(monkeypatch)
    base = await pdata.build(session, test_user, test_workspace, component)
    account_ids = None if scope == "all" else [base.checking.id]
    wrong = []
    for interval in ("daily", "weekly", "monthly"):
        report = await report_service.get_cash_flow_report(
            session, test_workspace.id, test_user.id, months=1, interval=interval, currency="BRL",
            account_ids=account_ids,
        )
        problem = _summary_adds_up(report.summary)
        if problem:
            wrong.append(f"{interval}: {problem}")
    assert not wrong, "\n".join(wrong)
