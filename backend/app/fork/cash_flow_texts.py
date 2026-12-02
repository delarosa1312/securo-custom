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
    "(- budgetExpenses with budget_forecast) + overdueScheduledIncome - overdueScheduledExpenses = Ending Balance. "
    "The overdue figures are pending rows dated today or earlier that no projected figure shows, and (Scheduled) "
    "recurring occurrences dated today or earlier that are not rows yet, both counted from today's seed (in baseline mode too), shown "
    "only when not zero; a pending transfer dated in the past shows in both. Exceptions: future transfers, rows kept out of P&L and the part of a future split row that is not "
    "the user's move the balance with no figure; a future row reported after the horizon is in no figure; a "
    "posted row dated before today and reported after it is in Projected Expenses although Starting Balance holds "
    "it; a future foreign-currency row's figure is at today's rate while the balance uses its saved conversion. "
    "meta.overdue_occurrences summarizes those overdue occurrences (count, oldest date): they count from "
    "tomorrow until recorded, skipped or linked (list_overdue_occurrences)."
)
