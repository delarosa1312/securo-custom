"""Which currencies of a report have no stored exchange rate (D-049, #152).

A total in the primary currency never counts a foreign amount 1:1. The SQL helpers in
`_query_filters` and the Python sums leave such rows out and name their currency; reports built on
balance walks (the ledger, the month flow) keep their balance estimate and use `missing_currencies`
to name the same currencies, so every report flags a missing rate the same way.
"""
from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.fx_rate_service import _resolve_rate


def code(currency: Optional[str]) -> str:
    return (currency or "").strip().upper()


async def missing_currencies(session: AsyncSession, currencies: Iterable[Optional[str]], primary: str) -> list[str]:
    """The currencies (upper case, sorted) with no rate to `primary`; the primary itself is never missing."""
    target = code(primary)
    out = []
    for currency in sorted({code(c) for c in currencies if c} - {target}):
        if await _resolve_rate(session, currency, target, None) is None:
            out.append(currency)
    return out
