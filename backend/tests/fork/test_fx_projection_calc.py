"""#20: the exchange-rate rule's pure part and its rate loader. Synthetic rates and amounts only."""
from datetime import date
from decimal import Decimal

import pytest

from app.fork.fx_projection import DayRates, UsdRates, balances_in_primary, load_day_rates, native_walk
from tests.fork import _budget_data as data

SEP1, OCT10, OCT30, OCT31, NOV20 = date(2026, 9, 1), date(2026, 10, 10), date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 20)
BRL = UsdRates.of([(SEP1, Decimal("5.00")), (OCT10, Decimal("5.20")), (OCT31, Decimal("5.40")), (NOV20, Decimal("6.00"))])
EUR = UsdRates.of([(SEP1, Decimal("0.80")), (NOV20, Decimal("0.75"))])
RATES = DayRates("BRL", {"BRL": BRL, "EUR": EUR})


def test_rate_on_a_day_is_the_last_stored_on_or_before_it():
    assert BRL.on(date(2026, 10, 9)) == Decimal("5.00")
    assert BRL.on(OCT10) == Decimal("5.20")
    assert BRL.on(date(2026, 12, 31)) == Decimal("6.00")
    assert BRL.on(date(2026, 1, 1)) == Decimal("5.00")  # nothing earlier: the first one after
    assert UsdRates().on(NOV20) is None


def test_rates_cross_through_usd_and_keep_the_primary_one_to_one():
    assert RATES.rate("USD", OCT31) == Decimal("5.40")
    assert RATES.convert(Decimal("10"), "usd", NOV20) == Decimal("60.00")
    assert RATES.convert(Decimal("100"), "EUR", NOV20) == Decimal("800.00")  # 6.00 / 0.75
    assert RATES.convert(Decimal("100"), "EUR", OCT31) == Decimal("675.00")  # 5.40 / 0.80
    assert RATES.rate("BRL", OCT31) == Decimal("1")
    assert RATES.rate("JPY", OCT31) is None


def test_past_balances_at_each_days_rate_with_the_exchange_rate_change():
    """The worked example of #20: 1,500 BRL and 100 USD."""
    held = {"BRL": Decimal("1500"), "USD": Decimal("100")}
    points = balances_in_primary({OCT30: held, OCT31: held, NOV20: held}, RATES)
    assert [(p.balance, p.fx_change) for p in points] == [
        (Decimal("2020.00"), Decimal("0")),
        (Decimal("2040.00"), Decimal("20.00")),
        (Decimal("2100.00"), Decimal("60.00")),
    ]
    assert not any(p.fx_fallback for p in points)


def test_exchange_rate_change_counts_only_what_was_held_the_day_before():
    """Money that arrives on a day is converted at that day's rate: no exchange-rate change on it."""
    points = balances_in_primary(
        {date(2026, 10, 9): {"USD": Decimal("130")}, OCT10: {"USD": Decimal("100")}}, RATES
    )
    assert points[1].balance == Decimal("520.00")
    assert points[1].fx_change == Decimal("26.00")  # 130 x (5.20 - 5.00)


def test_currency_without_any_rate_counts_one_to_one_and_flags_it():
    point = balances_in_primary({OCT31: {"JPY": Decimal("1000"), "BRL": Decimal("5")}}, RATES)[0]
    assert point.balance == Decimal("1005.00") and point.fx_fallback


def test_native_walk_backward_from_the_end_balances():
    walk = native_walk(
        {"USD": Decimal("100"), "BRL": Decimal("1500")},
        {OCT10: {"USD": Decimal("-30")}},
        date(2026, 10, 9), OCT10,
    )
    assert walk[OCT10] == {"USD": Decimal("100"), "BRL": Decimal("1500")}
    assert walk[date(2026, 10, 9)] == {"USD": Decimal("130"), "BRL": Decimal("1500")}


@pytest.mark.asyncio
async def test_loader_reads_stored_rates_from_the_last_one_before_the_window(session, clean_db):
    for when, rate in ((SEP1, "5.00"), (OCT10, "5.20"), (OCT31, "5.40"), (NOV20, "6.00"), (date(2026, 12, 1), "6.50")):
        await data.usd_rate(session, "BRL", rate, when=when)
    await data.usd_rate(session, "EUR", "0.80", when=date(2026, 10, 15))
    await data.usd_rate(session, "GBP", "0.65", when=date(2026, 11, 1))
    rates = await load_day_rates(session, "BRL", ["usd", "EUR", "gbp"], date(2026, 10, 20), NOV20)
    assert rates.usd["BRL"].days == (OCT10, OCT31, NOV20)  # 1 Dec is past the window
    assert rates.rate("USD", date(2026, 10, 20)) == Decimal("5.20")
    assert rates.usd["EUR"].days == (date(2026, 10, 15),)
    assert rates.rate("EUR", date(2026, 10, 20)) == Decimal("6.5")
    assert rates.rate("GBP", date(2026, 10, 20)) == Decimal("5.20") / Decimal("0.65")  # nothing earlier: first after
