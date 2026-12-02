"""Cash Flow summary that adds up (issue #85, D-030).

Upstream seeds the forward walk with the pending rows dated today or earlier but shows them in no
summary figure, so Starting + Income - Expenses missed the Ending Balance by their amount. Here they
get their own figures, debits and credits apart, only when not zero:

    Starting Balance + Projected Income - Projected Expenses + Overdue pending income
        - Overdue pending expenses = Ending Balance

for views without category splits, transfers or budgets (a split row's bar counts the user's share
while the balance moves by the whole row; transfers and the budget move the balance only).
Projected figures stay future-dated; Starting Balance stays the current balance. The response also
gets explicit ISO dates and the overdue schedule occurrences that count nowhere (Q12).
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.cash_flow_summary_schemas import CashFlowMeta, CashFlowReportResponse
from app.fork.overdue_occurrences import summarize
from app.schemas.report import ReportBreakdown, ReportResponse

OVERDUE_EXPENSES_KEY = "overdueExpenses"
OVERDUE_INCOME_KEY = "overdueIncome"
_FIGURES = (
    (OVERDUE_INCOME_KEY, "Overdue pending income", "#14B8A6"),
    (OVERDUE_EXPENSES_KEY, "Overdue pending expenses", "#FB923C"),
)


class OverduePending:
    """The pending rows the walk starts with, as they were added to its seed."""

    def __init__(self) -> None:
        self.income = 0.0
        self.expenses = 0.0

    def add(self, is_credit: bool, amount: float) -> None:
        if is_credit:
            self.income += amount
        else:
            self.expenses += amount


async def attach_cash_flow_summary(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    response: ReportResponse,
    overdue_pending: OverduePending,
    *,
    chart_start: date,
    today: date,
    end: date,
    account_ids: Optional[list[uuid.UUID]],
) -> CashFlowReportResponse:
    figures = {
        OVERDUE_INCOME_KEY: round(overdue_pending.income, 2),
        OVERDUE_EXPENSES_KEY: round(overdue_pending.expenses, 2),
    }
    breakdowns = list(response.summary.breakdowns)
    ending = next((i for i, b in enumerate(breakdowns) if b.key == "endingBalance"), len(breakdowns))
    added = [
        ReportBreakdown(key=key, label=label, value=figures[key], color=color)
        for key, label, color in _FIGURES
        if figures[key]
    ]
    breakdowns[ending:ending] = added

    meta = CashFlowMeta(
        **response.meta.model_dump(),
        start_date=chart_start.isoformat(),
        forecast_start=today.isoformat(),
        end_date=end.isoformat(),
        overdue_occurrences=await summarize(session, workspace_id, today, response.meta.currency, account_ids),
    )
    return CashFlowReportResponse(
        **response.model_dump(exclude={"summary", "meta"}),
        summary=response.summary.model_copy(update={"breakdowns": breakdowns}),
        meta=meta,
    )
