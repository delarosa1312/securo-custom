"""Cash Flow report fields the fork adds to upstream's body (issue #85, D-030)."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.report import ReportMeta, ReportResponse


class OverdueOccurrencesSummary(BaseModel):
    """Schedule occurrences dated today or earlier that are not rows yet; the projection counts them from
    tomorrow (#95, Q52) and the Cash Flow shows them in the Overdue Scheduled figures.

    Amounts are in the report's currency at today's rate. ``transfer`` is a transfer schedule whose
    two accounts are both in view, so it moves no money in or out of the view.
    """

    count: int
    outflow: Decimal
    inflow: Decimal
    transfer: Decimal
    oldest_date: str
    unconverted_currencies: list[str] = Field(default_factory=list)


class CashFlowMeta(ReportMeta):
    # ISO dates: the first chart day, the day the projection starts from (flows after it are projected), the last day.
    start_date: Optional[str] = None
    forecast_start: Optional[str] = None
    end_date: Optional[str] = None
    overdue_occurrences: Optional[OverdueOccurrencesSummary] = None


class CashFlowReportResponse(ReportResponse):
    """The Cash Flow report: upstream's body with the fork's `meta` fields."""

    meta: CashFlowMeta  # ty: ignore[incompatible-mutable-override]: pydantic models are not written by callers
