"""#28 (D-026): recognize installment purchases among imported rows, preview first, applied one series at a time.

Rows from a file import or the migration keep their parcel in the text ("PARC 03/10", a note "Parcela (...): 3/10").
The preview groups such rows of one account, one purchase text, one count, type and currency into runs a month
apart, and lists each run with what it knows: the count the export names, the parcels recorded, those after the last
recorded and what they add up to. Applying one run sets the installment fields and a new series id on exactly those
rows; nothing else on them changes and no row is created. A run that repeats a parcel already in a series is shown
and refused. Undo clears what applying set.

Never proposed: rows already in a series or carrying a parcel number, synchronized rows, transfers, rows without a
marker. Shared by the REST routes (`app/fork/api/installment_recognition.py`) and the MCP tool
(`mcp_server/tools/fork_installment_recognition.py`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import installment_markers as markers
from app.fork.models import RecognizedInstallmentSeries
from app.models.account import Account
from app.models.transaction import Transaction

APPLY_ENDPOINT = "/api/installments/recognition/apply"
CHANGED = "These rows changed since the preview, or are no longer one purchase; preview again"
DUPLICATE = "A parcel here is already in an installment purchase in Securo; applying would count it twice"
NOT_RECOGNIZED = "Not a series recognized here"


@dataclass
class _Run:
    rows: list[Transaction] = field(default_factory=list)
    found: list[markers.Marker] = field(default_factory=list)

    @property
    def count(self) -> int:
        return self.found[0].count


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= max(abs(b) * Decimal(markers.AMOUNT_SHARE), Decimal(markers.AMOUNT_FLOOR))


def _fits(run: _Run, row: Transaction, found: markers.Marker) -> bool:
    last, last_found = run.rows[-1], run.found[-1]
    step = found.number - last_found.number
    if step < 1:
        return False
    days = (row.date - last.date).days
    return markers.STEP_MIN_DAYS * step <= days <= markers.STEP_MAX_DAYS * step and _close(row.amount, last.amount)


def _runs(rows: list[Transaction]) -> list[_Run]:
    """Each row joins the open run it continues (closest expected date first) or starts one."""
    groups: dict[tuple, list[tuple[Transaction, markers.Marker]]] = {}
    for row in rows:
        found = markers.find(row.description, row.notes)
        if found is None:
            continue
        key = (row.account_id, found.base, found.count, row.type, row.currency)
        groups.setdefault(key, []).append((row, found))
    runs: list[_Run] = []
    for members in groups.values():
        members.sort(key=lambda pair: (pair[0].date, pair[1].number, str(pair[0].id)))
        open_runs: list[_Run] = []
        for row, found in members:
            fitting = [run for run in open_runs if _fits(run, row, found)]
            if fitting:
                best = min(fitting, key=lambda run: abs((row.date - run.rows[-1].date).days - 30 * (found.number - run.found[-1].number)))
            else:
                best = _Run()
                open_runs.append(best)
            best.rows.append(row)
            best.found.append(found)
        runs.extend(open_runs)
    # A bare "3/10" alone may be a date or a size; a keyword or the note line names a parcel on its own.
    return [run for run in runs if len(run.rows) >= 2 or run.found[0].where != markers.BARE]


async def _pool(session: AsyncSession, workspace_id: uuid.UUID) -> list[Transaction]:
    result = await session.execute(
        select(Transaction)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.installment_series_id.is_(None),
            Transaction.installment_number.is_(None),
            Transaction.total_installments.is_(None),
            Transaction.source != "sync",
            Transaction.transfer_pair_id.is_(None),
            or_(
                Transaction.description.contains("/"),
                Transaction.description.ilike("%parc%"),
                Transaction.notes.ilike("%parc%"),
            ),
        )
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _duplicates(session: AsyncSession, workspace_id: uuid.UUID, run: _Run) -> list[dict[str, Any]]:
    """Parcels already in Securo (a bank's, or one created here) that are the same charge as one in this run."""
    numbers = [found.number for found in run.found]
    result = await session.execute(
        select(Transaction).where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id == run.rows[0].account_id,
            Transaction.total_installments == run.count,
            Transaction.installment_number.in_(numbers),
        )
    )
    out = []
    for existing in sorted(result.scalars().all(), key=lambda r: (r.installment_number, r.date, str(r.id))):
        for row, found in zip(run.rows, run.found):
            if (
                existing.installment_number == found.number
                and abs(existing.amount - row.amount) <= Decimal("0.01")
                and abs((existing.date - row.date).days) <= markers.DUPLICATE_DAYS
            ):
                out.append({"id": str(row.id), "installment_number": found.number, "existing_id": str(existing.id),
                            "existing_date": existing.date.isoformat(), "existing_description": existing.description})
    return out


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    last = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return date(year, month, min(day.day, last))


def figures(run: _Run) -> dict[str, Any]:
    """What the run says about the purchase. Parcels not recorded are estimated at the last parcel's amount."""
    numbers = [found.number for found in run.found]
    last_number, last = numbers[-1], run.rows[-1]
    recorded = sum((row.amount for row in run.rows), Decimal("0"))
    not_recorded = [n for n in range(1, run.count + 1) if n not in numbers]
    after_last = run.count - last_number
    return {
        "total_installments": run.count,
        "recorded_count": len(run.rows),
        "recorded_amount": recorded,
        "first_number": numbers[0],
        "last_number": last_number,
        "missing_before_last": [n for n in not_recorded if n < last_number],
        "remaining_count": after_last,
        "parcel_amount": last.amount,
        "remaining_amount": last.amount * after_last,
        "last_expected": _add_months(last.date, after_last).isoformat() if after_last else last.date.isoformat(),
        "estimated_total": recorded + last.amount * len(not_recorded),
        "total_is_estimate": bool(not_recorded),
    }


async def _account_names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    found = await session.execute(select(Account.id, Account.name).where(Account.id.in_(ids)))
    return {account_id: name for account_id, name in found.all()}


def _describe(run: _Run, accounts: dict[uuid.UUID, str], duplicates: list[dict[str, Any]]) -> dict[str, Any]:
    first = run.rows[0]
    ids = [str(row.id) for row in run.rows]
    return {
        "account_id": str(first.account_id),
        "account": accounts.get(first.account_id),
        "description": first.description,
        "type": first.type,
        "currency": first.currency,
        **figures(run),
        "parcels": [
            {"id": str(row.id), "date": row.date.isoformat(), "description": row.description, "amount": row.amount,
             "status": row.status, "source": row.source, "installment_number": found.number, "marker": found.where}
            for row, found in zip(run.rows, run.found)
        ],
        "duplicates": duplicates,
        "refusal": DUPLICATE if duplicates else None,
        "apply_body": {"transaction_ids": ids},
    }


async def _recognized(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    records = (
        await session.execute(
            select(RecognizedInstallmentSeries)
            .where(RecognizedInstallmentSeries.workspace_id == workspace_id)
            .order_by(RecognizedInstallmentSeries.created_at.desc(), RecognizedInstallmentSeries.id)
        )
    ).scalars().all()
    if not records:
        return []
    rows = (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.installment_series_id.in_([record.series_id for record in records]),
            )
            .order_by(Transaction.installment_number, Transaction.date)
        )
    ).scalars().all()
    by_series: dict[uuid.UUID, list[Transaction]] = {}
    for row in rows:
        if row.installment_series_id is not None:
            by_series.setdefault(row.installment_series_id, []).append(row)
    accounts = await _account_names(session, {row.account_id for row in rows})
    out = []
    for record in records:
        parcels = by_series.get(record.series_id, [])
        if not parcels:
            continue
        first = parcels[0]
        out.append({
            "series_id": str(record.series_id),
            "account": accounts.get(first.account_id),
            "description": first.description,
            "currency": first.currency,
            "total_installments": first.total_installments,
            "installment_total_amount": first.installment_total_amount,
            "recorded_count": len(parcels),
            "numbers": [row.installment_number for row in parcels],
            "recognized_at": record.created_at.isoformat() if record.created_at else None,
        })
    return out


async def preview(session: AsyncSession, workspace_id: uuid.UUID) -> dict[str, Any]:
    """Every candidate run and every series recognized so far. Reads only."""
    runs = _runs(await _pool(session, workspace_id))
    accounts = await _account_names(session, {run.rows[0].account_id for run in runs})
    candidates = [_describe(run, accounts, await _duplicates(session, workspace_id, run)) for run in runs]
    candidates.sort(key=lambda c: (c["account"] or "", c["description"].casefold(), c["parcels"][0]["date"]))
    return {"candidates": candidates, "recognized": await _recognized(session, workspace_id),
            "apply_endpoint": APPLY_ENDPOINT, "as_of": app_today().isoformat()}


async def apply(session: AsyncSession, workspace_id: uuid.UUID, transaction_ids: list[uuid.UUID]) -> dict[str, Any]:
    """Turn exactly these rows into one series, when they still make one candidate run. Rolls back on a refusal."""
    wanted = set(transaction_ids)
    try:
        if not wanted or len(wanted) != len(transaction_ids):
            raise ValueError(CHANGED)
        # Lock the rows asked for, in a fixed order, so two applies of the same rows serialize.
        await session.execute(
            select(Transaction.id)
            .where(Transaction.workspace_id == workspace_id, Transaction.id.in_(wanted))
            .order_by(Transaction.id)
            .with_for_update()
        )
        run = next((r for r in _runs(await _pool(session, workspace_id)) if {row.id for row in r.rows} == wanted), None)
        if run is None:
            raise ValueError(CHANGED)
        duplicates = await _duplicates(session, workspace_id, run)
        if duplicates:
            raise ValueError(DUPLICATE)
        accounts = await _account_names(session, {run.rows[0].account_id})
        result = _describe(run, accounts, [])
        series_id = uuid.uuid4()
        total = result["estimated_total"]
        for row, found in zip(run.rows, run.found):
            row.installment_number = found.number
            row.total_installments = run.count
            row.installment_total_amount = total
            row.installment_series_id = series_id
        session.add(RecognizedInstallmentSeries(workspace_id=workspace_id, series_id=series_id))
        await session.commit()
    except ValueError:
        await session.rollback()
        raise
    return {**result, "applied": True, "series_id": str(series_id), "apply_body": None}


async def undo(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID) -> dict[str, Any]:
    """Clear what applying set on the series' rows, so they read as before and show in the preview again."""
    try:
        record = (
            await session.execute(
                select(RecognizedInstallmentSeries)
                .where(
                    RecognizedInstallmentSeries.workspace_id == workspace_id,
                    RecognizedInstallmentSeries.series_id == series_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if record is None:
            raise ValueError(NOT_RECOGNIZED)
        rows = (
            await session.execute(
                select(Transaction)
                .where(Transaction.workspace_id == workspace_id, Transaction.installment_series_id == series_id)
                .order_by(Transaction.id)
                .with_for_update()
            )
        ).scalars().all()
        for row in rows:
            row.installment_number = None
            row.total_installments = None
            row.installment_total_amount = None
            row.installment_series_id = None
        await session.execute(delete(RecognizedInstallmentSeries).where(RecognizedInstallmentSeries.id == record.id))
        await session.commit()
    except ValueError:
        await session.rollback()
        raise
    return {"undone": True, "series_id": str(series_id), "transaction_ids": sorted(str(row.id) for row in rows)}


async def keeps_own_figures(session: AsyncSession, series_id: uuid.UUID | None) -> bool:
    """A recognized series keeps the count and total the export named, as a bank series does."""
    if series_id is None:
        return False
    found = await session.execute(
        select(RecognizedInstallmentSeries.id).where(RecognizedInstallmentSeries.series_id == series_id)
    )
    return found.first() is not None


async def recognized_among(session: AsyncSession, series_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    if not series_ids:
        return set()
    found = await session.execute(
        select(RecognizedInstallmentSeries.series_id).where(RecognizedInstallmentSeries.series_id.in_(series_ids))
    )
    return set(found.scalars().all())
