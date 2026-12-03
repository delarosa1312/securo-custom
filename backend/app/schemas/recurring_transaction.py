import uuid
from datetime import date as _Date
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.money import bounded_money
from app.fork.recurring_amounts import DestinationAmount  # fork #43
from app.fork.recurring_interval import RecurringInterval  # fork #88
from app.schemas.transaction_category_line import (
    TransactionCategoryLineRead,
    TransactionCategoryLinesInput,
)

WeekendAdjustment = Literal["none", "previous_friday", "next_monday"]
RecurringFrequency = Literal["weekly", "biweekly", "monthly", "quarterly", "semiannual", "yearly"]
DayOfMonth = Annotated[int, Field(ge=1, le=31)]


class RecurringTransactionCreate(BaseModel):
    description: str
    amount: Decimal
    currency: str = "USD"
    type: str  # debit, credit
    frequency: RecurringFrequency  # fork #87: an unknown value ran monthly
    interval: RecurringInterval = 1  # fork #88: every N frequency units
    weekend_adjustment: WeekendAdjustment = "none"
    day_of_month: Optional[DayOfMonth] = None
    start_date: _Date
    end_date: Optional[_Date] = None
    account_id: uuid.UUID
    # Fork F-004: a transfer schedule from account_id to this account.
    destination_account_id: Optional[uuid.UUID] = None
    destination_amount: DestinationAmount = None  # fork #43: upstream's amount bounds
    category_id: Optional[uuid.UUID] = None
    skip_first: bool = False  # Set true when first occurrence already created as a transaction
    auto_generate: bool = True  # Materialize occurrences; when false, wait for the real charge
    # The existing transaction this bill is made from. It is linked to the new
    # bill, so it stops offering "make recurring" and counts as the first
    # occurrence the series already has.
    source_transaction_id: Optional[uuid.UUID] = None
    # Split across categories; every occurrence starts with these parts.
    category_lines: Optional[TransactionCategoryLinesInput] = None
    is_provision: bool = False  # fork #99: counts only what its month has left, never generated
    provision_include_group: Optional[bool] = None  # fork #121: a provision counts its category's whole group

    @field_validator("amount")
    @classmethod
    def check_amount_bounds(cls, value: Decimal) -> Decimal:
        return bounded_money(value)


class RecurringTransactionUpdate(BaseModel):
    description: Optional[str] = None
    amount: Optional[Decimal] = None
    currency: Optional[str] = None
    type: Optional[str] = None
    frequency: Optional[RecurringFrequency] = None
    interval: Optional[RecurringInterval] = None  # fork #88
    weekend_adjustment: Optional[WeekendAdjustment] = None
    day_of_month: Optional[DayOfMonth] = None
    start_date: Optional[_Date] = None
    end_date: Optional[_Date] = None
    account_id: Optional[uuid.UUID] = None
    # Fork F-004: an explicit null turns a transfer schedule back into a plain one.
    destination_account_id: Optional[uuid.UUID] = None
    destination_amount: DestinationAmount = None  # fork #43: upstream's amount bounds
    category_id: Optional[uuid.UUID] = None
    is_active: Optional[bool] = None
    auto_generate: Optional[bool] = None
    category_lines: Optional[TransactionCategoryLinesInput] = None
    is_provision: Optional[bool] = None  # fork #99
    provision_include_group: Optional[bool] = None  # fork #121: null goes back to the exact category

    @field_validator("interval")  # fork #88: the column is NOT NULL; left out, it is not changed
    @classmethod
    def check_interval(cls, value: Optional[int]) -> int:
        if value is None:
            raise ValueError("interval cannot be null")
        return value

    @field_validator("amount")
    @classmethod
    def check_amount_bounds(cls, value: Optional[Decimal]) -> Decimal:
        # The column is NOT NULL; left out, the amount is not changed.
        if value is None:
            raise ValueError("amount cannot be null")
        return bounded_money(value)

    @field_validator("is_provision")
    @classmethod
    def check_is_provision(cls, value: Optional[bool]) -> bool:
        # Fork #99: the column is NOT NULL; left out, the switch is not changed.
        if value is None:
            raise ValueError("is_provision cannot be null")
        return value


class RecurringTransactionRead(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    account_id: Optional[uuid.UUID] = None
    destination_account_id: Optional[uuid.UUID] = None  # fork F-004
    destination_amount: Optional[Decimal] = None  # fork F-004
    category_id: Optional[uuid.UUID] = None
    description: str
    amount: Decimal
    currency: str
    type: str
    frequency: str
    interval: int = 1  # fork #88
    weekend_adjustment: WeekendAdjustment = "none"
    day_of_month: Optional[int] = None
    start_date: _Date
    end_date: Optional[_Date] = None
    is_active: bool
    auto_generate: bool = True
    next_occurrence: _Date
    amount_primary: Optional[float] = None
    fx_rate_used: Optional[float] = None
    has_category_lines: bool = False
    category_lines: list[TransactionCategoryLineRead] = []
    predecessor_id: Optional[uuid.UUID] = None  # fork F-005: the part of the series this one continues
    deleted_at: Optional[datetime] = None  # fork F-005: set while in Deleted
    is_provision: bool = False  # fork #99
    provision_include_group: Optional[bool] = None  # fork #121

    model_config = ConfigDict(from_attributes=True)


class RecurringMonthSummary(BaseModel):
    """What the active recurring definitions add up to in one month, in the
    primary currency, counting each occurrence that falls in it."""

    month: _Date
    currency: str
    income: Decimal
    expenses: Decimal
    net: Decimal
    # Occurrences of transfer-like categories, kept out of the totals.
    transfer_count: int
    # Occurrences left out because no exchange rate could be found.
    unconverted_count: int
