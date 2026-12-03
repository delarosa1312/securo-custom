"""Fields the predictive forecast adds with ``explain`` (#84, D-029). Upstream's body is unchanged without it."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.fork.cash_flow_summary_schemas import OverdueOccurrencesSummary
from app.fork.discretionary_estimate_schemas import DiscretionaryEstimateExplanation
from app.schemas.forecast import CashflowForecastResponse, DailyForecastPoint

SOURCE_HELP = (
    "schedule (a recurring rule), transfer_schedule (a recurring transfer crossing the edge of available money), "
    "installment (a parcel row), pending_row, overdue_row (a pending row dated today or earlier, counted "
    "tomorrow), overdue_schedule (a recurring occurrence dated today or earlier that is not a row yet, counted "
    "tomorrow; its event names the due date), future_row (a posted row dated after today), detected (a pattern inferred from history), "
    "detected_late (a detected outflow past its expected date), detected_installment (a parcel left of an "
    "installment purchase seen in history), estimate (the daily spending estimate)"
)

INCLUDE_DETECTED_HELP = (
    "Include patterns detected from transaction history (default true, upstream). False keeps only explicit "
    "commitments: recurring rules, recurring transfers, pending and future-dated rows (parcel rows included). "
    "Parcels of a purchase inferred from history (detected_installment) leave too"
)
MCP_FORECAST_NOTE = (
    "Horizon up to 730 days (365 = 12 months, 730 = 24 months). By default it also projects patterns detected "
    "from history: inferences, not commitments; include_detected=false leaves them out. explain=true labels each "
    "event's source and totals per source, and reports overdue recurring occurrences not recorded yet "
    "(commitments.overdue; list_overdue_occurrences lists them), which count tomorrow (source overdue_schedule)."
)


class ExplainedForecastPoint(DailyForecastPoint):
    # One per event, same order.
    event_sources: list[str] = Field(default_factory=list)


class SourceTotal(BaseModel):
    source: str
    count: int
    inflow: Decimal
    outflow: Decimal


class StoppedPattern(BaseModel):
    """A detected pattern the forecast leaves out because it was settled or stopped by the user (#121)."""

    name: str
    reason: str  # "settled" (a purchase marked paid off) or "stopped" (Stop projecting this)


class ForecastCommitments(BaseModel):
    include_detected: bool
    by_source: list[SourceTotal]
    # Schedule occurrences dated today or earlier that are not rows yet, on the accounts the forecast follows;
    # None when there are none. Counted tomorrow as `overdue_schedule` (#95).
    overdue: Optional[OverdueOccurrencesSummary] = None
    # Detected patterns left out on purpose (#121); None when there are none.
    stopped: Optional[list[StoppedPattern]] = None


class CashflowForecastExplainedResponse(CashflowForecastResponse):
    """The predictive forecast with each event's source (``explain``)."""

    daily_trajectory: list[ExplainedForecastPoint]  # ty: ignore[incompatible-attribute-override]
    discretionary_estimate: Optional[DiscretionaryEstimateExplanation] = None
    commitments: ForecastCommitments
