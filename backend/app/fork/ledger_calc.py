"""The ledger walk (#97): plain entries in, running balances, totals and pages out. No database.

`ledger.py` gathers the entries and the day-end balances the calendar would show; this module orders them,
walks them in `Decimal`, explains any day the rows do not add up to with an adjustment row, sums the totals
and applies the visibility filters after the walk (balances stay those of the whole selection).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, Optional, Sequence

from app.fork.linked_refunds import Offset, moved_apart

ZERO = Decimal("0")
CENT = Decimal("0.01")

# Same day: posted before pending before projected; adjustments close the day.
RANK_POSTED, RANK_PENDING, RANK_PROJECTED, RANK_ADJUSTMENT = 0, 1, 2, 9


def money(value: Any) -> Decimal:
    """A float or Decimal amount, to the cent (the calendar rounds its balances the same way)."""
    return Decimal(str(value)).quantize(CENT)


@dataclass
class Part:
    """One category line of a row: its share of the row (``weight``, any unit) and whether it is transfer-like."""

    category_id: Optional[uuid.UUID]
    weight: Decimal
    transfer_like: bool = False
    is_income: bool = False  # filed in a category marked as income
    ignored: bool = False  # a line in an ignored category: its share moves the balance under "other"


@dataclass
class Entry:
    kind: str
    state: str
    day: date  # position in the walk
    rank: int
    tie: str
    type: str  # debit | credit
    amount: Decimal  # own amount, positive
    currency: str
    description: str
    effect: Decimal = ZERO
    confirmed_effect: Decimal = ZERO
    created: str = ""
    account_id: Optional[uuid.UUID] = None
    account_name: Optional[str] = None
    counterpart_account_id: Optional[uuid.UUID] = None
    counterpart_name: Optional[str] = None
    transfer: bool = False  # a pair leg or a transfer schedule's leg
    other: bool = False  # moves a balance, never income or expense (kept out of reports, opening balance)
    parts: list[Part] = field(default_factory=list)
    category_id: Optional[uuid.UUID] = None
    category_name: Optional[str] = None
    due_date: Optional[date] = None
    counts_from: Optional[date] = None
    status: str = "projected"  # posted | pending | projected | adjustment
    recurring_id: Optional[uuid.UUID] = None
    nominal_date: Optional[date] = None
    transaction_id: Optional[uuid.UUID] = None
    installment_number: Optional[int] = None
    total_installments: Optional[int] = None
    invoice_id: Optional[uuid.UUID] = None
    invoice_number: Optional[str] = None
    is_ignored: bool = False
    payee_id: Optional[uuid.UUID] = None
    search_text: str = ""
    tags: tuple[str, ...] = ()
    amount_primary: Decimal = ZERO
    counted_share: Decimal = Decimal(1)  # what a link to a refund leaves of a pending or future row (linked_refunds)
    provision_used: Optional[Decimal] = None  # #99: a provision lists what its month has left; this was spent
    transaction: Any = None
    running_projected: Decimal = ZERO
    running_confirmed: Decimal = ZERO
    direction: Optional[str] = None

    @property
    def key(self) -> tuple:
        return (self.day.isoformat(), self.rank, self.created, self.tie)

    @property
    def key_str(self) -> str:
        return "|".join(str(part) for part in self.key)


def created_key(value: Optional[datetime]) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S%f")


def parse_key(raw: str) -> tuple:
    day, rank, created, tie = raw.split("|", 3)
    date.fromisoformat(day)
    return (day, int(rank), created, tie)


def days(start: date, end: date) -> list[date]:
    """Every day in ``[start, end]``."""
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def _adjustment(day: date, currency: str) -> Entry:
    return Entry(
        kind="adjustment", state="adjustment", day=day, rank=RANK_ADJUSTMENT, tie="adjustment",
        type="credit", amount=ZERO, currency=currency, status="adjustment",
        description="Exchange-rate and bank balance adjustment",
    )


def walk(
    entries: Iterable[Entry],
    *,
    start: date,
    end: date,
    opening_projected: Decimal,
    opening_confirmed: Decimal,
    truth: dict[date, Decimal],
    confirmed_truth: Optional[tuple[date, Decimal]],
    currency: str,
) -> list[Entry]:
    """Order the entries, fill each running balance and add an adjustment row on any day whose end differs
    from ``truth`` (the calendar's day-end projected balance) or, on ``confirmed_truth``'s day, from the
    confirmed balance. Returns the entries in walk order, adjustments included."""
    by_day: dict[date, list[Entry]] = {}
    for entry in entries:
        by_day.setdefault(entry.day, []).append(entry)
    out: list[Entry] = []
    projected, confirmed = opening_projected, opening_confirmed
    for day in days(start, end):
        for entry in sorted(by_day.pop(day, []), key=lambda e: e.key):
            projected += entry.effect
            confirmed += entry.confirmed_effect
            entry.running_projected, entry.running_confirmed = projected, confirmed
            out.append(entry)
        gap = truth[day] - projected if day in truth else ZERO
        confirmed_gap = (
            confirmed_truth[1] - confirmed if confirmed_truth and confirmed_truth[0] == day else ZERO
        )
        if gap or confirmed_gap:
            adj = _adjustment(day, currency)
            adj.effect, adj.confirmed_effect = gap, confirmed_gap
            moved = gap or confirmed_gap
            adj.type = "credit" if moved > 0 else "debit"
            adj.amount = abs(moved)
            adj.amount_primary = adj.amount
            projected += gap
            confirmed += confirmed_gap
            adj.running_projected, adj.running_confirmed = projected, confirmed
            out.append(adj)
    if by_day:
        raise ValueError(f"entries outside the range: {sorted(by_day)}")
    return out


def classify_transfers(entries: Iterable[Entry], scope: set[uuid.UUID]) -> None:
    """Direction of each transfer leg against the selection: internal when its counterpart is selected too."""
    for entry in entries:
        if not entry.transfer:
            continue
        if entry.counterpart_account_id is not None and entry.counterpart_account_id in scope:
            entry.direction = "internal"
        else:
            entry.direction = "in" if entry.type == "credit" else "out"


def _split(effect: Decimal, parts: list[Part]) -> list[tuple[Part, Decimal]]:
    """``effect`` shared over the parts by weight, to the cent, the last part taking the rounding."""
    if not parts:
        return [(Part(None, Decimal(1)), effect)]
    total = sum((p.weight for p in parts), ZERO)
    if not total:
        return [(parts[0], effect)]
    shares: list[tuple[Part, Decimal]] = []
    left = effect
    for part in parts[:-1]:
        share = (effect * part.weight / total).quantize(CENT)
        shares.append((part, share))
        left -= share
    shares.append((parts[-1], left))
    return shares


def figures(
    entries: Iterable[Entry], opening: Decimal, *, confirmed: bool, links: Sequence[Offset] = (),
) -> dict[str, Decimal]:
    """The summary column for the projected (``confirmed`` False) or confirmed balance.

    Refunds (ADR 0086, D-053): a credit in a category marked as income, or in none, is income; in any other
    category it lowers the expenses. Every debit is expense. ``links``: what refunds linked to their purchase take
    off the posted rows, so each counts once, in the purchase's period; the money itself still moves, under "other".
    Transfer legs: internal ones in ``transfers_internal``, the rest in or out by sign; a
    transfer-like category line (an investment rule) is in or out as well; never income or expense.
    """
    out = {k: ZERO for k in ("income", "expense", "transfers_in", "transfers_out",
                             "transfers_internal", "other", "adjustment")}
    moved = ZERO
    for entry in entries:
        effect = entry.confirmed_effect if confirmed else entry.effect
        if not effect:
            continue
        moved += effect
        if entry.kind == "adjustment":
            out["adjustment"] += effect
        elif entry.transfer:
            if entry.direction == "internal":
                out["transfers_internal"] += effect
            elif effect > 0:
                out["transfers_in"] += effect
            else:
                out["transfers_out"] -= effect
        elif entry.other:
            out["other"] += effect
        else:
            for part, share in _split(effect, entry.parts):
                if part.ignored:
                    out["other"] += share
                elif part.transfer_like:
                    if share > 0:
                        out["transfers_in"] += share
                    else:
                        out["transfers_out"] -= share
                else:
                    counted = share if entry.counted_share == 1 else (share * entry.counted_share).quantize(CENT)
                    if counted > 0 and (part.is_income or part.category_id is None):
                        out["income"] += counted
                    else:
                        out["expense"] -= counted
                    out["other"] += share - counted
    for link in links:
        out[link.side] -= link.amount
    out["other"] += moved_apart(links)
    closing = opening + moved
    out.update(opening=opening, net=moved, closing=closing)
    return out


@dataclass
class Filters:
    q: Optional[str] = None
    category_ids: frozenset = frozenset()
    tags: frozenset = frozenset()
    payee_id: Optional[uuid.UUID] = None
    status: Optional[str] = None  # posted | pending | projected
    type: Optional[str] = None  # debit | credit | transfer
    states: frozenset = frozenset()
    recurring: Optional[bool] = None
    installments: Optional[bool] = None
    transfers: frozenset = frozenset()  # in | out | internal
    min_amount: Optional[Decimal] = None
    max_amount: Optional[Decimal] = None

    @property
    def active(self) -> bool:
        return any((
            self.q, self.category_ids, self.tags, self.payee_id, self.status, self.type, self.states,
            self.recurring is not None, self.installments is not None, self.transfers,
            self.min_amount is not None, self.max_amount is not None,
        ))


def _is_transfer(entry: Entry) -> bool:
    return entry.transfer or bool(entry.parts) and all(p.transfer_like for p in entry.parts)


def matches(entry: Entry, f: Filters) -> bool:
    if not f.active:
        return True
    if entry.kind == "adjustment":
        return False
    if f.q and f.q.strip().lower() not in entry.search_text:
        return False
    if f.category_ids and entry.category_id not in f.category_ids and not any(
        p.category_id in f.category_ids for p in entry.parts
    ):
        return False
    if f.tags and not f.tags.intersection(entry.tags):
        return False
    if f.payee_id and entry.payee_id != f.payee_id:
        return False
    if f.status and entry.status != f.status:
        return False
    if f.type == "transfer" and not _is_transfer(entry):
        return False
    if f.type in ("debit", "credit") and (entry.type != f.type or _is_transfer(entry)):
        return False
    if f.states and entry.state not in f.states:
        return False
    if f.recurring is not None and (entry.recurring_id is not None) != f.recurring:
        return False
    if f.installments is not None and ((entry.total_installments or 0) > 1) != f.installments:
        return False
    if f.transfers and entry.direction not in f.transfers:
        return False
    if f.min_amount is not None and entry.amount_primary < f.min_amount:
        return False
    if f.max_amount is not None and entry.amount_primary > f.max_amount:
        return False
    return True


def page(
    entries: list[Entry], *, order: str, cursor: Optional[str], limit: int,
) -> tuple[list[Entry], Optional[str]]:
    """One page after ``cursor`` (a row's key) in walk order (``asc``) or its reverse (``desc``)."""
    ordered = entries if order == "asc" else list(reversed(entries))
    if cursor:
        after = parse_key(cursor)
        if order == "asc":
            ordered = [e for e in ordered if e.key > after]
        else:
            ordered = [e for e in ordered if e.key < after]
    chunk = ordered[:limit]
    more = len(ordered) > limit
    return chunk, (chunk[-1].key_str if more and chunk else None)
