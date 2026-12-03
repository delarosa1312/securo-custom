"""Predictive forecast: explicit commitments versus patterns inferred from history (#84, D-029).

- An installment purchase ends: a pattern detected from its parcels projects only the parcels it has left, never
  a bill after the last one. Upstream's detector and burn are unchanged.
- ``include_detected`` false leaves detected patterns out; ``explain`` returns each event's source, totals per
  source and the overdue unrecorded occurrences on the accounts it follows (counted tomorrow as `overdue_schedule`, #95). Neither changes a number the default response gives.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import installment_forecast_total, installment_markers
from app.models.transaction import Transaction

SCHEDULE = "schedule"
TRANSFER_SCHEDULE = "transfer_schedule"
INSTALLMENT = "installment"
PENDING_ROW = "pending_row"
OVERDUE_ROW = "overdue_row"
OVERDUE_SCHEDULE = "overdue_schedule"
FUTURE_ROW = "future_row"
DETECTED = "detected"
DETECTED_LATE = "detected_late"
DETECTED_INSTALLMENT = "detected_installment"
ESTIMATE = "estimate"


def is_installment_parcel(tx: Any) -> bool:
    """A parcel of a native, recognized or provider-synced purchase. A bank's 1/1 is a one-off charge."""
    return (tx.total_installments or 0) > 1 or tx.installment_series_id is not None


def parcel_position(tx: Any) -> Optional[tuple[int, int]]:
    """(number, count) of the parcel a row is, from its fields or, not recognized yet, its marker (#28)."""
    if (tx.total_installments or 0) > 1 and tx.installment_number is not None:
        return tx.installment_number, tx.total_installments
    marker = installment_markers.find(tx.description, tx.notes)
    return (marker.number, marker.count) if marker else None


class ParcelsLeft:
    """Parcels left of each detected pattern made of one installment purchase; None for any other pattern.

    Every occurrence the walk reaches uses one, also one a row stands for (that row is the parcel).
    """

    def __init__(
        self, left: dict[tuple[str, str], int], stopped: dict[tuple[str, str], tuple[str, str]] | None = None,
    ) -> None:
        self._left = left
        self._used: dict[int, int] = {}
        # (key, direction) -> what a given purchase total still lets the pattern project, in the forecast's currency
        # (#138); pattern index -> the same, set by `register`, with what the pattern projected so far.
        self._cap: dict[tuple[str, str], Decimal] = {}
        self._cap_at: dict[int, Decimal] = {}
        self._taken: dict[int, Decimal] = {}
        # (key, direction) -> (name, why) of detected patterns the user settled or stopped (#121).
        self.stopped = stopped or {}

    @classmethod
    async def read(
        cls, session: AsyncSession, workspace_id: uuid.UUID, items: Sequence[Any], today: date,
        base_currency: Optional[str] = None,
    ) -> "ParcelsLeft":
        from app.fork import installment_settlement as settlement

        suppressed = await settlement.suppressed_keys(session, workspace_id)
        stopped: dict[tuple[str, str], tuple[str, str]] = {}
        for item in items:
            if (item.normalized_key.lower(), settlement.direction_of(item.direction)) in suppressed:
                stopped[(item.normalized_key, item.direction)] = (item.merchant_name, "stopped")
        owner = {tx_id: item for item in items for tx_id in item.sample_transaction_ids}
        if not owner:
            return cls({}, stopped)
        rows = (
            await session.execute(
                select(Transaction).where(Transaction.workspace_id == workspace_id, Transaction.id.in_(owner))
            )
        ).scalars().all()
        by_item: dict[int, list[Any]] = {}
        for row in rows:
            by_item.setdefault(id(owner[row.id]), []).append(row)
        left = {}
        caps: dict[tuple[str, str], Decimal] = {}
        purchases = {id(item): _one_purchase(by_item.get(id(item), [])) for item in items}
        given = await installment_forecast_total.allocate(
            session, workspace_id, (p[0].installment_series_id for p in purchases.values() if p), today,
        )
        for item in items:
            purchase = purchases[id(item)]
            if purchase is None:
                continue
            last, number, count = purchase
            if last.installment_series_id is not None and await settlement.settled_series_among(
                session, workspace_id, {last.installment_series_id}
            ):
                left[(item.normalized_key, item.direction)] = 0
                stopped[(item.normalized_key, item.direction)] = (item.merchant_name, "settled")
                continue
            number = max(number, await _latest_due_parcel(session, workspace_id, last, count, today))
            key = (item.normalized_key, item.direction)
            left[key] = max(count - number, 0)
            allocation = given.get(last.installment_series_id)
            if allocation is not None:  # #138: a total the user gave caps what is projected
                if allocation.pattern_left <= 0:
                    left[key] = 0
                elif base_currency is not None and last.currency != base_currency:
                    from app.services.fx_rate_service import convert_or_none

                    converted, _ = await convert_or_none(session, Decimal("1"), last.currency, base_currency, today)
                    if converted is not None:
                        caps[key] = allocation.pattern_left * converted
                else:
                    caps[key] = allocation.pattern_left
        found = cls(left, stopped)
        found._cap = caps
        return found

    def is_stopped(self, item: Any) -> bool:
        return (item.normalized_key, item.direction) in self.stopped

    def left(self, item: Any) -> Optional[int]:
        return self._left.get((item.normalized_key, item.direction))

    def register(self, index: int, item: Any) -> None:
        """Tie pattern ``index`` of the forecast's list to its cap, when a total was given (#138)."""
        cap = self._cap.get((item.normalized_key, item.direction))
        if cap is not None:
            self._cap_at[index] = cap

    def capped(self, index: int, amount: Decimal) -> Decimal:
        """What an occurrence that is going to be shown projects: the pattern's amount until the given total is paid,
        then what is left of it, never negative; 0 once nothing is left (the caller shows no event)."""
        remaining = self._cap_at.get(index)
        if remaining is None:
            return amount
        shown = max(min(amount, remaining - self._taken.get(index, Decimal("0"))), Decimal("0")).quantize(Decimal("0.01"))
        self._taken[index] = self._taken.get(index, Decimal("0")) + shown
        return shown

    def due(self, index: int, left: Optional[int]) -> bool:
        """Whether this occurrence of pattern ``index`` is still a parcel to pay."""
        if left is None:
            return True
        self._used[index] = self._used.get(index, 0) + 1
        return self._used[index] <= left


def rule_source(rule: Any) -> str:
    return TRANSFER_SCHEDULE if getattr(rule, "transfer_leg", False) else SCHEDULE


def rule_event(rule: Any, occ_date: date, today: date, direction: Any, amount: Any) -> tuple:
    """(name, direction, amount, source) of a schedule's occurrence; one dated today or earlier (counted
    tomorrow, #95) keeps its due date in the name."""
    name = rule.description or "Scheduled Recurring"
    if occ_date <= today:
        return f"{name} (overdue since {occ_date.isoformat()})", direction, amount, OVERDUE_SCHEDULE
    return name, direction, amount, rule_source(rule)


def row_source(tx: Any, today: date) -> str:
    if is_installment_parcel(tx):
        return INSTALLMENT
    if tx.status == "pending":
        return OVERDUE_ROW if tx.date <= today else PENDING_ROW
    return FUTURE_ROW


def detected_source(late: bool, parcels_left: Optional[int] = None) -> str:
    if parcels_left is not None:
        return DETECTED_INSTALLMENT
    return DETECTED_LATE if late else DETECTED


class Explanation:
    """Collects each day's event sources while the forecast walks; returns upstream's body when not asked."""

    def __init__(self, explain: bool, include_detected: bool) -> None:
        self.explain = explain
        self.include_detected = include_detected
        self.days: list[list[tuple[str, bool, Decimal]]] = []
        # Detected patterns left out because the user settled the purchase or stopped them (#121): (name, why).
        self.stopped: list[tuple[str, str]] = []

    def day(self, items: list[tuple[str, bool, Decimal]]) -> None:
        """(source, is inflow, amount) of each event of one day, in the order of its events."""
        if self.explain:
            self.days.append(items)

    async def attach(self, session: AsyncSession, workspace_id: uuid.UUID, today: date, currency: str,
                     covered: set[Any], response):
        if not self.explain:
            return response
        from app.fork.overdue_occurrences import summarize
        from app.fork.predictive_commitments_schemas import (
            CashflowForecastExplainedResponse,
            ExplainedForecastPoint,
            ForecastCommitments,
            StoppedPattern,
        )

        data = response.model_dump()
        points = [
            ExplainedForecastPoint(**point, event_sources=[source for source, _, _ in items])
            for point, items in zip(data.pop("daily_trajectory"), self.days, strict=True)
        ]
        commitments = ForecastCommitments(
            include_detected=self.include_detected,
            by_source=self._totals(data["summary"]["total_projected_discretionary"]),
            # Counted tomorrow as `overdue_schedule` (#95); the Cash Flow reports them with the same helper (#85).
            overdue=await summarize(session, workspace_id, today, currency, covered),
            stopped=[StoppedPattern(name=name, reason=reason) for name, reason in self.stopped] or None,
        )
        return CashflowForecastExplainedResponse(**data, daily_trajectory=points, commitments=commitments)

    def _totals(self, discretionary: Decimal) -> list:
        from app.fork.predictive_commitments_schemas import SourceTotal

        totals: dict[str, dict[str, Any]] = {}
        for items in self.days:
            for source, inflow, amount in items:
                entry = totals.setdefault(source, {"count": 0, "inflow": Decimal("0.00"), "outflow": Decimal("0.00")})
                entry["count"] += 1
                entry["inflow" if inflow else "outflow"] += amount
        found = [
            SourceTotal(source=source, count=entry["count"], inflow=entry["inflow"].quantize(Decimal("0.01")),
                        outflow=entry["outflow"].quantize(Decimal("0.01")))
            for source, entry in sorted(totals.items())
        ]
        if discretionary:
            found.append(SourceTotal(source=ESTIMATE, count=0, inflow=Decimal("0.00"), outflow=discretionary))
        return found


def _one_purchase(rows: list[Any]) -> Optional[tuple[Any, int, int]]:
    """(latest row, its number, count) when every sampled row is a parcel of one purchase, in sequence.

    A name shared by two purchases, or by a purchase and a bill, is left to upstream's pattern.
    """
    placed: list[tuple[Any, tuple[int, int]]] = []
    for row in rows:
        position = parcel_position(row)
        if position is None:
            return None
        placed.append((row, position))
    if not placed:
        return None
    placed.sort(key=lambda pair: (pair[0].date, pair[1][0]))
    counts = {position[1] for _, position in placed}
    series = {row.installment_series_id for row, _ in placed}
    numbers = [position[0] for _, position in placed]
    if len(counts) != 1 or len(series) != 1 or any(b != a + 1 for a, b in zip(numbers, numbers[1:])):
        return None
    last, (number, count) = placed[-1]
    return last, number, count


async def _latest_due_parcel(session: AsyncSession, workspace_id: uuid.UUID, last: Any, count: int, today: date) -> int:
    """The highest parcel number of the purchase dated today or earlier but still pending (the detector reads
    posted rows only); the forecast counts such a row tomorrow, or the balance already holds it."""
    if last.total_installments is None:
        return 0  # a marker the user has not recognized: its rows are posted history
    same_purchase = (
        Transaction.installment_series_id == last.installment_series_id
        if last.installment_series_id is not None
        else (Transaction.installment_series_id.is_(None))
        & (Transaction.installment_total_amount == last.installment_total_amount)
    )
    found = await session.scalar(
        select(func.max(Transaction.installment_number)).where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id == last.account_id,
            Transaction.total_installments == count,
            Transaction.status == "pending",
            Transaction.date <= today,
            same_purchase,
        )
    )
    return found or 0
