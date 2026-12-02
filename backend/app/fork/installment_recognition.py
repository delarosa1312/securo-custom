"""#28 (D-026): recognize installment purchases among imported rows, preview first, applied one series at a time.

Rows from a file import or the migration keep their parcel in the text ("PARC 03/10", a note "Parcela (...): 3/10").
The preview groups such rows of one account, one purchase text, one count, type and currency into runs a month
apart, and lists each run with what it knows: the count the export names, the parcels recorded, those after the last
recorded and what they add up to. Applying one run sets the installment fields and a series id on exactly those rows;
nothing else on them changes and no row is created. A run that continues a purchase recognized before (the next
statement) is added to that series instead of starting a second one. A run that repeats a parcel already in Securo
is shown and refused. Undo clears what applying set.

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
CODES = {CHANGED: "changed", DUPLICATE: "duplicate", NOT_RECOGNIZED: "not_recognized"}


class RecognitionRefused(ValueError):
    """A refusal with a code the screen translates (CODES)."""

    @property
    def code(self) -> str:
        return CODES.get(str(self), "changed")


Key = tuple[uuid.UUID, str, int, str, str]


@dataclass
class _Run:
    rows: list[Transaction] = field(default_factory=list)
    found: list[markers.Marker] = field(default_factory=list)

    @property
    def count(self) -> int:
        return self.found[0].count

    @property
    def key(self) -> Key:
        first = self.rows[0]
        return (first.account_id, self.found[0].base, self.count, first.type, first.currency)

    @property
    def numbers(self) -> list[int]:
        return [found.number for found in self.found]


@dataclass
class _Series:
    """A series recognized before, with its rows in parcel order."""

    series_id: uuid.UUID
    created_at: Any
    rows: list[Transaction]
    key: Key | None


@dataclass
class _Candidate:
    run: _Run
    extends: _Series | None
    duplicates: list[dict[str, Any]]
    twin: bool = False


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
    groups: dict[Key, list[tuple[Transaction, markers.Marker]]] = {}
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
                best = min(
                    fitting,
                    key=lambda run: abs((row.date - run.rows[-1].date).days - 30 * (found.number - run.found[-1].number)),
                )
            else:
                best = _Run()
                open_runs.append(best)
            best.rows.append(row)
            best.found.append(found)
        runs.extend(open_runs)
    return runs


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
            or_(Transaction.description.ilike("%parc%"), Transaction.notes.ilike("%parc%")),
        )
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _series(session: AsyncSession, workspace_id: uuid.UUID) -> list[_Series]:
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
            .order_by(Transaction.installment_number, Transaction.date, Transaction.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    by_series: dict[uuid.UUID, list[Transaction]] = {}
    for row in rows:
        if row.installment_series_id is not None:
            by_series.setdefault(row.installment_series_id, []).append(row)
    out = []
    for record in records:
        parcels = by_series.get(record.series_id, [])
        key = None
        for row in parcels:
            found = markers.find(row.description, row.notes)
            if found is not None and row.total_installments == found.count:
                key = (row.account_id, found.base, found.count, row.type, row.currency)
                break
        out.append(_Series(record.series_id, record.created_at, parcels, key))
    return out


def _with_series(series: _Series, run: _Run) -> _Run:
    """The series' parcels and the run's together, in parcel order, to measure the purchase as one."""
    pairs = [
        (row, markers.Marker(row.installment_number or 0, run.count, markers.DESCRIPTION, run.found[0].base))
        for row in series.rows
    ] + list(zip(run.rows, run.found))
    pairs.sort(key=lambda pair: (pair[1].number, pair[0].date))
    return _Run([row for row, _ in pairs], [found for _, found in pairs])


def _held(row: Transaction, existing: Transaction, number: int) -> dict[str, Any]:
    return {"id": str(row.id), "installment_number": number, "existing_id": str(existing.id),
            "existing_date": existing.date.isoformat(), "existing_description": existing.description}


def _continues(run: _Run, recognized: list[_Series]) -> tuple[_Series | None, list[dict[str, Any]]]:
    """The recognized series this run is the next part of, or the parcels it repeats in one."""
    for series in recognized:
        if series.key != run.key or not series.rows or not _close(run.rows[0].amount, series.rows[-1].amount):
            continue
        held = {row.installment_number: row for row in series.rows}
        repeated = [
            _held(row, held[found.number], found.number)
            for row, found in zip(run.rows, run.found)
            if found.number in held
        ]
        if repeated:
            return None, repeated
        return series, []
    return None, []


async def _duplicates(session: AsyncSession, workspace_id: uuid.UUID, run: _Run) -> list[dict[str, Any]]:
    """Parcels already in Securo (a bank's, or one created here) that are the same charge as one in this run."""
    result = await session.execute(
        select(Transaction).where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id == run.rows[0].account_id,
            Transaction.total_installments == run.count,
            Transaction.installment_number.in_(run.numbers),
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
                out.append(_held(row, existing, found.number))
    return out


def _mark_twins(candidates: list[_Candidate]) -> None:
    """Two runs with a parcel of the same number and amount: likely one file imported twice."""
    for i, a in enumerate(candidates):
        for b in candidates[i + 1 :]:
            first_a, first_b = a.run.rows[0], b.run.rows[0]
            if (first_a.account_id, a.run.count, first_a.type, first_a.currency) != (
                first_b.account_id, b.run.count, first_b.type, first_b.currency
            ):
                continue
            amounts = {found.number: row.amount for row, found in zip(a.run.rows, a.run.found)}
            if any(amounts.get(found.number) == row.amount for row, found in zip(b.run.rows, b.run.found)):
                a.twin = b.twin = True


async def _candidates(session: AsyncSession, workspace_id: uuid.UUID) -> list[_Candidate]:
    recognized = await _series(session, workspace_id)
    out = []
    for run in _runs(await _pool(session, workspace_id)):
        extends, repeated = _continues(run, recognized)
        duplicates = repeated or await _duplicates(session, workspace_id, run)
        out.append(_Candidate(run, None if duplicates else extends, duplicates))
    _mark_twins(out)
    return out


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    last = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return date(year, month, min(day.day, last))


def figures(run: _Run) -> dict[str, Any]:
    """What the run says about the purchase. Parcels not recorded are estimated at the last parcel's amount."""
    numbers = run.numbers
    last_number, last = numbers[-1], run.rows[-1]
    recorded = sum((row.amount for row in run.rows), Decimal("0"))
    not_recorded = [n for n in range(1, run.count + 1) if n not in numbers]
    after_last = run.count - last_number
    return {
        "total_installments": run.count,
        "recorded_count": len(run.rows),
        "recorded_numbers": numbers,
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


def _describe(candidate: _Candidate, accounts: dict[uuid.UUID, str]) -> dict[str, Any]:
    run, extends = candidate.run, candidate.extends
    first = run.rows[0]
    whole = _with_series(extends, run) if extends else run
    return {
        "account_id": str(first.account_id),
        "account": accounts.get(first.account_id),
        "description": first.description,
        "type": first.type,
        "currency": first.currency,
        **figures(whole),
        "numbers": run.numbers,
        "parcels": [
            {"id": str(row.id), "date": row.date.isoformat(), "description": row.description, "amount": row.amount,
             "status": row.status, "source": row.source, "installment_number": found.number, "marker": found.where}
            for row, found in zip(run.rows, run.found)
        ],
        "extends_series_id": str(extends.series_id) if extends else None,
        "extends_numbers": [row.installment_number for row in extends.rows] if extends else [],
        "twin": candidate.twin,
        "duplicates": candidate.duplicates,
        "refusal": DUPLICATE if candidate.duplicates else None,
        "apply_body": {"transaction_ids": [str(row.id) for row in run.rows]},
    }


def _recognized(series: list[_Series], accounts: dict[uuid.UUID, str]) -> list[dict[str, Any]]:
    out = []
    for s in series:
        if not s.rows:
            continue
        first, last = s.rows[0], s.rows[-1]
        count = first.total_installments or 0
        last_number = last.installment_number or 0
        remaining = max(count - last_number, 0)
        out.append({
            "series_id": str(s.series_id),
            "account": accounts.get(first.account_id),
            "description": first.description,
            "currency": first.currency,
            "total_installments": first.total_installments,
            "installment_total_amount": first.installment_total_amount,
            "total_is_estimate": len(s.rows) < count,
            "recorded_count": len(s.rows),
            "numbers": [row.installment_number for row in s.rows],
            "last_number": last_number,
            "remaining_count": remaining,
            "remaining_amount": last.amount * remaining,
            "recognized_at": s.created_at.isoformat() if s.created_at else None,
        })
    return out


async def preview(session: AsyncSession, workspace_id: uuid.UUID) -> dict[str, Any]:
    """Every candidate run and every series recognized so far. Reads only."""
    candidates = await _candidates(session, workspace_id)
    series = await _series(session, workspace_id)
    accounts = await _account_names(
        session, {c.run.rows[0].account_id for c in candidates} | {s.rows[0].account_id for s in series if s.rows}
    )
    described = [_describe(c, accounts) for c in candidates]
    described.sort(key=lambda c: (c["account"] or "", c["description"].casefold(), c["parcels"][0]["date"]))
    return {"candidates": described, "recognized": _recognized(series, accounts),
            "apply_endpoint": APPLY_ENDPOINT, "as_of": app_today().isoformat()}


async def apply(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_ids: list[uuid.UUID],
    expected_total: Decimal | None = None,
) -> dict[str, Any]:
    """Turn exactly these rows into one series (or the next part of one recognized before), when they still make
    one candidate with the total the user saw. Rolls back on a refusal."""
    wanted = set(transaction_ids)
    try:
        if not wanted or len(wanted) != len(transaction_ids):
            raise RecognitionRefused(CHANGED)
        # The account first, so two applies on one account (twin runs, one file imported twice) take turns and the
        # second sees the first's parcels; then the rows, in a fixed order.
        account_ids = (
            await session.execute(
                select(Transaction.account_id)
                .where(Transaction.workspace_id == workspace_id, Transaction.id.in_(wanted))
                .distinct()
            )
        ).scalars().all()
        await session.execute(
            select(Account.id).where(Account.id.in_(account_ids)).order_by(Account.id).with_for_update()
        )
        await session.execute(
            select(Transaction.id)
            .where(Transaction.workspace_id == workspace_id, Transaction.id.in_(wanted))
            .order_by(Transaction.id)
            .with_for_update()
        )
        candidate = next(
            (c for c in await _candidates(session, workspace_id) if {row.id for row in c.run.rows} == wanted), None
        )
        if candidate is None:
            raise RecognitionRefused(CHANGED)
        if candidate.duplicates:
            raise RecognitionRefused(DUPLICATE)
        accounts = await _account_names(session, {candidate.run.rows[0].account_id})
        result = _describe(candidate, accounts)
        total = result["estimated_total"]
        if expected_total is not None and total != expected_total:
            raise RecognitionRefused(CHANGED)
        run, extends = candidate.run, candidate.extends
        series_id = extends.series_id if extends else uuid.uuid4()
        for row, found in zip(run.rows, run.found):
            row.installment_number = found.number
            row.total_installments = run.count
            row.installment_series_id = series_id
        for row in [*run.rows, *(extends.rows if extends else [])]:
            row.installment_total_amount = total
        if extends is None:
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
            raise RecognitionRefused(NOT_RECOGNIZED)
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


async def keeps_own_figures(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID | None) -> bool:
    """A recognized series keeps the count and total the export named, as a bank series does."""
    if series_id is None:
        return False
    found = await session.execute(
        select(RecognizedInstallmentSeries.id).where(
            RecognizedInstallmentSeries.workspace_id == workspace_id,
            RecognizedInstallmentSeries.series_id == series_id,
        )
    )
    return found.first() is not None


async def recognized_among(
    session: AsyncSession, workspace_id: uuid.UUID, series_ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    if not series_ids:
        return set()
    found = await session.execute(
        select(RecognizedInstallmentSeries.series_id).where(
            RecognizedInstallmentSeries.workspace_id == workspace_id,
            RecognizedInstallmentSeries.series_id.in_(series_ids),
        )
    )
    return set(found.scalars().all())
