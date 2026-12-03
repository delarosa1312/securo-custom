"""Fork dashboard views (issue #98): account balances, bills to pay and receive, month flow, categories.

Read-only, under upstream's `/api/dashboard` prefix (the `reports` token scope already covers it).
``account_ids`` omitted = every account; an empty selection is sent as ``none=true`` because a
query string cannot carry an empty list.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.fork.account_projection import projected_balances_by_account
from app.fork.category_breakdown import category_breakdown
from app.fork.dashboard_views_schemas import (
    AccountBalancesRead,
    CategoryBreakdownRead,
    MonthFlowRead,
    UpcomingRead,
    account_balances_read,
    category_breakdown_read,
    month_flow_read,
    upcoming_read,
)
from app.fork.month_flow import month_flow
from app.fork.upcoming_items import upcoming_items

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

_ACCOUNTS = Query(None, description="Only these accounts; omitted = every account")
_NONE = Query(False, description="No account selected: every figure is empty")


def _scope(account_ids: Optional[list[uuid.UUID]], none: bool) -> Optional[list[uuid.UUID]]:
    return [] if none else account_ids


@router.get("/account-balances", response_model=AccountBalancesRead)
async def read_account_balances(
    month: Optional[date] = Query(None),
    account_ids: Optional[list[uuid.UUID]] = _ACCOUNTS,
    none: bool = _NONE,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    result = await projected_balances_by_account(
        session, ctx.workspace.id, ctx.user.id, month, _scope(account_ids, none),
    )
    return account_balances_read(result)


@router.get("/upcoming", response_model=UpcomingRead)
async def read_upcoming(
    month: Optional[date] = Query(None),
    account_ids: Optional[list[uuid.UUID]] = _ACCOUNTS,
    none: bool = _NONE,
    direction: Optional[Literal["payable", "receivable"]] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=500, description="Items listed; totals always cover every item"),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    result = await upcoming_items(session, ctx.workspace.id, ctx.user.id, month, _scope(account_ids, none))
    return upcoming_read(result, direction, limit)


@router.get("/month-flow", response_model=MonthFlowRead)
async def read_month_flow(
    month: Optional[date] = Query(None),
    account_ids: Optional[list[uuid.UUID]] = _ACCOUNTS,
    none: bool = _NONE,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    result = await month_flow(session, ctx.workspace.id, ctx.user.id, month, _scope(account_ids, none))
    return month_flow_read(result)


@router.get("/categories", response_model=CategoryBreakdownRead)
async def read_category_breakdown(
    month: Optional[date] = Query(None),
    account_ids: Optional[list[uuid.UUID]] = _ACCOUNTS,
    none: bool = _NONE,
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    result = await category_breakdown(session, ctx.workspace.id, ctx.user.id, month, _scope(account_ids, none))
    return category_breakdown_read(result)
