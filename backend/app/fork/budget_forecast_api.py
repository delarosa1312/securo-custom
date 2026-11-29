"""Request checks for the budget-aware Cash Flow mode (F-002, issue #5) and the estimate (F-003, #9)."""
from __future__ import annotations

import uuid
from typing import Annotated, Optional

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import Field, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access_token_scopes import grants

BASELINE_CONFLICT = (
    "budget_forecast can be combined with baseline only when an estimate method is chosen "
    "(GET /api/forecast/settings)."
)
UPSTREAM_MAX_MONTHS = 12
MAX_MONTHS = 24

# Upstream's own `months` rule, so a request without the mode gets upstream's
# exact 422 body: the route accepts up to 24 only for the budget mode.
_upstream_months = TypeAdapter(Annotated[int, Field(ge=1, le=UPSTREAM_MAX_MONTHS)])


async def guard_cash_flow_request(
    request: Request,
    baseline: bool,
    budget_forecast: bool,
    session: Optional[AsyncSession] = None,
    workspace_id: Optional[uuid.UUID] = None,
) -> None:
    """Refuse what the request cannot have, before any work is done."""
    method = await _estimate_method(session, workspace_id) if baseline else "securo"
    if baseline and method == "budgets":
        # "Budgets only" as the estimate reads budget limits (F-003).
        _require_budget_scope(request)
    if not budget_forecast:
        raw = request.query_params.get("months")
        if raw is not None:
            try:
                _upstream_months.validate_python(raw)
            except ValidationError as exc:
                raise RequestValidationError(
                    [{**error, "loc": ("query", "months")} for error in exc.errors(include_url=False)]
                ) from None
        return
    if baseline and method == "securo":
        # Upstream's estimate replaces the rules with a mean of all income and spending; budgets on top
        # of it would count budgeted spending twice. A chosen method follows the layer rule instead.
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=BASELINE_CONFLICT)
    _require_budget_scope(request)


async def _estimate_method(session: Optional[AsyncSession], workspace_id: Optional[uuid.UUID]) -> str:
    if session is None or workspace_id is None:
        return "securo"
    from app.fork.discretionary_estimate_service import load_settings

    return (await load_settings(session, workspace_id)).method


def _require_budget_scope(request: Request) -> None:
    # The mode reads budget limits, so an access token needs `budgets:read`
    # as well as the `reports:read` the route already asked for.
    token = getattr(request.state, "access_token", None)
    if token is not None and not grants(token.scopes, "budgets:read"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This access token's scopes don't cover this request.",
        )
