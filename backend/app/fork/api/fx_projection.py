"""`GET /api/fx-rates/projection-rates` (#20): today's rate each foreign currency in view is projected at.

The Cash Flow, the calendar and the dashboard card show it in a line under the chart, so the rule behind
future amounts in another currency is on screen (docs/fork/PROJECTIONS.md). Empty when no foreign currency is
in view, and then the screens show nothing.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.fork.fx_projection_hooks import today_rates

router = APIRouter(prefix="/api/fx-rates", tags=["fx-rates"])


class ProjectionRate(BaseModel):
    currency: str
    rate: float  # 1 unit of `currency` in the primary currency


class ProjectionRates(BaseModel):
    date: date
    primary_currency: str
    rates: list[ProjectionRate]


@router.get("/projection-rates", response_model=ProjectionRates)
async def read_projection_rates(
    account_ids: Optional[list[uuid.UUID]] = Query(
        None, description="Limit to these accounts (an active collection); omitted = all"
    ),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    primary = ctx.user.primary_currency
    today, rates = await today_rates(session, ctx.workspace.id, primary, account_ids)
    return ProjectionRates(
        date=today,
        primary_currency=primary,
        rates=[ProjectionRate(currency=currency, rate=float(rate)) for currency, rate in rates],
    )
