"""Cash Flow report texts for API and MCP callers (issue #85)."""

MONTHS_DESCRIPTION = (
    "How far ahead: the projection runs to the last day of the calendar month `months` months after the "
    "current one, and the chart also shows the previous month's actuals. months=1 on 2026-11-20 covers "
    "2026-10-01 to 2026-12-31. meta.start_date, meta.forecast_start and meta.end_date give the dates. "
    "REST accepts 13 to 24 only with budget_forecast=true."
)

MCP_DESCRIPTION = (
    "Forward-looking cash flow projection: current balance plus future bookings and recurring transactions. "
    "Covers one past month of actuals, the current month and `months` whole calendar months after it "
    "(meta.start_date, meta.forecast_start, meta.end_date are ISO dates; flows after forecast_start are projected). "
    "Summary: Starting Balance + Projected Income - Projected Expenses + overdueIncome - overdueExpenses "
    "(- budgetExpenses with budget_forecast) = Ending Balance. The overdue figures are pending rows dated today or "
    "earlier that no projected figure shows, shown only when not zero; a pending transfer dated in the past shows "
    "in both. Future transfers, the part of a split row that is not the user's, and a row reported on the other "
    "side of today from its own date move the balance without a matching figure. "
    "meta.overdue_occurrences lists schedule occurrences dated today or earlier that are not rows yet: they "
    "count nowhere until recorded (list_overdue_occurrences)."
)
