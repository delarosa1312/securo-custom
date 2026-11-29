"""The budget-aware (F-002, issue #5) and estimate (F-003, issue #9) options of `get_cash_flow`.

Registers no tool of its own."""
from __future__ import annotations

from typing import Any

BUDGET_FORECAST_PARAMETER: dict[str, Any] = {
    "type": "boolean",
    "default": False,
    "description": (
        "Also count what is left of each monthly budget as expected spending: limit minus posted minus "
        "scheduled spending, never below zero, spread evenly per day (this month from tomorrow, later "
        "months over all their days) and subtracted from the projected balance. Each trend point gains "
        "`budget_outflow`, the summary gains `budgetExpenses`, and `budget_forecast` explains every month "
        "and category (budget, posted, scheduled, remaining, forecast). `scheduled` is the sum of "
        "`scheduled_payments` (pending and future rows, installments), `recurring` (the rules' occurrences and "
        "the pending or future rows they generated) and `refunds_posted` (posted refunds above the month's "
        "spending). "
        "Nothing is written."
    ),
}


def budget_forecast_on(value: Any) -> bool:
    """Tool arguments are not validated against the schema, so a client may send "false" as a string."""
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return value is True


BASELINE_PARAMETER: dict[str, Any] = {
    "type": "boolean",
    "default": False,
    "description": (
        "Include the spending estimate (the screen's 'Include estimate'). With Securo's default method it "
        "replaces the recurring rules with the mean of past income and spending; with a chosen method "
        "(get_forecast_settings) the rules stay and the estimate of unscheduled spending is added, and "
        "`discretionary_estimate` explains it. Combines with budget_forecast only under a chosen method."
    ),
}


async def baseline_refusal(session, workspace_id, baseline: Any, budget_forecast: Any, months: Any) -> dict[str, Any] | None:
    """The REST route's refusals for the estimate options, as a tool error."""
    if not budget_forecast_on(baseline):
        return None
    from app.fork.budget_forecast_api import BASELINE_CONFLICT, UPSTREAM_MAX_MONTHS
    from app.fork.discretionary_estimate_service import load_settings

    settings = await load_settings(session, workspace_id)
    if budget_forecast_on(budget_forecast) and not settings.chosen:
        return {"error": BASELINE_CONFLICT}
    if not budget_forecast_on(budget_forecast) and int(months) > UPSTREAM_MAX_MONTHS:
        return {"error": f"months above {UPSTREAM_MAX_MONTHS} needs budget_forecast"}
    return None
