"""Response bodies of the fork dashboard views (issue #98): REST and MCP return the same shape.

Money is a float rounded to the cent in the viewer's currency unless a field says otherwise, as the
upstream dashboard endpoints answer.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.fork.account_projection import AccountBalances, group_of
from app.fork.category_breakdown import Breakdown, CategoryLine
from app.fork.month_flow import Day, Figures, MonthFlow
from app.fork.upcoming_items import DirectionTotals, Item, Upcoming


def _f(value) -> float:
    return round(float(value or 0), 2)


class AccountBalanceRow(BaseModel):
    id: uuid.UUID
    name: str
    display_name: Optional[str] = None
    type: str
    currency: str
    group: Literal["available", "reserved", "other"]
    include_in_available: bool
    connected: bool
    confirmed: float  # account currency
    pending: float  # pending and future-dated rows to the end of the month, account currency
    scheduled: float  # recurring occurrences to the end of the month, account currency
    projected: float  # account currency
    confirmed_primary: float
    projected_primary: float
    fx_fallback: bool


class BalanceFigure(BaseModel):
    confirmed: float
    projected: float


class AccountBalancesTotals(BaseModel):
    confirmed: float
    projected: float
    available: BalanceFigure
    reserved: BalanceFigure
    other: BalanceFigure
    open_invoices: float  # projected only, all accounts only
    unassigned: float  # rules without an account, projected only
    assets: float  # asset values in both figures, all accounts only (as the dashboard card)
    fx_fallback: bool


class AccountBalancesRead(BaseModel):
    month: str
    currency: str
    confirmed_on: date  # today, or the month's last day once it has passed (closed)
    confirmed_kind: Literal["today", "closed"]
    projected_on: date
    has_projection: bool
    accounts: list[AccountBalanceRow]
    totals: AccountBalancesTotals


def account_balances_read(result: AccountBalances) -> AccountBalancesRead:
    t = result.totals
    return AccountBalancesRead(
        month=result.month.strftime("%Y-%m"),
        currency=result.primary_currency,
        confirmed_on=result.cutoff,
        # Only a month that has passed has no projection: its figure is that month's closing balance.
        confirmed_kind="today" if result.has_projection else "closed",
        projected_on=result.projected_on,
        has_projection=result.has_projection,
        accounts=[
            AccountBalanceRow(
                id=row.account.id,
                name=row.account.name,
                display_name=row.account.display_name,
                type=row.account.type,
                currency=row.account.currency,
                group=group_of(row.account),
                include_in_available=row.account.include_in_available is not False,
                connected=row.account.connection_id is not None,
                confirmed=_f(row.confirmed),
                pending=_f(row.pending),
                scheduled=_f(row.scheduled),
                projected=_f(row.projected),
                confirmed_primary=_f(row.confirmed_primary),
                projected_primary=_f(row.projected_primary),
                fx_fallback=row.fx_fallback,
            )
            for row in result.rows
        ],
        totals=AccountBalancesTotals(
            confirmed=_f(t.confirmed),
            projected=_f(t.projected),
            available=BalanceFigure(confirmed=_f(t.by_group["available"][0]), projected=_f(t.by_group["available"][1])),
            reserved=BalanceFigure(confirmed=_f(t.by_group["reserved"][0]), projected=_f(t.by_group["reserved"][1])),
            other=BalanceFigure(confirmed=_f(t.by_group["other"][0]), projected=_f(t.by_group["other"][1])),
            open_invoices=_f(t.claims),
            unassigned=_f(t.unassigned),
            assets=_f(t.assets),
            fx_fallback=t.fx_fallback,
        ),
    )


class UpcomingItemRead(BaseModel):
    kind: str
    date: date
    description: str
    amount: float
    currency: str
    amount_primary: Optional[float] = None
    direction: Literal["payable", "receivable"]
    transfer: Optional[Literal["in", "out", "internal"]] = None
    counts: bool
    overdue: bool
    bucket: str
    id: Optional[uuid.UUID] = None
    recurring_id: Optional[uuid.UUID] = None
    account_id: Optional[uuid.UUID] = None
    account_name: Optional[str] = None
    counterpart_account_id: Optional[uuid.UUID] = None
    counterpart_account_name: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    category_name: Optional[str] = None
    category_icon: Optional[str] = None
    category_color: Optional[str] = None
    status: Optional[str] = None
    frequency: Optional[str] = None
    installment_number: Optional[int] = None
    total_installments: Optional[int] = None
    invoice_id: Optional[uuid.UUID] = None
    provision_used: Optional[float] = None  # #99


class UpcomingTotals(BaseModel):
    total: float
    overdue: float
    count: int
    by_bucket: dict[str, float]


class UpcomingRead(BaseModel):
    month: str
    currency: str
    start: date
    end: date
    today: date
    payables: UpcomingTotals
    receivables: UpcomingTotals
    net: float  # receivables - payables
    internal_transfers: float  # between two selected accounts, both legs counted: listed, not in either total
    fx_adjustment: float  # "Exchange rate adjustment": what the items move the balance by, less their shown amounts
    unconverted_currencies: list[str]
    item_count: int  # every item, before ``limit``
    items: list[UpcomingItemRead]


def _totals(t: DirectionTotals) -> UpcomingTotals:
    return UpcomingTotals(
        total=_f(t.total), overdue=_f(t.overdue), count=t.count, by_bucket={k: _f(v) for k, v in t.by_bucket.items()},
    )


def _item(i: Item) -> UpcomingItemRead:
    return UpcomingItemRead(
        kind=i.kind, date=i.date, description=i.description, amount=_f(i.amount), currency=i.currency,
        amount_primary=None if i.amount_primary is None else _f(i.amount_primary), direction=i.direction,
        transfer=i.transfer, counts=i.counts, overdue=i.overdue, bucket=i.bucket, id=i.id,
        recurring_id=i.recurring_id, account_id=i.account_id, account_name=i.account_name,
        counterpart_account_id=i.counterpart_account_id, counterpart_account_name=i.counterpart_account_name,
        category_id=i.category_id, category_name=i.category_name, category_icon=i.category_icon,
        category_color=i.category_color, status=i.status, frequency=i.frequency,
        installment_number=i.installment_number, total_installments=i.total_installments, invoice_id=i.invoice_id,
        provision_used=None if i.provision_used is None else _f(i.provision_used),
    )


def upcoming_read(result: Upcoming, direction: Optional[str] = None, limit: Optional[int] = None) -> UpcomingRead:
    items = [i for i in result.items if direction is None or i.direction == direction]
    return UpcomingRead(
        month=result.month.strftime("%Y-%m"),
        currency=result.primary_currency,
        start=result.start,
        end=result.end,
        today=result.today,
        payables=_totals(result.payables),
        receivables=_totals(result.receivables),
        net=_f(result.net),
        internal_transfers=_f(result.internal_transfers),
        fx_adjustment=_f(result.fx_adjustment),
        unconverted_currencies=result.unconverted_currencies,
        item_count=len(items),
        items=[_item(i) for i in (items[:limit] if limit else items)],
    )


class FlowFigures(BaseModel):
    income: float
    expenses: float
    net: float
    transfers_in: float
    transfers_out: float
    internal_transfers: float
    other: float


class FlowMovement(BaseModel):
    description: str
    amount: float
    kind: str
    transfer: Optional[str] = None
    account_name: Optional[str] = None
    id: Optional[uuid.UUID] = None
    recurring_id: Optional[uuid.UUID] = None


class FlowDay(BaseModel):
    date: date
    balance: float
    projected: bool
    income: float
    expenses: float
    transfers_in: float
    transfers_out: float
    movements: list[FlowMovement]


class MonthFlowRead(BaseModel):
    month: str
    currency: str
    today: date
    opening: float
    closing: float
    confirmed_balance: float
    confirmed_on: date
    confirmed: FlowFigures
    projected: FlowFigures
    fx_adjustment: float
    lowest: Optional[FlowDay] = None
    first_negative: Optional[date] = None
    days: list[FlowDay]
    unconverted_currencies: list[str] = Field(default_factory=list)
    fx_fallback: bool = False


def _figures(f: Figures) -> FlowFigures:
    return FlowFigures(
        income=_f(f.income), expenses=_f(f.expenses), net=_f(f.net), transfers_in=_f(f.transfers_in),
        transfers_out=_f(f.transfers_out), internal_transfers=_f(f.internal_transfers), other=_f(f.other),
    )


def _day(d: Day, movements: bool = True) -> FlowDay:
    return FlowDay(
        date=d.date, balance=_f(d.balance), projected=d.projected, income=_f(d.income), expenses=_f(d.expenses),
        transfers_in=_f(d.transfers_in), transfers_out=_f(d.transfers_out),
        movements=[
            FlowMovement(
                description=m.description, amount=_f(m.amount), kind=m.kind, transfer=m.transfer,
                account_name=m.account_name, id=m.id, recurring_id=m.recurring_id,
            )
            for m in d.movements
        ] if movements else [],
    )


def month_flow_read(result: MonthFlow, movements: bool = True) -> MonthFlowRead:
    return MonthFlowRead(
        month=result.month.strftime("%Y-%m"),
        currency=result.currency,
        today=result.today,
        opening=_f(result.opening),
        closing=_f(result.closing),
        confirmed_balance=_f(result.confirmed_balance),
        confirmed_on=result.confirmed_on,
        confirmed=_figures(result.confirmed),
        projected=_figures(result.projected),
        fx_adjustment=_f(result.fx_adjustment),
        lowest=_day(result.lowest, movements=False) if result.lowest else None,
        first_negative=result.first_negative,
        days=[_day(d, movements) for d in result.days],
        unconverted_currencies=result.unconverted_currencies,
        fx_fallback=bool(result.unconverted_currencies),
    )


class CategoryLineRead(BaseModel):
    category_id: Optional[uuid.UUID] = None
    name: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    confirmed: float
    projected: float


class CategoryBreakdownRead(BaseModel):
    month: str
    currency: str
    income: list[CategoryLineRead]
    expenses: list[CategoryLineRead]
    income_total: BalanceFigure
    expenses_total: BalanceFigure
    unconverted_currencies: list[str] = Field(default_factory=list)
    fx_fallback: bool = False


def _line(line: CategoryLine) -> CategoryLineRead:
    return CategoryLineRead(
        category_id=line.category_id, name=line.name, icon=line.icon, color=line.color,
        confirmed=_f(line.confirmed), projected=_f(line.projected),
    )


def category_breakdown_read(result: Breakdown) -> CategoryBreakdownRead:
    return CategoryBreakdownRead(
        month=result.month.strftime("%Y-%m"),
        currency=result.currency,
        income=[_line(x) for x in result.income],
        expenses=[_line(x) for x in result.expenses],
        income_total=BalanceFigure(confirmed=_f(result.total("income", "confirmed")), projected=_f(result.total("income", "projected"))),
        expenses_total=BalanceFigure(confirmed=_f(result.total("expenses", "confirmed")), projected=_f(result.total("expenses", "projected"))),
        unconverted_currencies=result.unconverted_currencies,
        fx_fallback=bool(result.unconverted_currencies),
    )
