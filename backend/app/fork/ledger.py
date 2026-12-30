"""Transactions ledger (#97, D-036): opening balance, every row of the range, a running balance after each.

Reads only. The day-end balances are the calendar's (`projection_consistency.projected_seed` plus the posted
rows, the F-006 rules every balance view shares), so the ledger and the calendar agree for the same accounts
on every day. The rows are gathered here and walked in `ledger_calc`; a day the rows do not add up to (a past
day revalued at its own exchange rate, a connected account's placeholder the seed put back) gets an explicit
adjustment row.

Rows: real rows of the selected accounts dated in the range (posted, pending, future); the schedules'
virtual occurrences and transfer legs after today; open invoices on their due date (every account only, as
the calendar); skipped occurrences. A pending row dated today or earlier counts tomorrow (F-006), and so does an
occurrence dated today or earlier that is not a row (Q52, #95): when tomorrow is in the range each sits
there, with its due date; otherwise it is listed on its date and moves nothing in this range.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.app_clock import app_today
from app.fork import fx_projection_hooks as fork_fx
from app.fork import ledger_calc as calc
from app.fork import linked_refunds
from app.fork import projection_consistency as fork_projection
from app.fork import provisions
from app.fork.missing_rates import code, missing_currencies
from app.fork import recurring_lifecycle as lifecycle
from app.fork.recurring_transfers import expand_legs, is_transfer_schedule
from app.models.account import Account, account_shown_name
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction

ZERO = calc.ZERO
MAX_DAYS = 731  # 24 months, the predictive forecast's horizon
MAX_LIMIT = 500


class LedgerRangeError(ValueError):
    """``from`` after ``to`` or a range over `MAX_DAYS` (422)."""


@dataclass
class Ledger:
    start: date
    end: date
    today: date
    currency: str
    account_ids: Optional[list[uuid.UUID]]
    confirmed: dict
    projected: dict
    accounts: list[dict]
    unassigned_projected: Decimal
    rows: list[calc.Entry]
    total_rows: int
    hidden_rows: int
    next_cursor: Optional[str]
    order: str
    unconverted_currencies: list[str] = field(default_factory=list)


def _name(account: Optional[Account]) -> Optional[str]:
    return (account.display_name or account.name) if account else None


async def _scope(session: AsyncSession, workspace_id: uuid.UUID, account_ids: Optional[list[uuid.UUID]]):
    """Open accounts of the workspace, and the ids the balance helpers take (None = every account)."""
    accounts = (await session.execute(
        select(Account).where(Account.workspace_id == workspace_id, Account.is_closed.is_(False))
        .order_by(account_shown_name())
    )).scalars().all()
    by_id = {a.id: a for a in accounts}
    if account_ids is None:
        return by_id, None
    wanted = [a for a in dict.fromkeys(account_ids) if a in by_id]
    return {a: by_id[a] for a in wanted}, wanted


async def _signed(session, tx: Transaction, primary: str) -> Decimal:
    from app.services.transaction_calendar_service import _signed_balance_delta_primary

    return calc.money(await _signed_balance_delta_primary(session, tx, primary))


def _stamped_or_own(tx: Transaction, primary: str) -> Decimal:
    """The row's stamp, or its own amount when it is in the primary currency; a foreign row with no stamp is 0 (D-049)."""
    if tx.amount_primary is not None:
        return abs(Decimal(str(tx.amount_primary)))
    return abs(Decimal(str(tx.amount))) if code(tx.currency) == code(primary) else ZERO


def _parts_of_row(tx: Transaction) -> list[calc.Part]:
    if tx.has_category_lines and tx.category_lines:
        return [
            calc.Part(
                line.category_id, Decimal(str(line.amount)), bool(line.category and line.category.treat_as_transfer),
                is_income=bool(line.category and line.category.is_income),
                ignored=bool(line.category and line.category.is_ignored),
            )
            for line in tx.category_lines
        ]
    return [calc.Part(
        tx.category_id, Decimal(1), bool(tx.category and tx.category.treat_as_transfer),
        is_income=bool(tx.category and tx.category.is_income),
    )]


def _parts_of_rule(rec: RecurringTransaction) -> list[calc.Part]:
    if rec.has_category_lines and rec.category_lines:
        return [
            calc.Part(
                line.category_id, Decimal(str(line.amount)), bool(line.category and line.category.treat_as_transfer),
                is_income=bool(line.category and line.category.is_income),
                ignored=bool(line.category and line.category.is_ignored),
            )
            for line in rec.category_lines
        ]
    return [calc.Part(
        rec.category_id, Decimal(1), bool(rec.category and rec.category.treat_as_transfer),
        is_income=bool(rec.category and rec.category.is_income),
    )]


async def _real_rows(session, workspace_id, scope_ids, start, end, extra_ids) -> list[Transaction]:
    if not scope_ids:
        return []
    in_range = (Transaction.date >= start) & (Transaction.date <= end)
    stmt = (
        select(Transaction)
        .join(Account, Transaction.account_id == Account.id)
        .where(
            Transaction.workspace_id == workspace_id,
            Account.is_closed.is_(False),
            Transaction.account_id.in_(scope_ids),
            or_(in_range, Transaction.id.in_(extra_ids)) if extra_ids else in_range,
        )
        .options(
            selectinload(Transaction.account),
            selectinload(Transaction.category),
            selectinload(Transaction.payee_entity),
            selectinload(Transaction.splits),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def _counterparts(session, workspace_id, rows: list[Transaction]) -> dict[uuid.UUID, tuple[uuid.UUID, str]]:
    """The other leg's account for each transfer row (the list's `transfer_counterpart`)."""
    pair_ids = {tx.transfer_pair_id for tx in rows if tx.transfer_pair_id}
    if not pair_ids:
        return {}
    found = await session.execute(
        select(Transaction.id, Transaction.transfer_pair_id, Transaction.account_id,
               account_shown_name())
        .join(Account, Account.id == Transaction.account_id)
        .where(Transaction.workspace_id == workspace_id, Transaction.transfer_pair_id.in_(pair_ids))
    )
    legs: dict[uuid.UUID, list[tuple[uuid.UUID, uuid.UUID, str]]] = {}
    for tx_id, pair_id, account_id, name in found.all():
        legs.setdefault(pair_id, []).append((tx_id, account_id, name))
    out = {}
    for tx in rows:
        for tx_id, account_id, name in legs.get(tx.transfer_pair_id, []) if tx.transfer_pair_id else []:
            if tx_id != tx.id:
                out[tx.id] = (account_id, name)
                break
    return out


def _search_text(*parts: Optional[str]) -> str:
    return " ".join(p for p in parts if p).lower()


async def _entries_from_rows(
    session, workspace_id, rows: list[Transaction], *, start, end, today, primary, overdue_ids: set,
) -> list[calc.Entry]:
    from app.services.transaction_service import _parse_hashtags

    tomorrow = today + timedelta(days=1)
    counterparts = await _counterparts(session, workspace_id, rows)
    out = []
    for tx in rows:
        ignored = bool(tx.is_ignored or (tx.category and tx.category.is_ignored))
        delta = ZERO if ignored else await _signed(session, tx, primary)
        day, due, counts_from = tx.date, None, None
        effect = confirmed_effect = ZERO
        if tx.status == "posted" and tx.date <= today:
            state = "confirmed"
            effect = confirmed_effect = delta
        elif tx.date > today:
            state = "pending_future"
            # A forecast row never comes from an opening balance (`_get_forecast_transactions`).
            effect = ZERO if tx.source == "opening_balance" else delta
        else:
            state = "pending_overdue"
            due = tx.date
            if tx.id in overdue_ids:
                if start <= tomorrow <= end:
                    day, effect = tomorrow, delta
                else:
                    counts_from = tomorrow if tomorrow > end else None
            elif tx.account is not None and tx.account.connection_id is not None and tx.source != "recurring":
                effect = delta  # a bank's own pending row counts on its date (F-006)
            # else: ignored, or a connected account's placeholder (#39): moves nothing
        if day < start or day > end:
            continue
        counterpart = counterparts.get(tx.id)
        payee = tx.payee_entity.name if tx.payee_entity else None
        out.append(calc.Entry(
            kind="transaction", state=state, day=day,
            rank=calc.RANK_POSTED if tx.status == "posted" else calc.RANK_PENDING,
            created=calc.created_key(tx.created_at), tie=str(tx.id),
            type=tx.type, amount=abs(Decimal(str(tx.amount))), currency=tx.currency,
            description=tx.description, effect=effect, confirmed_effect=confirmed_effect,
            account_id=tx.account_id, account_name=_name(tx.account),
            counterpart_account_id=counterpart[0] if counterpart else None,
            counterpart_name=counterpart[1] if counterpart else None,
            transfer=bool(tx.transfer_pair_id),
            other=bool(tx.exclude_from_pnl) or tx.source == "opening_balance",
            parts=_parts_of_row(tx), category_id=tx.category_id,
            category_name=tx.category.name if tx.category else None,
            due_date=due if due != day else None, counts_from=counts_from, status=tx.status,
            recurring_id=tx.recurring_transaction_id, transaction_id=tx.id,
            installment_number=tx.installment_number, total_installments=tx.total_installments,
            is_ignored=ignored, payee_id=tx.payee_id,
            search_text=_search_text(tx.description, payee, tx.payee, tx.notes),
            tags=tuple(_parse_hashtags(tx.notes)),
            amount_primary=abs(delta) if delta else _stamped_or_own(tx, primary),
            transaction=tx,
        ))
    return out



async def _schedules(session, workspace_id, ids: set) -> dict[uuid.UUID, RecurringTransaction]:
    if not ids:
        return {}
    found = await session.execute(
        select(RecurringTransaction)
        .where(RecurringTransaction.workspace_id == workspace_id, RecurringTransaction.id.in_(ids))
        .options(selectinload(RecurringTransaction.account), selectinload(RecurringTransaction.category))
    )
    return {rec.id: rec for rec in found.scalars().all()}


def _nominal(rec: RecurringTransaction, effective: date) -> date:
    """The schedule date behind an effective date (its weekend, holiday and business-day rules move it)."""
    from app.services.recurring_transaction_service import MAX_EFFECTIVE_SHIFT_DAYS

    shift = timedelta(days=MAX_EFFECTIVE_SHIFT_DAYS)
    for nominal in lifecycle.nominal_dates(rec, effective - shift, effective + shift):
        if lifecycle.effective(rec, nominal) == effective:
            return nominal
    return effective


def _occurrence_entry(
    rec: RecurringTransaction, accounts: dict, *, day: date, account_id, type_: str, amount: Decimal,
    currency: str, state: str, effect: Decimal, amount_primary: Decimal, due: Optional[date] = None,
    counts_from: Optional[date] = None, nominal: Optional[date] = None, provision_used: Optional[Decimal] = None,
) -> calc.Entry:
    transfer = is_transfer_schedule(rec)
    counterpart_id = None
    if transfer:
        counterpart_id = rec.destination_account_id if account_id == rec.account_id else rec.account_id
    account = accounts.get(account_id)
    counterpart = accounts.get(counterpart_id) if counterpart_id else None
    ignored = bool(rec.category and rec.category.is_ignored)
    return calc.Entry(
        kind="occurrence", state=state, day=day, rank=calc.RANK_PROJECTED,
        tie=f"{rec.id}|{account_id}|{type_}|{(nominal or day).isoformat()}",
        type=type_, amount=amount, currency=currency, description=rec.description,
        effect=ZERO if ignored else effect,
        account_id=account_id, account_name=_name(account),
        counterpart_account_id=counterpart_id, counterpart_name=_name(counterpart),
        transfer=transfer, parts=[] if transfer else _parts_of_rule(rec),
        category_id=rec.category_id, category_name=rec.category.name if rec.category else None,
        due_date=due, counts_from=counts_from, status="projected",
        recurring_id=rec.id, nominal_date=nominal or _nominal(rec, due or day),
        is_ignored=ignored, payee_id=getattr(rec, "payee_id", None),
        search_text=_search_text(rec.description, getattr(rec, "notes", None)),
        amount_primary=amount_primary, provision_used=provision_used,
    )


async def _virtual_entries(
    session, workspace_id, seed, scope: dict, all_accounts: dict, *, start, end, today, primary,
) -> list[calc.Entry]:
    tomorrow = today + timedelta(days=1)
    moves_in_range = start <= tomorrow <= end
    # Dated today or earlier: listed from `lifecycle.overdue` below, never twice from the calendar's items.
    items = [
        (item, signed) for item, signed, _parts in seed.recurring_items
        if start <= item.date <= end and item.date >= tomorrow
    ]
    skipped = await lifecycle.skipped_by_schedule(session, workspace_id, start, end + timedelta(days=1))
    overdue = [
        o for o in await lifecycle.overdue(session, workspace_id, today)
        if moves_in_range or start <= o.date <= end
    ]
    schedules = await _schedules(
        session, workspace_id,
        {item.recurring_id for item, _ in items} | set(skipped) | {o.schedule.id for o in overdue},
    )
    rates = fork_fx.TodayRates(session)
    out: list[calc.Entry] = []
    for item, signed in items:
        rec = schedules.get(item.recurring_id)
        if rec is None:
            continue
        effect = calc.money(signed)
        provision = item.provision_used is not None  # #99: what its month has left, counted on this day
        out.append(_occurrence_entry(
            rec, all_accounts, day=item.date, account_id=item.account_id, type_=item.type,
            amount=abs(Decimal(str(item.amount))), currency=item.currency, state="projected_recurring",
            effect=ZERO if item.is_ignored else effect, amount_primary=abs(effect),
            nominal=provisions.nominal_counted_on(rec, item.date, today) if provision else None,
            provision_used=calc.money(Decimal(str(item.provision_used))) if provision else None,
        ))

    async def legs(rec: RecurringTransaction):
        """``(account, type, amount, currency, amount in primary)`` of each leg on a selected account, converted
        as the calendar converts that leg (its saved conversion when no rate is stored)."""
        from app.services.transaction_calendar_service import _positive_primary_amount

        out = []
        for leg in await expand_legs(session, [rec], list(scope)):
            in_primary = await _positive_primary_amount(
                session, Decimal(str(leg.amount)), leg.currency, primary,
                await fork_fx.rule_stamp(session, leg, primary, rates),
            )
            out.append((leg.account_id, leg.type, abs(Decimal(str(leg.amount))), leg.currency,
                        calc.money(Decimal(str(in_primary)))))
        return out

    for rec_id, dates in skipped.items():
        rec = schedules.get(rec_id)
        if rec is None or rec.deleted_at is not None:
            continue
        for day in sorted(dates):
            for account_id, type_, amount, currency, in_primary in await legs(rec):
                out.append(_occurrence_entry(
                    rec, all_accounts, day=day, account_id=account_id, type_=type_, amount=amount,
                    currency=currency, state="skipped", effect=ZERO, amount_primary=in_primary,
                ))
    # Q52 (#95): an overdue occurrence moves the balance tomorrow, like an overdue pending row, so it sits
    # there with its due date; a range without tomorrow lists it on its due date, moving nothing in it.
    # #95's one gate (a bank-connected account's provider balance may hold it): an occurrence it does not count is
    # listed on its due date and moves nothing.
    for item in overdue:
        rec = schedules.get(item.schedule.id, item.schedule)
        for account_id, type_, amount, currency, in_primary in await legs(rec):
            counted = fork_projection.overdue_counts(rec, all_accounts.get(account_id), item.date, today)
            if not counted and not (start <= item.date <= end):
                continue
            moves = counted and moves_in_range
            signed = in_primary if type_ == "credit" else -in_primary
            out.append(_occurrence_entry(
                rec, all_accounts, day=tomorrow if moves else item.date, account_id=account_id,
                type_=type_, amount=amount, currency=currency, state="overdue_occurrence",
                effect=signed if moves else ZERO, due=item.date if moves else None, nominal=item.nominal_date,
                counts_from=tomorrow if counted and tomorrow > end else None, amount_primary=in_primary,
            ))
    for due, signed, claim in seed.claims:
        if not (start <= due <= end):
            continue
        effect = calc.money(signed)
        out.append(calc.Entry(
            kind="invoice", state="invoice_expected", day=due, rank=calc.RANK_PROJECTED,
            tie=f"invoice|{claim.invoice_id or ''}|{claim.description}|{effect}",
            type=claim.type, amount=abs(Decimal(str(claim.amount))), currency=claim.currency,
            description=claim.description, effect=effect, status="projected",
            parts=[calc.Part(None, Decimal(1))], invoice_id=claim.invoice_id,
            invoice_number=claim.invoice_number, search_text=_search_text(claim.description),
            amount_primary=abs(effect),
        ))
    return out


async def _truth(session, workspace_id, seed, seed_ids, *, start, end, primary) -> tuple[Decimal, dict]:
    """The calendar's day-end projected balance on each day of the range, and the one before it."""
    from app.services.dashboard_service import _daily_balance_deltas_by_date, _installment_purchase_effects_by_date

    posted = await _daily_balance_deltas_by_date(
        session, workspace_id, start, end + timedelta(days=1), primary_currency_hint=primary, account_ids=seed_ids,
    )
    # A connected card's installments move the balance on their purchase day, as in the calendar (#2280).
    purchases = await _installment_purchase_effects_by_date(
        session, workspace_id, start, end + timedelta(days=1), primary_currency_hint=primary, account_ids=seed_ids,
    )
    claims: dict[date, float] = {}
    for due, signed, _item in seed.claims:
        claims[due] = claims.get(due, 0.0) + signed
    past = await fork_fx.calendar_past(
        session, workspace_id, primary, start - timedelta(days=1), end + timedelta(days=1), seed_ids,
    ) or {}
    running = seed.balance
    truth: dict[date, Decimal] = {}
    for day in calc.days(start, end):
        running += (posted.get(day, 0.0) + purchases.get(day, 0.0) + seed.row_moves.get(day, 0.0)
                    + seed.recurring_moves.get(day, 0.0) + claims.get(day, 0.0))
        truth[day] = calc.money(round(past.get(day, running), 2))
    return calc.money(round(past.get(start - timedelta(days=1), seed.balance), 2)), truth


async def _confirmed(session, workspace_id, seed_ids, *, start, end, today, primary):
    """Confirmed opening, and (day, balance) the walk must reach: posted rows dated today or earlier."""
    from app.services.dashboard_service import _balance_at

    async def at(day: date) -> Decimal:
        return calc.money(await _balance_at(
            session, workspace_id, day, primary_currency_hint=primary, account_ids=seed_ids,
        ))

    if start > today:
        return await at(today), None
    last = min(end, today)
    return await at(start - timedelta(days=1)), (last, await at(last))


async def _accounts(session, workspace_id, scope: dict, entries, *, start, end, today, primary) -> list[dict]:
    from app.services.dashboard_service import (
        _balance_at,
        _installment_purchase_effects_by_date,
        _is_held_installment,
    )

    moved: dict[uuid.UUID, Decimal] = {}
    for entry in entries:
        # An installment a card's provider balance holds is in the opening, or in its purchase day below (#2280).
        held = entry.transaction is not None and entry.state != "confirmed" and _is_held_installment(entry.transaction)
        if entry.account_id is not None and entry.kind != "adjustment" and not held:
            moved[entry.account_id] = moved.get(entry.account_id, ZERO) + entry.effect
    out = []
    for account_id, account in scope.items():
        opening = calc.money((await fork_projection.projected_seed(
            session, workspace_id, start, [account_id], primary,
        )).balance)
        confirmed = calc.money(await _balance_at(
            session, workspace_id, min(end, today), primary_currency_hint=primary, account_ids=[account_id],
        ))
        purchases = await _installment_purchase_effects_by_date(
            session, workspace_id, start, end + timedelta(days=1), primary_currency_hint=primary, account_ids=[account_id],
        )
        out.append(dict(
            account_id=account_id, name=_name(account), type=account.type, currency=account.currency,
            confirmed=confirmed, opening_projected=opening,
            closing_projected=opening + moved.get(account_id, ZERO) + calc.money(sum(purchases.values())),
        ))
    return out


async def build_ledger(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary: str,
    *,
    start: date,
    end: date,
    account_ids: Optional[list[uuid.UUID]] = None,
    filters: Optional[calc.Filters] = None,
    order: str = "asc",
    cursor: Optional[str] = None,
    limit: int = 200,
    with_accounts: bool = True,
) -> Ledger:
    if order not in ("asc", "desc"):
        raise LedgerRangeError("order must be asc or desc")
    if start > end:
        raise LedgerRangeError("The start date must be on or before the end date")
    if (end - start).days + 1 > MAX_DAYS:
        raise LedgerRangeError(f"The range can cover at most {MAX_DAYS} days")
    if cursor:
        try:
            calc.parse_key(cursor)
        except ValueError as exc:
            raise LedgerRangeError("Invalid cursor") from exc
    filters = filters or calc.Filters()
    today = app_today()
    tomorrow = today + timedelta(days=1)
    scope, seed_ids = await _scope(session, workspace_id, account_ids)
    all_accounts = {a.id: a for a in (await session.execute(
        select(Account).where(Account.workspace_id == workspace_id)
    )).scalars().all()}

    if seed_ids is not None and not seed_ids:
        empty = calc.figures([], ZERO, confirmed=False)
        return Ledger(start, end, today, primary, [], empty, dict(empty), [], ZERO, [], 0, 0, None, order)

    seed = await fork_projection.projected_seed(
        session, workspace_id, start, seed_ids, primary, end=end + timedelta(days=1),
    )
    opening, truth = await _truth(session, workspace_id, seed, seed_ids, start=start, end=end, primary=primary)
    confirmed_opening, confirmed_truth = await _confirmed(
        session, workspace_id, seed_ids, start=start, end=end, today=today, primary=primary,
    )
    overdue_ids = {tx.id for tx in await fork_projection.overdue_pending(session, workspace_id, today, seed_ids)}
    before_start = overdue_ids if start <= tomorrow <= end else set()
    rows = await _real_rows(session, workspace_id, list(scope), start, end, before_start)
    entries = await _entries_from_rows(
        session, workspace_id, rows, start=start, end=end, today=today, primary=primary, overdue_ids=overdue_ids,
    )
    entries += await _virtual_entries(
        session, workspace_id, seed, scope, all_accounts, start=start, end=end, today=today, primary=primary,
    )
    calc.classify_transfers(entries, set(scope))
    walked = calc.walk(
        entries, start=start, end=end, opening_projected=opening, opening_confirmed=confirmed_opening,
        truth=truth, confirmed_truth=confirmed_truth, currency=primary,
    )
    links: list[linked_refunds.Offset] = []
    if seed_ids is None:
        listed = {e.transaction.id for e in walked if e.transaction is not None}  # not a closed account's rows
        links = [
            link for link in await linked_refunds.posted_by_bank_date(
                session, workspace_id, primary, start, end + timedelta(days=1),
            ) if link.transaction_id in listed
        ]
        ahead = [e for e in walked if e.transaction is not None and e.state != "confirmed"]
        shares = await linked_refunds.forecast_shares(session, [e.transaction for e in ahead], primary)
        for entry in ahead:
            entry.counted_share = shares.get(entry.transaction.id, entry.counted_share)
    projected = calc.figures(walked, opening, confirmed=False, links=links)
    confirmed = calc.figures(walked, confirmed_opening, confirmed=True, links=links)
    visible = [e for e in walked if calc.matches(e, filters)]
    chunk, next_cursor = calc.page(visible, order=order, cursor=cursor, limit=min(max(limit, 1), MAX_LIMIT))
    accounts = (
        await _accounts(session, workspace_id, scope, walked, start=start, end=end, today=today, primary=primary)
        if with_accounts else []
    )
    unassigned = sum((e.effect for e in walked if e.kind == "invoice"), ZERO)
    unconverted = await missing_currencies(
        session,
        [c for e in walked if not e.is_ignored for c in (e.currency, getattr(all_accounts.get(e.account_id), "currency", None))],
        primary,
    )
    return Ledger(
        start, end, today, primary, seed_ids, confirmed, projected, accounts, unassigned,
        chunk, len(visible), len(walked) - len(visible), next_cursor, order, unconverted,
    )
