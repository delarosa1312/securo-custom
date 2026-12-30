"""#28 (D-026): recognize installment purchases among imported rows, preview first, applied one series at a time.

Rows from a file import or the migration keep their parcel in the text ("PARC 03/10", a note "Parcela (...): 3/10").
The preview groups such rows of one account, one purchase text, one count, type and currency into runs a month
apart, and lists each run with what it knows: the count the export names, the parcels recorded, those after the last
recorded and what they add up to. Applying one run sets the installment fields and a series id on exactly those rows;
nothing else on them changes and no row is created. A run that continues a purchase recognized before (the next
statement) is added to that series instead of starting a second one. A run that repeats a parcel already in Securo
is shown and refused; the same number a month or more apart is another purchase of the same store, not a repeat
(#86). Two candidates of one purchase that split on an irregular amount (a fee on the first parcel, a payoff lump)
can be combined into one series by the user. Undo clears what applying set and keeps the record as its trace.

Never proposed: rows already in a series or carrying a parcel number, synchronized rows, transfers, credits (a
refund that names its parcel is not a purchase, #86), rows without a marker. Shared by the REST routes (`app/fork/api/installment_recognition.py`) and the MCP tool
(`mcp_server/tools/fork_installment_recognition.py`).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import ROUND_CEILING, Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import installment_markers as markers
from app.fork.models import RecognizedInstallmentSeries
from app.models.account import Account, account_shown_name
from app.models.transaction import Transaction

APPLY_ENDPOINT = "/api/installments/recognition/apply"
CHANGED = "These rows changed since the preview, or are no longer one purchase; preview again"
DUPLICATE = "A parcel here is already in an installment purchase in Securo; applying would count it twice"
NOT_RECOGNIZED = "Not a series recognized here"
NOT_UNDOABLE = (
    "This purchase was paid off after it was recognized; undoing it could not be redone, so it stays recognized"
)
NOT_COMBINABLE = (
    "These rows are not parts of one purchase that can be combined: they must be two or more candidates of the same "
    "account, description, count, type and currency, with different parcel numbers a month apart, none refused and "
    "none joining a purchase recognized before"
)
CODES = {
    CHANGED: "changed", DUPLICATE: "duplicate", NOT_RECOGNIZED: "not_recognized",
    NOT_COMBINABLE: "not_combinable", NOT_UNDOABLE: "not_undoable",
}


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
    # What a parcel not recorded is estimated at; None is the last row's amount. A combined purchase uses its regular
    # parcel, so a fee or a payoff lump is never multiplied into the parcels not recorded.
    estimate_at: Decimal | None = None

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
    known_total: Decimal | None = None
    settled_at: Any = None
    cross_account: bool = False  # #121: its parcels were paid from more than one account


@dataclass
class _Candidate:
    run: _Run
    extends: _Series | None
    duplicates: list[dict[str, Any]]
    twin: bool = False


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= max(abs(b) * Decimal(markers.AMOUNT_SHARE), Decimal(markers.AMOUNT_FLOOR))


def _a_month_apart(earlier: date, later: date, step: int) -> bool:
    days = (later - earlier).days
    return step >= 1 and markers.STEP_MIN_DAYS * step <= days <= markers.STEP_MAX_DAYS * step


def _fits(run: _Run, row: Transaction, found: markers.Marker) -> bool:
    last, last_found = run.rows[-1], run.found[-1]
    return _a_month_apart(last.date, row.date, found.number - last_found.number) and _close(row.amount, last.amount)


def _in_cadence(run: _Run) -> bool:
    """Every parcel, in parcel order, a month per number after the one before; amounts are not compared."""
    pairs = list(zip(run.rows, run.found))
    return all(
        _a_month_apart(a.date, b.date, fb.number - fa.number) for (a, fa), (b, fb) in zip(pairs, pairs[1:])
    )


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
            Transaction.type == "debit",
            or_(Transaction.description.ilike("%parc%"), Transaction.notes.ilike("%parc%")),
        )
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _series(session: AsyncSession, workspace_id: uuid.UUID) -> list[_Series]:
    records = (
        await session.execute(
            select(RecognizedInstallmentSeries)
            .where(
                RecognizedInstallmentSeries.workspace_id == workspace_id,
                RecognizedInstallmentSeries.undone_at.is_(None),
            )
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
        out.append(_Series(
            record.series_id, record.created_at, parcels, key, record.known_total, record.settled_at,
            len({row.account_id for row in parcels}) > 1,
        ))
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


def _same_charge(a: Transaction, b: Transaction) -> bool:
    return abs((a.date - b.date).days) <= markers.DUPLICATE_DAYS


def _continues(run: _Run, recognized: list[_Series]) -> tuple[_Series | None, list[dict[str, Any]]]:
    """The recognized series this run is the next part of, or the parcels it repeats in one. A parcel number the
    series holds counts as a repeat only when the two rows are close in date; a month or more apart it is another
    purchase of the same store (#86), which neither joins the series nor is refused."""
    for series in recognized:
        same = series.key[1:] == run.key[1:] if series.cross_account and series.key else series.key == run.key
        if not same or not series.rows or not _close(run.rows[0].amount, series.rows[-1].amount):
            continue
        held = {row.installment_number: row for row in series.rows}
        shared = [(row, found) for row, found in zip(run.rows, run.found) if found.number in held]
        repeated = [_held(row, held[found.number], found.number) for row, found in shared
                    if _same_charge(row, held[found.number])]
        if repeated:
            return None, repeated
        if not shared and _in_cadence(_with_series(series, run)):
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
            Transaction.type == run.rows[0].type,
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
            held = {found.number: row for row, found in zip(a.run.rows, a.run.found)}
            if any(
                found.number in held and held[found.number].amount == row.amount and _same_charge(held[found.number], row)
                for row, found in zip(b.run.rows, b.run.found)
            ):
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


def _merge(parts: list[_Candidate], cross_account: bool = False) -> _Run | None:
    """Candidates of one purchase that split apart (an irregular parcel amount) as one run in parcel order, or None
    when they cannot be one purchase: fewer than two, another key, a repeated number, out of cadence, or a part that
    is refused or joins a series recognized before."""
    if len(parts) < 2 or any(part.duplicates or part.extends for part in parts):
        return None
    # Across accounts (#121) only the account may differ; the rows keep the account they were paid from.
    if len({part.run.key[1:] if cross_account else part.run.key for part in parts}) != 1:
        return None
    pairs = sorted(
        ((row, found) for part in parts for row, found in zip(part.run.rows, part.run.found)),
        key=lambda pair: (pair[1].number, pair[0].date),
    )
    numbers = [found.number for _, found in pairs]
    # The part with the most parcels (the earliest on a tie) carries the purchase's regular amount.
    regular = max(parts, key=lambda part: (len(part.run.rows), -part.run.numbers[0]))
    merged = _Run([row for row, _ in pairs], [found for _, found in pairs], regular.run.rows[-1].amount)
    if len(set(numbers)) != len(numbers) or not _in_cadence(merged):
        return None
    return merged


def _combined(found: list[_Candidate], wanted: set[uuid.UUID], cross_account: bool = False) -> _Candidate:
    """The candidates whose rows are exactly `wanted`, as one purchase, or a refusal."""
    parts = [c for c in found if {row.id for row in c.run.rows} <= wanted]
    if {row.id for part in parts for row in part.run.rows} != wanted:
        raise RecognitionRefused(CHANGED)
    if any(part.duplicates for part in parts):
        raise RecognitionRefused(DUPLICATE)
    merged = _merge(parts, cross_account)
    if merged is None:
        raise RecognitionRefused(NOT_COMBINABLE)
    return _Candidate(merged, None, [])


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    last = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return date(year, month, min(day.day, last))


def _regular_amount(amounts: list[Decimal]) -> Decimal:
    """The amount most parcels have (the smallest on a tie): the purchase's own parcel, not a payoff lump."""
    counts: dict[Decimal, int] = {}
    for amount in amounts:
        counts[amount] = counts.get(amount, 0) + 1
    return min(counts, key=lambda amount: (-counts[amount], amount))


def _regular(run: _Run) -> Decimal:
    return _regular_amount([row.amount for row in run.rows])


def suggested_total(run: _Run) -> Decimal | None:
    """What the purchase may have cost when a payment after the first parcel is not near the regular one (a payment
    covering several parcels, an early payoff): count x regular amount. Only offered; nothing is stored until the
    user gives it as the purchase total (#121). None when no payment looks like that."""
    regular = _regular(run)
    if any(not _close(row.amount, regular) for row in run.rows[1:]):
        return regular * run.count
    return None


def figures(run: _Run, known_total: Decimal | None = None) -> dict[str, Any]:
    """What the run says about the purchase. Parcels not recorded are estimated at the last parcel's amount, or at a
    combined purchase's regular amount. With a purchase total the user gave (``known_total``) the remaining is what
    that total has left, never negative: 160 with payments 40, 40 and 80 leaves 0, however the parcels are numbered
    (#121). Without one a parcel's number is all there is, and no parcel is made up from a marker alone."""
    numbers = run.numbers
    last_number, last = numbers[-1], run.rows[-1]
    at = last.amount if run.estimate_at is None else run.estimate_at
    recorded = sum((row.amount for row in run.rows), Decimal("0"))
    not_recorded = [n for n in range(1, run.count + 1) if n not in numbers]
    after_last = run.count - last_number
    remaining_amount, remaining_count = at * after_last, after_last
    total, is_estimate = recorded + at * len(not_recorded), bool(not_recorded)
    if known_total is not None:
        remaining_amount = max(known_total - recorded, Decimal("0"))
        remaining_count = min(after_last, int((remaining_amount / at).to_integral_value(ROUND_CEILING))) if at else 0
        total, is_estimate = max(known_total, recorded), False
    return {
        "total_installments": run.count,
        "recorded_count": len(run.rows),
        "recorded_numbers": numbers,
        "recorded_amount": recorded,
        "first_number": numbers[0],
        "last_number": last_number,
        "missing_before_last": [n for n in not_recorded if n < last_number],
        "remaining_count": remaining_count,
        "parcel_amount": at,
        "remaining_amount": remaining_amount,
        "last_expected": _add_months(last.date, after_last).isoformat() if after_last else last.date.isoformat(),
        "estimated_total": total,
        "total_is_estimate": is_estimate,
        "suggested_total": suggested_total(run),
    }


async def _account_names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    found = await session.execute(select(Account.id, account_shown_name()).where(Account.id.in_(ids)))
    return {account_id: name for account_id, name in found.all()}


def _ids(run: _Run) -> list[str]:
    return [str(row.id) for row in run.rows]


def _combine_hints(candidate: _Candidate, others: Sequence[_Candidate]) -> list[dict[str, Any]]:
    """The other candidates this one can be combined with, each with what the purchase would be as one series. When
    every candidate it pairs with also fits together, one offer takes them all, so no part is left to apply alone."""
    out = []
    for cross in (False, True):
        out.extend(_hints(candidate, others, cross))
    return out


def _hints(candidate: _Candidate, others: Sequence[_Candidate], cross: bool) -> list[dict[str, Any]]:
    peers = [
        other for other in others if other is not candidate and _merge([candidate, other], cross) is not None
        # The same-account offers come first; a cross-account one is only for parts paid from another account.
        and (not cross or other.run.key[0] != candidate.run.key[0])
    ]
    groups = [peers] if len(peers) > 1 and _merge([candidate, *peers], cross) is not None else [[peer] for peer in peers]
    out = []
    for group in groups:
        merged = _merge([candidate, *group], cross)
        if merged is None:
            continue
        whole = figures(merged)
        out.append({
            "description": group[0].run.rows[0].description,
            "numbers": sorted(n for part in group for n in part.run.numbers),
            "others_amount": sum((row.amount for part in group for row in part.run.rows), Decimal("0")),
            "recorded_numbers": whole["recorded_numbers"],
            "recorded_amount": whole["recorded_amount"],
            "missing_before_last": whole["missing_before_last"],
            "remaining_count": whole["remaining_count"],
            "remaining_amount": whole["remaining_amount"],
            "estimated_total": whole["estimated_total"],
            "total_is_estimate": whole["total_is_estimate"],
            "cross_account": cross,
            "suggested_total": whole["suggested_total"],
            "apply_body": {"transaction_ids": _ids(merged), "combine": True, **({"cross_account": True} if cross else {})},
        })
    return out


def _describe(
    candidate: _Candidate, accounts: dict[uuid.UUID, str], others: Sequence[_Candidate] = (),
    known_total: Decimal | None = None,
) -> dict[str, Any]:
    run, extends = candidate.run, candidate.extends
    first = run.rows[0]
    whole = _with_series(extends, run) if extends else run
    known_total = known_total if known_total is not None else (extends.known_total if extends else None)
    return {
        "account_id": str(first.account_id),
        "account": accounts.get(first.account_id),
        "description": first.description,
        "type": first.type,
        "currency": first.currency,
        **figures(whole, known_total),
        "known_total": known_total,
        "accounts": sorted({accounts[row.account_id] for row in run.rows if row.account_id in accounts}),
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
        "apply_body": {"transaction_ids": _ids(run)},
        "combine_with": _combine_hints(candidate, others),
    }


def _undoable(rows: list[Transaction]) -> bool:
    """False once the count is no longer the export's (a payoff ended it early): an undo could not be redone."""
    for row in rows:
        found = markers.find(row.description, row.notes)
        if found is not None and row.total_installments != found.count:
            return False
    return True


def _recognized(series: list[_Series], accounts: dict[uuid.UUID, str]) -> list[dict[str, Any]]:
    out = []
    for s in series:
        if not s.rows:
            continue
        first, last = s.rows[0], s.rows[-1]
        count = first.total_installments or 0
        last_number = last.installment_number or 0
        remaining = max(count - last_number, 0)
        recorded = sum((row.amount for row in s.rows), Decimal("0"))
        remaining_amount = last.amount * remaining
        if s.known_total is not None:
            remaining_amount = max(s.known_total - recorded, Decimal("0"))
            regular = _regular_amount([row.amount for row in s.rows])
            remaining = min(remaining, int((remaining_amount / regular).to_integral_value(ROUND_CEILING)) if regular else 0)
        if s.settled_at is not None:
            remaining, remaining_amount = 0, Decimal("0")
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
            "can_undo": _undoable(s.rows),
            "last_number": last_number,
            "remaining_count": remaining,
            "remaining_amount": remaining_amount,
            "recorded_amount": recorded,
            "known_total": s.known_total,
            "settled_at": s.settled_at.isoformat() if s.settled_at else None,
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
    described = [_describe(c, accounts, candidates) for c in candidates]
    described.sort(key=lambda c: (c["account"] or "", c["description"].casefold(), c["parcels"][0]["date"]))
    return {"candidates": described, "recognized": _recognized(series, accounts),
            "apply_endpoint": APPLY_ENDPOINT, "as_of": app_today().isoformat()}


async def combination(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_ids: list[uuid.UUID], cross_account: bool = False,
    purchase_total: Decimal | None = None,
) -> dict[str, Any]:
    """What combining these candidates would make, as a candidate of its own. Reads only; refuses like apply."""
    wanted = set(transaction_ids)
    if not wanted or len(wanted) != len(transaction_ids):
        raise RecognitionRefused(CHANGED)
    candidate = _combined(await _candidates(session, workspace_id), wanted, cross_account)
    names = await _account_names(session, {row.account_id for row in candidate.run.rows})
    out = _describe(candidate, names, known_total=purchase_total)
    body = {"transaction_ids": _ids(candidate.run), "combine": True, **({"cross_account": True} if cross_account else {})}
    return {**out, "apply_body": body}


async def apply(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_ids: list[uuid.UUID],
    expected_total: Decimal | None = None,
    combine: bool = False,
    cross_account: bool = False,
    purchase_total: Decimal | None = None,
) -> dict[str, Any]:
    """Turn exactly these rows into one series (or the next part of one recognized before), when they still make
    one candidate with the total the user saw. With `combine`, the rows must be exactly two or more whole candidates
    that `_merge` accepts, and they become one new series measured from all their rows; with `cross_account` they may be
    paid from different accounts, each keeping its own. `purchase_total` is the total the user gave: the remaining is
    measured against it (#121). `expected_total` is still the one the preview showed. Rolls back on a refusal."""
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
        found = await _candidates(session, workspace_id)
        if combine:
            candidate = _combined(found, wanted, cross_account)
            # A combination is a new figure for the user: it is applied only with the total they saw.
            if expected_total is None:
                raise RecognitionRefused(CHANGED)
        else:
            candidate = next((c for c in found if {row.id for row in c.run.rows} == wanted), None)
            if candidate is None:
                raise RecognitionRefused(CHANGED)
            if candidate.duplicates:
                raise RecognitionRefused(DUPLICATE)
        accounts = await _account_names(session, {row.account_id for row in candidate.run.rows})
        result = _describe(candidate, accounts)
        total = result["estimated_total"]
        if purchase_total is not None:
            with_total = _describe(candidate, accounts, known_total=purchase_total)
            # The user may have seen the figure with the total typed (MCP preview) or without it (the list).
            if expected_total is not None and expected_total not in (total, with_total["estimated_total"]):
                raise RecognitionRefused(CHANGED)
            result, total = with_total, with_total["estimated_total"]
        elif expected_total is not None and total != expected_total:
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
            session.add(RecognizedInstallmentSeries(
                workspace_id=workspace_id, series_id=series_id, known_total=purchase_total,
            ))
        elif purchase_total is not None:
            await set_known_total(session, workspace_id, series_id, purchase_total)
        await session.commit()
    except ValueError:
        await session.rollback()
        raise
    return {**result, "applied": True, "series_id": str(series_id), "apply_body": None, "combine_with": []}


async def undo(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID) -> dict[str, Any]:
    """Clear what applying set on the series' rows, so they read as before and show in the preview again. The record
    stays with `undone_at` set, the trace that the series was applied and reverted. Refused once a payoff ended the
    purchase early: the rows would come back without what the payoff settled, and it could not be done again."""
    try:
        # The account first, as apply takes it, so a join of the next statement and this undo take turns.
        account_ids = (
            await session.execute(
                select(Transaction.account_id)
                .where(Transaction.workspace_id == workspace_id, Transaction.installment_series_id == series_id)
                .distinct()
            )
        ).scalars().all()
        await session.execute(
            select(Account.id).where(Account.id.in_(account_ids)).order_by(Account.id).with_for_update()
        )
        record = (
            await session.execute(
                select(RecognizedInstallmentSeries)
                .where(
                    RecognizedInstallmentSeries.workspace_id == workspace_id,
                    RecognizedInstallmentSeries.series_id == series_id,
                    RecognizedInstallmentSeries.undone_at.is_(None),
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
        if not _undoable(list(rows)):
            raise RecognitionRefused(NOT_UNDOABLE)
        for row in rows:
            row.installment_number = None
            row.total_installments = None
            row.installment_total_amount = None
            row.installment_series_id = None
        record.undone_at = datetime.now(timezone.utc)
        await session.commit()
    except ValueError:
        await session.rollback()
        raise
    return {"undone": True, "series_id": str(series_id), "transaction_ids": sorted(str(row.id) for row in rows)}


async def set_known_total(
    session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID, total: Decimal | None
) -> None:
    """Store the purchase total the user gave on the recognized series record (no commit)."""
    record = (await session.execute(
        select(RecognizedInstallmentSeries).where(
            RecognizedInstallmentSeries.workspace_id == workspace_id,
            RecognizedInstallmentSeries.series_id == series_id,
            RecognizedInstallmentSeries.undone_at.is_(None),
        ).with_for_update()
    )).scalar_one_or_none()
    if record is None:
        raise RecognitionRefused(NOT_RECOGNIZED)
    record.known_total = total


async def keeps_own_figures(session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID | None) -> bool:
    """A recognized series keeps the count and total the export named, as a bank series does."""
    if series_id is None:
        return False
    found = await session.execute(
        select(RecognizedInstallmentSeries.id).where(
            RecognizedInstallmentSeries.workspace_id == workspace_id,
            RecognizedInstallmentSeries.series_id == series_id,
            RecognizedInstallmentSeries.undone_at.is_(None),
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
            RecognizedInstallmentSeries.undone_at.is_(None),
        )
    )
    return set(found.scalars().all())
