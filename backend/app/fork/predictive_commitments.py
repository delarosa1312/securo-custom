"""Predictive forecast: explicit commitments versus patterns inferred from history (#84, D-029).

- An installment parcel is the payment of one purchase that ends: it never forms a detected pattern.
- ``include_detected`` false leaves detected patterns out; ``explain`` returns each event's source, totals per
  source and the overdue unrecorded occurrences (reported only: they count nowhere, Q12).
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

SCHEDULE = "schedule"
TRANSFER_SCHEDULE = "transfer_schedule"
INSTALLMENT = "installment"
PENDING_ROW = "pending_row"
OVERDUE_ROW = "overdue_row"
FUTURE_ROW = "future_row"
DETECTED = "detected"
DETECTED_LATE = "detected_late"
ESTIMATE = "estimate"


def is_installment_parcel(tx: Any) -> bool:
    """A parcel of a native, recognized or provider-synced installment purchase."""
    return tx.total_installments is not None or tx.installment_series_id is not None


def rule_source(rule: Any) -> str:
    return TRANSFER_SCHEDULE if getattr(rule, "transfer_leg", False) else SCHEDULE


def row_source(tx: Any, today: date) -> str:
    if is_installment_parcel(tx):
        return INSTALLMENT
    if tx.status == "pending":
        return OVERDUE_ROW if tx.date <= today else PENDING_ROW
    return FUTURE_ROW


def detected_source(late: bool) -> str:
    return DETECTED_LATE if late else DETECTED


class Explanation:
    """Collects each day's event sources while the forecast walks; returns upstream's body when not asked."""

    def __init__(self, explain: bool, include_detected: bool) -> None:
        self.explain = explain
        self.include_detected = include_detected
        self.days: list[list[tuple[str, bool, Decimal]]] = []

    def day(self, items: list[tuple[str, bool, Decimal]]) -> None:
        """(source, is inflow, amount) of each event of one day, in the order of its events."""
        if self.explain:
            self.days.append(items)

    async def attach(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        today: date,
        accounts: list[dict],
        counts,
        base_currency: str,
        convert_or_none,
        response,
    ):
        if not self.explain:
            return response
        from app.fork.predictive_commitments_schemas import (
            CashflowForecastExplainedResponse,
            ExplainedForecastPoint,
            ForecastCommitments,
        )

        data = response.model_dump()
        points = [
            ExplainedForecastPoint(**point, event_sources=[source for source, _, _ in items])
            for point, items in zip(data.pop("daily_trajectory"), self.days, strict=True)
        ]
        commitments = ForecastCommitments(
            include_detected=self.include_detected,
            by_source=self._totals(data["summary"]["total_projected_discretionary"]),
            overdue=await _overdue(session, workspace_id, today, accounts, counts, base_currency, convert_or_none),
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


async def _overdue(session, workspace_id, today, accounts, counts, base_currency, convert_or_none):
    """What `list_overdue_occurrences` lists, as the forecast's own rules would count it: never added (Q12)."""
    from app.fork.predictive_commitments_schemas import OverdueOccurrences
    from app.fork.recurring_lifecycle import overdue
    from app.fork.recurring_transfers import predictive_view

    count = 0
    inflow = outflow = Decimal("0.00")
    oldest: Optional[date] = None
    unconverted: set[str] = set()
    for item in await overdue(session, workspace_id, today):
        seen = predictive_view(item.schedule, accounts)
        if seen is None or not counts(seen):
            continue
        amount, _ = await convert_or_none(session, Decimal(str(seen.amount)), seen.currency, base_currency, today)
        if amount is None:
            unconverted.add(seen.currency)
            continue
        count += 1
        oldest = item.date if oldest is None else min(oldest, item.date)
        if seen.type == "credit":
            inflow += amount
        else:
            outflow += amount
    return OverdueOccurrences(
        count=count,
        inflow=inflow.quantize(Decimal("0.01")),
        outflow=outflow.quantize(Decimal("0.01")),
        oldest_date=oldest,
        unconverted_currencies=sorted(unconverted),
    )
