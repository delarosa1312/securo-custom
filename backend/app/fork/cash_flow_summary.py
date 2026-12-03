"""Cash Flow summary that adds up (issue #85, D-030; #95, D-034).

Upstream seeds the forward walk with the pending rows dated today or earlier but shows them in no
summary figure, so Starting + Income - Expenses missed the Ending Balance by their amount. Here they
get their own figures, debits and credits apart, only when not zero. Since #95 (Q52) the schedule
occurrences dated today or earlier that are not rows join the seed too, in figures of their own:

    Starting Balance + Projected Income - Projected Expenses + Overdue pending income
        - Overdue pending expenses + Overdue scheduled income - Overdue scheduled expenses = Ending Balance

The exceptions (splits, transfers, reporting dates across today, saved conversions) are listed in
docs/fork/PROJECTIONS.md. Projected figures stay future-dated; Starting Balance stays the current
balance. The response also gets explicit ISO dates and the overdue schedule occurrences it counts.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.cash_flow_summary_schemas import CashFlowMeta, CashFlowReportResponse
from app.fork.overdue_occurrences import summarize
from app.schemas.report import ReportBreakdown, ReportCompositionItem, ReportResponse
from app.services._query_filters import user_pnl_parts

OVERDUE_EXPENSES_KEY = "overdueExpenses"
OVERDUE_INCOME_KEY = "overdueIncome"
OVERDUE_SCHEDULED_EXPENSES_KEY = "overdueScheduledExpenses"
OVERDUE_SCHEDULED_INCOME_KEY = "overdueScheduledIncome"
_FIGURES = (
    (OVERDUE_INCOME_KEY, "Overdue pending income", "#14B8A6"),
    (OVERDUE_EXPENSES_KEY, "Overdue pending expenses", "#FB923C"),
    (OVERDUE_SCHEDULED_INCOME_KEY, "Overdue scheduled income", "#0D9488"),
    (OVERDUE_SCHEDULED_EXPENSES_KEY, "Overdue scheduled expenses", "#EA580C"),
)
_UNCATEGORIZED = ("none", "Uncategorized", "#6B7280")
ZERO = Decimal("0")


class OverduePending:
    """The part of the walk's seed that no bar shows: pending rows dated today or earlier and, since
    #95, schedule occurrences dated today or earlier that are not rows.

    A row whose bar is reported after today (a reporting date, a later bill) is already in Projected
    Income or Expenses for its P&L share; only the rest of it belongs here.
    """

    def __init__(self) -> None:
        self.totals = {key: ZERO for key, _, _ in _FIGURES}
        self.by_category: dict[tuple[str, str], tuple[str, str, Decimal]] = {}

    async def add_occurrences(self, session: AsyncSession, workspace_id: uuid.UUID, today: date,
                              account_ids: Optional[list[uuid.UUID]], to_primary) -> float:
        """Count the overdue occurrences on the accounts in view (each part, each transfer leg, by its own
        category) and return the signed total the walk's seed takes, in the primary currency."""
        from app.fork.projection_consistency import overdue_occurrences
        from app.models.category import Category

        listed = await overdue_occurrences(session, workspace_id, today, account_ids)
        ids = {proj["category_id"] for proj in listed if proj["category_id"]}
        categories = {}
        if ids:
            rows = await session.execute(select(Category).where(Category.id.in_(ids)))
            categories = {category.id: category for category in rows.scalars().all()}
        seed = 0.0
        for proj in listed:
            amount = await to_primary(Decimal(str(proj["amount"])), proj["currency"])
            if not amount:
                continue
            credit = proj["type"] == "credit"
            seed += amount if credit else -amount
            key = OVERDUE_SCHEDULED_INCOME_KEY if credit else OVERDUE_SCHEDULED_EXPENSES_KEY
            self.totals[key] += Decimal(str(amount))
            self._add_category(key, categories.get(proj["category_id"]), Decimal(str(amount)))
        return seed

    def _add_category(self, key: str, category: Any, amount: Decimal) -> None:
        cat_id, label, color = (
            (str(category.id), category.name, category.color or _UNCATEGORIZED[2]) if category else _UNCATEGORIZED
        )
        _, _, so_far = self.by_category.get((key, cat_id), (label, color, ZERO))
        self.by_category[(key, cat_id)] = (label, color, so_far + amount)

    def add(self, tx: Any, amount: float, in_bars_share: Decimal | int = 0) -> None:
        part = Decimal(str(amount)) * (Decimal("1") - Decimal(in_bars_share))
        if not part:
            return
        key = OVERDUE_INCOME_KEY if tx.type == "credit" else OVERDUE_EXPENSES_KEY
        self.totals[key] += part
        parts = user_pnl_parts(tx) or [(tx.category_id, tx.category, Decimal("1"))]
        weight = sum((ratio for _, _, ratio in parts), ZERO) or Decimal("1")
        for _, category, ratio in parts:
            self._add_category(key, category, part * ratio / weight)

    def composition(self) -> list[ReportCompositionItem]:
        """One item per category under its figure's key, so the Composition donut splits it."""
        ranked = sorted(self.by_category.items(), key=lambda item: (item[0][0], -item[1][2], item[1][0]))
        return [
            ReportCompositionItem(
                # Upstream's screen translates the key "uncategorized"; the group keeps the two figures apart.
                key="uncategorized" if cat_id == _UNCATEGORIZED[0] else f"overdue:{key}:{cat_id}", label=label, value=round(float(amount), 2), color=color, group=key,
            )
            for (key, cat_id), (label, color, amount) in ranked
            if amount > ZERO
        ]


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
    breakdowns = list(response.summary.breakdowns)
    ending = next((i for i, b in enumerate(breakdowns) if b.key == "endingBalance"), len(breakdowns))
    added = [
        ReportBreakdown(key=key, label=label, value=round(float(overdue_pending.totals[key]), 2), color=color)
        for key, label, color in _FIGURES
        if round(overdue_pending.totals[key], 2)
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
        **response.model_dump(exclude={"summary", "meta", "composition"}),
        summary=response.summary.model_copy(update={"breakdowns": breakdowns}),
        composition=list(response.composition) + overdue_pending.composition(),
        meta=meta,
    )
