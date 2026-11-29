"""One exchange-rate rule for every projection (issue #20, D-019; `docs/fork/PROJECTIONS.md`).

- A posted row keeps the conversion saved with it; one saved without a conversion reads at its own date.
- A balance on a past day is converted at that day's rate (the stored rate on or before it).
- Today's balance and everything after today (pending and future rows, recurring occurrences, transfer legs,
  claims) are converted at today's rate, from the item's own amount.

The pure part works on stored USD rates, as `fx_rate_service._resolve_rate` crosses them; the loaders read
stored rates only (no provider call per past day), like `viewer_currency`.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable, Mapping, Optional

CENT = Decimal("0.01")
USD = "USD"


def code(currency: Optional[str]) -> str:
    return (currency or "").strip().upper()


@dataclass(frozen=True)
class UsdRates:
    """The stored USD -> currency rates of one currency, by date."""

    days: tuple[date, ...] = ()
    rates: tuple[Decimal, ...] = ()

    @classmethod
    def of(cls, points: Iterable[tuple[date, Decimal]]) -> "UsdRates":
        ordered = sorted(points)
        return cls(tuple(d for d, _ in ordered), tuple(Decimal(str(r)) for _, r in ordered))

    def on(self, day: date) -> Optional[Decimal]:
        """The rate on or before ``day``, else the first one after it (`_get_closest_rate`'s order)."""
        if not self.days:
            return None
        index = bisect.bisect_right(self.days, day)
        return self.rates[index - 1] if index else self.rates[0]


@dataclass
class DayRates:
    """Rates into ``primary`` for any day, from stored USD rates loaded once."""

    primary: str
    usd: Mapping[str, UsdRates] = field(default_factory=dict)

    def rate(self, currency: str, day: date) -> Optional[Decimal]:
        source, target = code(currency), code(self.primary)
        if source == target:
            return Decimal("1")
        usd_to_source = Decimal("1") if source == USD else self.usd.get(source, UsdRates()).on(day)
        usd_to_target = Decimal("1") if target == USD else self.usd.get(target, UsdRates()).on(day)
        if usd_to_source is None or usd_to_target is None or usd_to_source == 0:
            return None
        return usd_to_target / usd_to_source

    def convert(self, amount: Decimal, currency: str, day: date) -> Optional[Decimal]:
        rate = self.rate(currency, day)
        return None if rate is None else (Decimal(str(amount)) * rate).quantize(CENT)


@dataclass(frozen=True)
class BalancePoint:
    day: date
    balance: Decimal
    fx_change: Decimal
    fx_fallback: bool


def balances_in_primary(
    native_by_day: Mapping[date, Mapping[str, Decimal]], rates: DayRates
) -> list[BalancePoint]:
    """Each day's balances (per currency, native) in the primary currency at that day's rate.

    ``fx_change`` is what the holdings carried into a day gained or lost because the rate moved since the day
    before: the part of the line's move that no flow explains. A currency without any rate counts 1:1 and
    sets ``fx_fallback`` (the card's `fx_fallback` rule).
    """
    points: list[BalancePoint] = []
    previous_day: Optional[date] = None
    previous: Mapping[str, Decimal] = {}
    for day in sorted(native_by_day):
        native = native_by_day[day]
        total, fallback = Decimal("0"), False
        for currency, amount in native.items():
            converted = rates.convert(amount, currency, day)
            if converted is None:
                fallback, converted = True, Decimal(str(amount)).quantize(CENT)
            total += converted
        change = Decimal("0")
        if previous_day is not None:
            for currency, amount in previous.items():
                before = rates.rate(currency, previous_day)
                now = rates.rate(currency, day)
                if before is not None and now is not None and before != now:
                    change += (Decimal(str(amount)) * now).quantize(CENT) - (Decimal(str(amount)) * before).quantize(CENT)
        points.append(BalancePoint(day, total, change, fallback))
        previous_day, previous = day, native
    return points


def native_walk(
    end_balances: Mapping[str, Decimal], flows: Mapping[date, Mapping[str, Decimal]], start: date, end: date
) -> dict[date, dict[str, Decimal]]:
    """Native balances per currency for every day of ``[start, end]``, walked back from the balances at ``end``.

    ``flows[d][currency]`` is the signed native movement on ``d`` (in each account's currency).
    """
    walk: dict[date, dict[str, Decimal]] = {}
    current = {c: Decimal(str(v)) for c, v in end_balances.items()}
    day = end
    while day >= start:
        walk[day] = dict(current)
        for currency, amount in flows.get(day, {}).items():
            current[currency] = current.get(currency, Decimal("0")) - Decimal(str(amount))
        day -= timedelta(days=1)
    return walk


async def load_day_rates(session, primary: str, currencies: Iterable[str], start: date, end: date) -> DayRates:
    """Stored USD rates for ``currencies`` and ``primary`` from the last one on or before ``start`` to ``end``.

    With nothing stored on or before ``start``, the first rate after it is kept (it answers every earlier day).
    """
    from sqlalchemy import func, select

    from app.models.fx_rate import FxRate

    wanted = {code(c) for c in currencies} | {code(primary)}
    wanted.discard(USD)
    usd: dict[str, UsdRates] = {}
    for currency in sorted(wanted):
        pair = (FxRate.base_currency == USD, FxRate.quote_currency == currency)
        floor = await session.scalar(select(func.max(FxRate.date)).where(*pair, FxRate.date <= start))
        if floor is None:
            floor = await session.scalar(select(func.min(FxRate.date)).where(*pair))
        if floor is None:
            continue
        rows = await session.execute(
            select(FxRate.date, FxRate.rate).where(*pair, FxRate.date >= floor, FxRate.date <= max(end, floor))
        )
        usd[currency] = UsdRates.of(rows.all())
    return DayRates(code(primary), usd)


class TodayRates:
    """Today's rate per currency pair, resolved once per read: every future item of one response uses the same
    rate as today's balance (`fx_rate_service.get_rate`, 1:1 fallback for live reads)."""

    def __init__(self, session, primary: str) -> None:
        self._session = session
        self.primary = primary
        self._rates: dict[str, Decimal] = {}

    async def rate(self, currency: str) -> Decimal:
        key = code(currency)
        if key == code(self.primary):
            return Decimal("1")
        if key not in self._rates:
            from app.services.fx_rate_service import get_rate

            self._rates[key] = await get_rate(self._session, key, self.primary)
        return self._rates[key]

    async def convert(self, amount, currency: str) -> Decimal:
        amount = Decimal(str(amount))
        if code(currency) == code(self.primary):
            return amount
        return (amount * await self.rate(currency)).quantize(CENT)
