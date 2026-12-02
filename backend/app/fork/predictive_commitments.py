"""Predictive forecast: explicit commitments versus patterns inferred from history (#84, D-029).

- An installment parcel is the payment of one purchase that ends: it never forms a detected pattern.
- ``include_detected`` false leaves detected patterns out; ``explain`` returns each event's source and totals per
  source. Neither changes a number the default response gives.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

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

    def attach(self, response):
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
