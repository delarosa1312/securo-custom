"""Cash Flow summary that adds up (issue #85, D-030; #95, D-034).

Upstream seeds the forward walk with the pending rows dated today or earlier but shows them in no
summary figure, so Starting + Income - Expenses missed the Ending Balance by their amount. Here they
get their own figures, debits and credits apart, only when not zero. Since #95 (Q52) the schedule
occurrences dated today or earlier that are not rows join the seed too, in figures of their own:

    Starting Balance + Projected Income - Projected Expenses + Overdue pending income
        - Overdue pending expenses + Overdue scheduled income - Overdue scheduled expenses
        + Exchange rate adjustment = Ending Balance

The exchange rate adjustment (#98, #85 finding F2): a row after today in another currency than its
account shows its own amount at today's rate in the bars, while it moves its account by the conversion
saved with it; the figure is that difference, shown only when not zero.

The exceptions (splits, transfers, reporting dates across today, saved conversions) are listed in
docs/fork/PROJECTIONS.md. Projected figures stay future-dated; Starting Balance stays the current
balance. The response also gets explicit ISO dates and the overdue schedule occurrences it counts.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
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
FX_ADJUSTMENT_KEY = "fxAdjustment"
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
    fx_adjustment = await exchange_rate_adjustment(
        session, workspace_id, response.meta.currency, today=today, end=end, account_ids=account_ids,
    )
    if fx_adjustment:
        added.append(ReportBreakdown(
            key=FX_ADJUSTMENT_KEY, label="Exchange rate adjustment", value=float(fx_adjustment), color="#A78BFA",
        ))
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


async def exchange_rate_adjustment(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    *,
    today: date,
    end: date,
    account_ids: Optional[list[uuid.UUID]],
) -> Decimal:
    """What the bars after today miss of the balance's move, from rows in another currency than their account.

    A pending or future-dated row moves the walk and shows a bar inside ``(today, end]``: the bar is its own
    amount at today's rate, the walk its saved conversion (`fx_projection_hooks.balance_item`, `posted_flow`).
    Rows outside P&L have no bar and are left to the documented transfer exception; a share below the
    whole row is the documented split exception.
    """
    from app.fork.fx_projection_hooks import TodayRates, code, forecast_item
    from app.services._query_filters import reporting_date_value, user_pnl_ratio
    from app.services.admin_service import get_credit_card_accounting_mode
    from app.services.dashboard_service import _get_forecast_transactions
    from app.services.fx_rate_service import convert_or_none
    from app.services.viewer_currency import viewer_currency

    accrual = await get_credit_card_accounting_mode(session) == "accrual"
    viewer = await viewer_currency(session, currency)
    rates = TodayRates(session)
    total = ZERO
    for tx in await _get_forecast_transactions(session, workspace_id, date.min, end + timedelta(days=1), account_ids):
        account_currency = tx.account.currency if tx.account else tx.currency
        if code(tx.currency) == code(account_currency) or tx.is_ignored or (tx.category and tx.category.is_ignored):
            continue
        if not user_pnl_ratio(tx):
            continue
        if tx.status == "pending":
            moves_on = tx.effective_bill_date or (tx.effective_date if accrual else tx.date)
        else:
            moves_on = tx.effective_date if accrual else tx.date
        reported = reporting_date_value(tx, "accrual" if accrual else "cash")
        if not (today < moves_on <= end and today < reported <= end):
            continue
        saved = await viewer.convert(
            session, tx.user_id, tx.amount_primary, tx.date, currency=tx.currency, amount=tx.amount,
        )
        if saved is None:
            saved, _ = await convert_or_none(session, abs(Decimal(str(tx.amount))), tx.currency, currency)
        if saved is None:
            continue  # no rate: the report already names the currency (D-049)
        moved = abs(Decimal(str(saved))).quantize(Decimal("0.01"))
        shown = Decimal(str(await forecast_item(session, tx, currency, float(moved), rates))).quantize(Decimal("0.01"))
        total += (moved - shown) if tx.type == "credit" else (shown - moved)
    return total
