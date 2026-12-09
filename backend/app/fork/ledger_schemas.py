"""Response of `GET /api/transactions/ledger` and MCP `get_ledger` (#97).

Money is `Decimal` (serialized as strings, like the other fork responses), in the viewer's primary currency.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel

from app.schemas.transaction import TransactionRead

LedgerState = Literal[
    "confirmed",  # posted, dated today or earlier
    "pending_future",  # pending or posted, dated after today
    "pending_overdue",  # pending, dated today or earlier
    "projected_recurring",  # a schedule's occurrence after today, not a row
    "overdue_occurrence",  # a schedule's occurrence dated today or earlier, not a row (Q52)
    "skipped",  # a skipped occurrence: listed, moves nothing
    "invoice_expected",  # an open invoice on its due date (all accounts only)
    "adjustment",  # the part of a day's balance no row explains (exchange rates, a bank's own balance)
]
LedgerDirection = Literal["in", "out", "internal"]
LedgerKind = Literal["transaction", "occurrence", "invoice", "adjustment"]

STATES: tuple[str, ...] = LedgerState.__args__  # type: ignore[attr-defined]


class LedgerFigures(BaseModel):
    """One column of the summary. ``opening + income - expense + transfers_in - transfers_out
    + transfers_internal + other + adjustment = closing`` to the cent."""

    opening: Decimal
    income: Decimal
    expense: Decimal
    transfers_in: Decimal
    transfers_out: Decimal
    # Legs whose counterpart is also selected: they move each account but net to zero (a cross-currency
    # pair nets the difference of its two amounts).
    transfers_internal: Decimal
    # Rows that move a balance but stay out of income and expense: kept out of reports, opening balances.
    other: Decimal
    adjustment: Decimal
    net: Decimal
    closing: Decimal


class LedgerAccount(BaseModel):
    account_id: uuid.UUID
    name: str
    type: str
    currency: str
    confirmed: Decimal  # posted balance at the end of the range (today when the range ends later)
    opening_projected: Decimal
    closing_projected: Decimal


class LedgerCounterpart(BaseModel):
    account_id: uuid.UUID
    account_name: str


class LedgerRow(BaseModel):
    key: str  # stable order key, also the paging cursor
    kind: LedgerKind
    state: LedgerState
    date: date  # where the row sits in the walk (an overdue row: the day it starts to count)
    due_date: Optional[date] = None  # the expected date when it differs from ``date``
    counts_from: Optional[date] = None  # an overdue row listed in a range that ends before it counts
    description: str
    account_id: Optional[uuid.UUID] = None
    account_name: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    category_name: Optional[str] = None
    type: Literal["debit", "credit"]
    amount: Decimal  # the row's own amount, positive, in ``currency``
    currency: str
    effect: Decimal  # signed move of the projected balance, primary currency
    confirmed_effect: Decimal  # signed move of the confirmed balance (posted rows dated today or earlier)
    running_projected: Decimal
    running_confirmed: Decimal
    direction: Optional[LedgerDirection] = None  # transfers only, against the selection
    counterpart: Optional[LedgerCounterpart] = None
    recurring_id: Optional[uuid.UUID] = None
    nominal_date: Optional[date] = None  # the schedule date an occurrence action takes
    transaction_id: Optional[uuid.UUID] = None
    installment_number: Optional[int] = None
    total_installments: Optional[int] = None
    invoice_id: Optional[uuid.UUID] = None
    invoice_number: Optional[str] = None
    is_ignored: bool = False
    provision_used: Optional[Decimal] = None  # #99: a provision's row is what its month has left; this was spent
    transaction: Optional[TransactionRead] = None  # real rows, as the list returns them


class LedgerResponse(BaseModel):
    from_date: date
    to_date: date
    today: date
    currency: str
    account_ids: Optional[list[uuid.UUID]]  # None = every open account
    confirmed: LedgerFigures
    projected: LedgerFigures
    accounts: list[LedgerAccount]
    # Open invoices have no account until paid: in the totals with every account, in no account's row.
    unassigned_projected: Decimal
    rows: list[LedgerRow]
    total_rows: int  # rows left after the visibility filters
    hidden_rows: int  # rows of the selection the filters hide; balances still count them
    next_cursor: Optional[str] = None
    order: Literal["asc", "desc"]
    # Currencies with no stored rate to `currency` (D-049); fx_fallback is its flag.
    unconverted_currencies: list[str] = []
    fx_fallback: bool = False
