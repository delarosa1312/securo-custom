"""The F-003 estimator on one fixed synthetic dataset (issue #9). No database, no real data.

Window May to October 2026, today 2026-11-20. Spending per month: May 1,180; Jun 1,240;
Jul 1,210; Aug 6,400 (5,200 of it wedding catering); Sep 1,150; Oct 1,300.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.fork import discretionary_estimate as est

D = Decimal
TODAY = date(2026, 11, 20)
WINDOW = [date(2026, m, 1) for m in range(5, 11)]
MONTHLY = {5: "1180", 6: "1240", 7: "1210", 8: "1200", 9: "1150", 10: "1300"}


def _lines(catering_left_out=None):
    lines = [est.HistoryLine(date(2026, m, 10), D(v), False, "living") for m, v in MONTHLY.items()]
    lines.append(est.HistoryLine(date(2026, 8, 14), D("5200"), False, "events", "catering", catering_left_out))
    return lines


def _totals(lines):
    return [m.counted() for m in est.month_history(lines, WINDOW)]


@pytest.mark.parametrize(("method", "expected"), [
    ("mean", "2080.00"),
    ("median", "1225.00"),
    ("trimmed_mean", "1232.50"),
])
def test_methods_on_the_outlier_dataset(method, expected):
    assert est.estimate(method, _totals(_lines())) == D(expected)


def test_marked_transaction_leaves_the_mean():
    lines = _lines(catering_left_out="transaction")
    assert est.estimate("mean", _totals(lines)) == D("1213.33")
    assert est.estimate("median", _totals(lines)) == D("1205.00")  # (1,200 + 1,210) / 2
    aug = est.month_history(lines, WINDOW)[3]
    assert (aug.spending, aug.left_out_total, aug.counted()) == (D("6400"), D("5200"), D("1200"))


def test_fixed_and_budgets():
    assert est.estimate("fixed", _totals(_lines()), D("1300")) == D("1300.00")
    assert est.estimate("fixed", [], None) == D("0.00")
    assert est.estimate("budgets", _totals(_lines())) == D("0")


def test_median_odd_count_and_trim_edges():
    assert est.estimate("median", [D(3), D(1), D(2)]) == D("2.00")
    # Under five months nothing is trimmed: the trimmed mean is the mean.
    assert est.estimate("trimmed_mean", [D(1), D(2), D(3), D(100)]) == D("26.50")
    # Ten months drop two each side.
    ten = [D(v) for v in (1, 2, 10, 10, 10, 10, 10, 10, 50, 90)]
    assert est.estimate("trimmed_mean", ten) == D("10.00")
    assert est.estimate("median", []) == D("0")


def test_unknown_method_refused():
    with pytest.raises(ValueError):
        est.estimate("securo", [D(1)])


def test_window_shorter_and_longer_than_history():
    assert est.window_months(TODAY, 6, date(2026, 1, 3)) == WINDOW
    # Two complete months of history: two months, not six with zeros.
    assert est.window_months(TODAY, 6, date(2026, 9, 28)) == [date(2026, 9, 1), date(2026, 10, 1)]
    # History only in the current month: no complete month yet.
    assert est.window_months(TODAY, 6, date(2026, 11, 2)) == []
    assert est.window_months(TODAY, 6, None) == []
    # Across a year boundary.
    assert est.window_months(date(2027, 2, 1), 3, date(2020, 1, 1)) == [
        date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1),
    ]


def test_month_with_no_spending_counts_as_zero():
    lines = [est.HistoryLine(date(2026, m, 5), D("100"), False, "x") for m in (5, 6, 8, 9, 10)]
    assert _totals(lines) == [D(100), D(100), D(0), D(100), D(100), D(100)]


def test_refund_nets_in_its_category_and_month_only():
    lines = [
        est.HistoryLine(date(2026, 10, 3), D("1050"), False, "living"),
        est.HistoryLine(date(2026, 10, 4), D("250"), False, "electronics"),
        est.HistoryLine(date(2026, 10, 20), D("250"), True, "electronics"),
        # Salary in its own category: nothing to net against.
        est.HistoryLine(date(2026, 10, 5), D("4000"), True, "salary"),
        # A credit with no category never nets (it could be income).
        est.HistoryLine(date(2026, 10, 6), D("90"), True, None),
        est.HistoryLine(date(2026, 10, 7), D("30"), False, None),
    ]
    [october] = est.month_history(lines, [date(2026, 10, 1)])
    assert october.counted() == D("1080")
    assert october.refunds == D("250")
    assert october.spending == D("1330")


def test_refund_larger_than_spending_floors_at_zero_and_never_reaches_back():
    lines = [
        est.HistoryLine(date(2026, 9, 4), D("250"), False, "electronics"),
        est.HistoryLine(date(2026, 10, 2), D("100"), False, "electronics"),
        est.HistoryLine(date(2026, 10, 20), D("250"), True, "electronics"),
    ]
    sep, oct_ = est.month_history(lines, [date(2026, 9, 1), date(2026, 10, 1)])
    assert (sep.counted(), oct_.counted(), oct_.refunds) == (D("250"), D("0"), D("100"))


def test_left_out_credit_and_category_are_ignored():
    lines = [
        est.HistoryLine(date(2026, 10, 4), D("900"), False, "electronics", "laptop", "transaction"),
        est.HistoryLine(date(2026, 10, 9), D("900"), True, "reimbursements"),
        est.HistoryLine(date(2026, 10, 10), D("300"), False, "travel", None, "category"),
        est.HistoryLine(date(2026, 10, 11), D("120"), True, "travel", None, "category"),
        est.HistoryLine(date(2026, 10, 12), D("500"), False, "living"),
    ]
    [october] = est.month_history(lines, [date(2026, 10, 1)])
    assert october.counted() == D("500")
    assert october.left_out == {"transaction": D("900"), "category": D("300")}


def test_plan_spreads_future_months_and_what_is_left_of_this_one():
    current = [est.HistoryLine(date(2026, 11, 3), D("900"), False, "living")]
    plan = est.plan_estimate(
        "median", _lines(), WINDOW, TODAY, date(2026, 12, 31), current_month_lines=current,
    )
    nov, dec = plan.months
    assert (nov.estimate, nov.spent_so_far, nov.forecast, len(nov.days)) == (D("1225.00"), D("900.00"), D("325.00"), 10)
    assert plan.daily[date(2026, 11, 21)] == D("32.50")
    assert dec.forecast == D("1225.00") and len(dec.days) == 31
    # 122,500 cents over 31 days: 3,951 each and 19 leftover cents on the first days.
    assert plan.daily[date(2026, 12, 1)] == D("39.52")
    assert plan.daily[date(2026, 12, 31)] == D("39.51")
    assert sum(plan.daily.values()) == plan.total == D("1550.00")


def test_plan_current_month_already_over_the_estimate():
    current = [est.HistoryLine(date(2026, 11, 3), D("1400"), False, "living")]
    plan = est.plan_estimate("median", _lines(), WINDOW, TODAY, date(2026, 11, 30), current_month_lines=current)
    assert plan.months[0].forecast == D("0") and plan.daily == {}


def test_plan_horizon_ending_inside_a_month_takes_its_share():
    plan = est.plan_estimate("fixed", [], [], TODAY, date(2027, 1, 10), fixed_amount=D("310"))
    jan = plan.months[-1]
    assert (len(jan.days), jan.forecast) == (10, D("100.00"))
    # Current month and horizon both short: 10 days left, horizon covers 4.
    short = est.plan_estimate("fixed", [], [], TODAY, date(2026, 11, 24), fixed_amount=D("300"))
    assert short.months[0].forecast == D("120.00")


def test_plan_leap_february():
    plan = est.plan_estimate("fixed", [], [], date(2028, 1, 31), date(2028, 2, 29), fixed_amount=D("290"))
    feb = plan.months[-1]
    assert (len(feb.days), plan.daily[date(2028, 2, 29)]) == (29, D("10.00"))


def test_plan_budgeted_categories_leave_the_months_they_are_budgeted():
    lines = []
    for m in range(5, 11):
        lines.append(est.HistoryLine(date(2026, m, 3), D("600"), False, "groceries"))
        lines.append(est.HistoryLine(date(2026, m, 4), D("480"), False, "living"))
    plan = est.plan_estimate(
        "median", lines, WINDOW, date(2026, 11, 30), date(2027, 1, 31),
        budgeted={date(2026, 12, 1): {"groceries"}},
    )
    dec, jan = plan.months[1], plan.months[2]
    assert (dec.estimate, dec.budgeted_left_out) == (D("480.00"), ("groceries",))
    assert (jan.estimate, jan.budgeted_left_out) == (D("1080.00"), ())


def test_plan_refuses_securo():
    with pytest.raises(ValueError):
        est.plan_estimate("securo", [], [], TODAY, TODAY)
