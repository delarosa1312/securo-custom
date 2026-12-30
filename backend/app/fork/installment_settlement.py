"""#121 (D-042): settle a recognized installment purchase, flag stale pending parcels, stop a detected payment.

- ``settle`` marks a purchase recognized in Securo as paid off (``settled_at``) and may store the purchase total the
  user gave; the forecast then projects no more parcels of it. No row is read for it, none is changed.
- ``stale_pending`` lists pending parcels still to come (dated after today, not marked paid) of a purchase that is
  settled, or whose posted payments reach the total the user gave. Nothing is inferred without one of the two: a
  purchase with only a marker is never called paid. ``cancel_stale`` deletes exactly the parcels the user confirmed,
  through the same cancellation the screen and MCP use; posted parcels are never touched.
- ``suppress`` stops projecting one detected pattern ("Stop projecting this"); the history and every other pattern
  stay as they are. Shared by the REST routes and the MCP tool.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import installment_lifecycle as lifecycle
from app.fork import installment_recognition as recognition
from app.fork import transaction_delete as deletion
from app.fork.models import RecognizedInstallmentSeries, SuppressedDetectedPattern
from app.fork.transaction_delete_actions import apply_cancel
from app.models.transaction import Transaction

NOT_STALE = "These parcels are no longer the pending parcels of a settled purchase; preview again"
NOTHING_STALE = "This purchase has no pending parcel still to come to cancel"
ALREADY_SETTLED = "This purchase is already settled"
NOT_SETTLED = "This purchase is not settled"
UNDONE_OR_UNKNOWN = recognition.NOT_RECOGNIZED


class SettlementRefused(ValueError):
    """A refusal with a code the screen translates."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def direction_of(value: Any) -> str:
    return str(getattr(value, "value", value))


async def _record(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID, *, lock: bool = False):
    query = select(RecognizedInstallmentSeries).where(
        RecognizedInstallmentSeries.workspace_id == workspace_id,
        RecognizedInstallmentSeries.series_id == series_id,
        RecognizedInstallmentSeries.undone_at.is_(None),
    )
    record = (await session.execute(query.with_for_update() if lock else query)).scalar_one_or_none()
    if record is None:
        raise SettlementRefused(recognition.NOT_RECOGNIZED, "not_recognized")
    return record


async def _parcels(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID) -> list[Transaction]:
    return list((await session.execute(
        select(Transaction)
        .where(Transaction.workspace_id == workspace_id, Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number, Transaction.date, Transaction.id)
        .execution_options(populate_existing=True)
    )).scalars().all())


def _paid(rows: list[Transaction]) -> Decimal:
    return sum((row.amount for row in rows if row.status == "posted"), Decimal("0"))


def _view(record: RecognizedInstallmentSeries, rows: list[Transaction]) -> dict[str, Any]:
    """Why a series is settled for the forecast and its pending parcels still to come (the stale ones), or neither."""
    today = app_today()
    paid = _paid(rows)
    reason = None
    if record.settled_at is not None:
        reason = "settled"
    elif record.known_total is not None and paid >= record.known_total:
        reason = "paid_to_total"
    stale = lifecycle.still_to_come(rows, today) if reason else []
    return {
        "series_id": str(record.series_id),
        "settled": record.settled_at is not None,
        "settled_at": record.settled_at.isoformat() if record.settled_at else None,
        "known_total": record.known_total,
        "paid_amount": paid,
        "reason": reason,
        "stale": [
            {"id": str(row.id), "installment_number": row.installment_number, "date": row.date.isoformat(),
             "amount": row.amount, "description": row.description}
            for row in stale
        ],
        "cancel_body": {"transaction_ids": [str(row.id) for row in stale]} if stale else None,
    }


async def settlement_state(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every series recognized here that is settled or paid up to its total, with its stale pending parcels. Reads only."""
    records = (await session.execute(
        select(RecognizedInstallmentSeries).where(
            RecognizedInstallmentSeries.workspace_id == workspace_id,
            RecognizedInstallmentSeries.undone_at.is_(None),
        ).order_by(RecognizedInstallmentSeries.created_at, RecognizedInstallmentSeries.id)
    )).scalars().all()
    out = []
    for record in records:
        view = _view(record, await _parcels(session, workspace_id, record.series_id))
        if view["reason"]:
            out.append(view)
    return out


async def settle(
    session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID, purchase_total: Decimal | None = None
) -> dict[str, Any]:
    """Mark the series settled (and store the total given). Only the series record changes."""
    if purchase_total is not None and purchase_total <= 0:
        raise SettlementRefused("The purchase total must be above zero", "invalid")
    try:
        record = await _record(session, workspace_id, series_id, lock=True)
        if record.settled_at is not None and purchase_total is None:
            raise SettlementRefused(ALREADY_SETTLED, "already_settled")
        if record.settled_at is None:
            record.settled_at = datetime.now(timezone.utc)
        if purchase_total is not None:
            record.known_total = purchase_total
        await session.commit()
    except ValueError:
        await session.rollback()
        raise
    await session.refresh(record)
    return {**_view(record, await _parcels(session, workspace_id, series_id)), "applied": True}


async def unsettle(
    session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID, clear_total: bool = False
) -> dict[str, Any]:
    try:
        record = await _record(session, workspace_id, series_id, lock=True)
        if record.settled_at is None and not (clear_total and record.known_total is not None):
            raise SettlementRefused(NOT_SETTLED, "not_settled")
        record.settled_at = None
        if clear_total:
            record.known_total = None
        await session.commit()
    except ValueError:
        await session.rollback()
        raise
    await session.refresh(record)
    return {**_view(record, await _parcels(session, workspace_id, series_id)), "applied": True}


async def preview_stale(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID) -> dict[str, Any]:
    record = await _record(session, workspace_id, series_id)
    return _view(record, await _parcels(session, workspace_id, series_id))


async def cancel_stale(
    session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID, transaction_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """Delete exactly the stale pending parcels the user confirmed. Refused when the set differs now."""
    wanted = set(transaction_ids)
    if not wanted or len(wanted) != len(transaction_ids):
        raise SettlementRefused(NOT_STALE, "changed")
    view = await preview_stale(session, workspace_id, series_id)
    current = {uuid.UUID(item["id"]) for item in view["stale"]}
    if not current:
        raise SettlementRefused(NOTHING_STALE, "nothing_stale")
    if current != wanted:
        raise SettlementRefused(NOT_STALE, "changed")
    try:
        done = await apply_cancel(session, workspace_id, sorted(wanted, key=str)[0], sorted(wanted, key=str))
    except deletion.DeleteRefused as exc:
        raise SettlementRefused(str(exc), "refused") from exc
    return {"series_id": str(series_id), "cancelled": True, **done}


async def settled_series_among(
    session: AsyncSession, workspace_id: uuid.UUID, series_ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    """Those series the forecast treats as paid off: settled, or posted payments reach the total the user gave."""
    if not series_ids:
        return set()
    records = (await session.execute(
        select(RecognizedInstallmentSeries).where(
            RecognizedInstallmentSeries.workspace_id == workspace_id,
            RecognizedInstallmentSeries.series_id.in_(series_ids),
            RecognizedInstallmentSeries.undone_at.is_(None),
        )
    )).scalars().all()
    out = set()
    for record in records:
        if record.settled_at is not None:
            out.add(record.series_id)
        elif record.known_total is not None:
            if _paid(await _parcels(session, workspace_id, record.series_id)) >= record.known_total:
                out.add(record.series_id)
    return out


# ---------------------------------------------------------------------------
# Stop projecting a detected pattern
# ---------------------------------------------------------------------------


def pattern_of(name: str, direction: Any) -> tuple[str, str]:
    """What a stopped pattern is compared by. Upstream's detector spells a merchant's key with other spacing since
    v0.28.0, so a pattern stopped before it is still found (#172)."""
    from app.services.recurring_detector_service import merchant_key

    return merchant_key(name), direction_of(direction)


async def suppressed_patterns(session: AsyncSession, workspace_id: uuid.UUID) -> set[tuple[str, str]]:
    return {pattern_of(key, direction) for key, direction in await suppressed_keys(session, workspace_id)}


async def suppressed_keys(session: AsyncSession, workspace_id: uuid.UUID) -> set[tuple[str, str]]:
    rows = (await session.execute(
        select(SuppressedDetectedPattern.normalized_key, SuppressedDetectedPattern.direction)
        .where(SuppressedDetectedPattern.workspace_id == workspace_id)
    )).all()
    return {(key.lower(), direction) for key, direction in rows}


async def list_suppressed(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(SuppressedDetectedPattern)
        .where(SuppressedDetectedPattern.workspace_id == workspace_id)
        .order_by(SuppressedDetectedPattern.normalized_key, SuppressedDetectedPattern.direction)
    )).scalars().all()
    return [
        {"id": str(row.id), "normalized_key": row.normalized_key, "direction": row.direction,
         "created_at": row.created_at.isoformat() if row.created_at else None}
        for row in rows
    ]


async def suppress(session: AsyncSession, workspace_id: uuid.UUID, key: str, direction: str) -> dict[str, Any]:
    key = key.strip().lower()
    if not key or direction not in ("inflow", "outflow"):
        raise SettlementRefused("A pattern key and a direction (inflow or outflow) are required", "invalid")
    if (key, direction) not in await suppressed_keys(session, workspace_id):
        session.add(SuppressedDetectedPattern(workspace_id=workspace_id, normalized_key=key, direction=direction))
        try:
            await session.commit()
        except IntegrityError:  # a double submit: the other one stored it
            await session.rollback()
    return {"normalized_key": key, "direction": direction, "suppressed": True}


async def unsuppress(session: AsyncSession, workspace_id: uuid.UUID, key: str, direction: str) -> dict[str, Any]:
    await session.execute(delete(SuppressedDetectedPattern).where(
        SuppressedDetectedPattern.workspace_id == workspace_id,
        SuppressedDetectedPattern.normalized_key == key.strip().lower(),
        SuppressedDetectedPattern.direction == direction,
    ))
    await session.commit()
    return {"normalized_key": key.strip().lower(), "direction": direction, "suppressed": False}
