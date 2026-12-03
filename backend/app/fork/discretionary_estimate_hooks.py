"""Where the discretionary estimate enters upstream's two engines (F-003, issue #9).

Each upstream file calls one of these objects at a few points, so the hooks stay
a line or two. While a workspace has nothing set, every method here returns
upstream's own value and every response is upstream's.

- Cash Flow report (`report_service.get_cash_flow_report`, "Include estimate"):
  with a chosen method the recurring rules and scheduled rows stay and the
  estimate is added as daily spending (the layer rule); with `securo` upstream's
  mean runs, without the marked rows and excluded categories.
- Predictive forecast (`cashflow_forecast_service`): with a chosen method the
  estimate per day replaces the 90-day burn; with `securo` the 90-day burn runs
  without the marked rows and excluded categories.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import discretionary_estimate_service as service
from app.fork.budget_forecast import ZERO, BudgetForecastPlan, month_end
from app.fork.discretionary_estimate_schemas import (
    CashFlowBudgetEstimateResponse,
    CashFlowEstimateResponse,
    CashflowForecastEstimateResponse,
    DiscretionaryEstimateExplanation,
)

# Upstream's labels for the estimate's slice of the Composition donut.
_BASELINE_KEY = "baseline"
_BASELINE_INFO = {"label": "Baseline", "color": "#94A3B8"}
PREDICTIVE_SECURO_DAYS = 90


@dataclass
class CashFlowEstimate:
    settings: service.Settings
    baseline: bool
    explanation: Optional[DiscretionaryEstimateExplanation] = None
    lookback_days: Optional[int] = None
    # The viewer, whose share of a split row the estimate counts (#38, Q48).
    user_id: Optional[uuid.UUID] = None

    @classmethod
    async def start(
        cls, session: AsyncSession, workspace_id: uuid.UUID, baseline: bool, user_id: Optional[uuid.UUID] = None,
    ) -> "CashFlowEstimate":
        settings = await service.load_settings(session, workspace_id) if baseline else service.Settings()
        return cls(settings=settings, baseline=baseline, user_id=user_id)

    @property
    def layered(self) -> bool:
        """"Include estimate" follows the layer rule instead of upstream's replacement of the rules."""
        return self.baseline and self.settings.chosen

    def budget_forecast(self, requested: bool) -> bool:
        """"Budgets only" as the estimate is the budget layer."""
        return requested or (self.layered and self.settings.method == "budgets")

    async def add(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        today: date,
        end: date,
        primary_currency: str,
        to_primary: Callable[[Decimal, str], Any],
        account_ids: Optional[list[uuid.UUID]],
        accounting_mode: str,
        budget_plan: Optional[BudgetForecastPlan],
        add_flow: Callable[[date, float, bool], None],
        add_balance_flow: Callable[[date, float, bool], None],
        cat_totals: dict,
    ) -> None:
        """Add the chosen method's daily spending to the bars and the balance walk."""
        if not self.layered:
            return

        async def convert(amount: Decimal, amount_primary: Optional[Decimal], currency: str, on: date):
            if amount_primary is not None:
                return amount_primary
            return Decimal(str(await to_primary(amount, currency)))

        async def convert_latest(amount: Decimal, currency: str):
            return Decimal(str(await to_primary(amount, currency)))

        from app.fork.fx_projection_hooks import TodayRates, _at_today

        today_rates = TodayRates(session)

        async def convert_today(amount: Decimal, currency: str):
            if currency == primary_currency:
                return amount
            return await _at_today(session, today_rates, amount, currency, primary_currency)

        result = await service.build_plan(
            session, workspace_id, self.settings, today, end, primary_currency,
            service.HistoryScope(
                date_col=_report_date(accounting_mode), account_ids=account_ids, open_accounts_only=True,
            ),
            convert, convert_latest,
            await service.active_rule_ids(session, workspace_id),
            budget_plan=budget_plan,
            skip_row=await service.manual_payment_matcher(session, workspace_id, convert_latest, account_ids),
            user_id=self.user_id,
            convert_today=convert_today,
        )
        self.explanation = result.explanation
        if account_ids is not None and self.settings.method == "fixed":
            result.explanation.placement = "apart"
            return
        total = ZERO
        for day, amount in result.daily.items():
            if today < day <= end and amount:
                add_flow(day, float(amount), False)
                add_balance_flow(day, float(amount), False)
                total += amount
        if total:
            entry = cat_totals.setdefault((_BASELINE_KEY, "expenses"), {**_BASELINE_INFO, "value": 0.0})
            entry["value"] += float(total)
        if result.explanation.months_used:
            first = result.explanation.window_from
            if first:
                start = date.fromisoformat(f"{first}-01")
                self.lookback_days = max((today - start).days, 1)

    async def explain_securo(
        self, session: AsyncSession, workspace_id: uuid.UUID, currency: str, lookback_days: int, today: date,
    ) -> None:
        if self.baseline and not self.layered and self.settings.has_exclusions:
            self.explanation = await service.securo_explanation(
                session, workspace_id, self.settings, currency, lookback_days, today, only_if_changed=True,
            )

    def attach(self, response):
        """The response with the explanation when F-003 changed the number; upstream's otherwise."""
        if self.explanation is None:
            return response
        if self.layered and self.lookback_days is not None:
            meta = response.meta.model_copy(update={"baseline_lookback_days": self.lookback_days})
            response = response.model_copy(update={"meta": meta})
        data = response.model_dump()
        budget = data.pop("budget_forecast", None)
        if budget is not None:
            return CashFlowBudgetEstimateResponse(
                **data, budget_forecast=budget, discretionary_estimate=self.explanation,
            )
        return CashFlowEstimateResponse(**data, discretionary_estimate=self.explanation)


@dataclass
class PredictiveEstimate:
    settings: service.Settings
    include: bool
    daily: dict[date, Decimal] = field(default_factory=dict)
    explanation: Optional[DiscretionaryEstimateExplanation] = None
    unconverted_currencies: set[str] = field(default_factory=set)

    @classmethod
    async def start(cls, session: AsyncSession, workspace_id: uuid.UUID, include: bool) -> "PredictiveEstimate":
        settings = await service.load_settings(session, workspace_id) if include else service.Settings()
        return cls(settings=settings, include=include)

    @property
    def layered(self) -> bool:
        return self.include and self.settings.chosen

    def reportable(self, workspace_id: uuid.UUID, upstream):
        """The burn's per-transaction amounts: upstream's subquery, without what is left out and without the
        categories a provision projects (#99: what its month has left already counts)."""
        if self.settings.has_exclusions or self.settings.provision_category_ids:
            return service.reportable_amounts(workspace_id, self.settings.provision_category_ids)
        return upstream(workspace_id)

    async def build(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        user_id: Optional[uuid.UUID],
        today: date,
        end_date: date,
        base_currency: str,
        left_out: set,
        manual_recurring_ids: set,
        detected_items: list,
        manual_rules: list,
        is_manual_bill_payment: Callable[[str, Decimal, dict], bool],
        normalize: Callable[[str], str],
        convert_or_none,
        outflow_direction: Any,
    ) -> None:
        """The chosen method's spending per day, from tomorrow, on the forecast's own scope."""
        if not self.include:
            return
        if not self.layered:
            if self.settings.has_exclusions:
                self.explanation = await service.securo_explanation(
                    session, workspace_id, self.settings, base_currency, PREDICTIVE_SECURO_DAYS, today,
                    only_if_changed=True,
                )
            return

        async def convert(amount: Decimal, amount_primary: Optional[Decimal], currency: str, on: date):
            converted, _ = await convert_or_none(session, amount, currency, base_currency, on, allow_fetch=False)
            return converted

        async def convert_latest(amount: Decimal, currency: str):
            converted, _ = await convert_or_none(session, amount, currency, base_currency, today)
            return converted

        async def convert_today(amount: Decimal, currency: str):
            converted, _ = await convert_or_none(session, amount, currency, base_currency, today, allow_fetch=False)
            return converted

        detected_keys = {
            item.normalized_key.lower() for item in detected_items if item.direction == outflow_direction
        }

        def skip_row(name: str, amount: Decimal) -> bool:
            # The burn's own exclusions: merchants the detector schedules, unlinked payments of a manual rule.
            key = normalize(name).lower()
            return key in detected_keys or any(is_manual_bill_payment(key, amount, rule) for rule in manual_rules)

        budget_plan = None
        if self.settings.method == "budgets" and user_id is not None:
            budget_plan = await _budget_plan_in(session, workspace_id, user_id, today, end_date, base_currency, convert_latest)
        result = await service.build_plan(
            session, workspace_id, self.settings, today, end_date, base_currency,
            service.HistoryScope(exclude_account_ids=left_out),
            convert, convert_latest, await service.active_rule_ids(session, workspace_id, manual_recurring_ids),
            skip_row=skip_row,
            user_id=user_id,
            convert_today=convert_today,
        )
        self.daily = dict(result.daily)
        if budget_plan is not None:
            for day, amount in budget_plan.items():
                self.daily[day] = self.daily.get(day, ZERO) + amount
            result.explanation.total = sum(self.daily.values(), ZERO)
            result.explanation.budgets_in_view = True
        self.explanation = result.explanation
        self.unconverted_currencies = result.unconverted_currencies

    def day(self, sim_date: date, upstream_burn: Decimal) -> Decimal:
        if self.layered:
            return self.daily.get(sim_date, ZERO)
        return upstream_burn

    def attach(self, response):
        if self.explanation is None:
            return response
        return CashflowForecastEstimateResponse(**response.model_dump(), discretionary_estimate=self.explanation)


async def _budget_plan_in(session, workspace_id, user_id, today, end_date, base_currency, convert_latest):
    """The remaining budgets per day (F-002), in the forecast's currency."""
    from app.fork.budget_forecast_service import build_budget_forecast
    from app.models.user import User

    # Planned to the month's end, as the Cash Flow does, then cut at the horizon: a month the horizon
    # ends inside keeps its daily rate instead of fitting the whole remaining into fewer days.
    plan = await build_budget_forecast(session, workspace_id, user_id, today, month_end(end_date.replace(day=1)))
    user = await session.get(User, user_id)
    currency = user.primary_currency if user else base_currency
    daily: dict[date, Decimal] = {}
    for day, amount in plan.daily.items():
        if day > end_date:
            continue
        if currency == base_currency:
            daily[day] = amount
            continue
        converted = await convert_latest(amount, currency)
        if converted is not None:
            daily[day] = converted
    return daily


def _report_date(accounting_mode: str):
    """The date upstream's estimate files a row under (`_get_baseline_projection`)."""
    from sqlalchemy import func

    from app.models.transaction import Transaction

    movement = Transaction.effective_date if accounting_mode == "accrual" else Transaction.date
    return func.coalesce(Transaction.reporting_date_override, movement)
