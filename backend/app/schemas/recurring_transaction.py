import uuid
from datetime import date as _Date
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Optional

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from app.core.currency import clean_currency_input
from app.core.money import bounded_money
from app.fork.recurring_amounts import DestinationAmount  # fork #43
from app.fork.recurring_interval import RecurringInterval  # fork #88
from app.schemas.transaction_category_line import (
    TransactionCategoryLineRead,
    TransactionCategoryLinesInput,
)

WeekendAdjustment = Literal["none", "previous_friday", "next_monday"]
RecurringFrequency = Literal[
    "weekly", "biweekly", "fourweekly", "monthly", "quarterly", "semiannual",
    "yearly", "biennial", "triennial",
]
DayOfMonth = Annotated[int, Field(ge=1, le=31)]
# Months never have fewer than eighteen business days; 23 is the most any
# month has, so a larger number could only ever mean "the last one".
BusinessDay = Annotated[int, Field(ge=1, le=23)]
GraceDays = Annotated[int, Field(ge=0, le=15)]
AmountTolerance = Annotated[Decimal, Field(ge=0, le=50)]


def _validate_holiday_calendar(value):
    """``BR``, ``br-sp`` and `` BR-SP `` all mean ``BR-SP``; blank means none."""
    if value is None:
        return None
    from app.services.business_days import is_supported_holiday_calendar

    country, _, subdivision = str(value).strip().partition("-")
    if not country:
        return None
    code = country.upper() + (f"-{subdivision}" if subdivision else "")
    if not is_supported_holiday_calendar(code):
        # Subdivision codes are mostly upper case (SP, NY) but not all of
        # them are, so retry upper-cased before refusing.
        upper = code.upper()
        if not is_supported_holiday_calendar(upper):
            raise ValueError(f"Unsupported holiday calendar: {value}")
        code = upper
    return code


HolidayCalendar = Annotated[
    Annotated[str, Field(max_length=32)], AfterValidator(_validate_holiday_calendar)
]

def _normalize_keywords(value):
    """Store keywords as one comma-separated string, blanks dropped."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        parts = [str(part) for part in value]
    else:
        parts = str(value).split(",")
    cleaned = [part.strip() for part in parts if part.strip()]
    return ", ".join(cleaned) or None


MatchKeywords = Annotated[
    Optional[Annotated[str, Field(max_length=500)]], BeforeValidator(_normalize_keywords)
]

# A bill that ends before it starts has no occurrence at all. Ending on the
# start day is one occurrence and is allowed.
END_BEFORE_START = "end_date cannot be before start_date"
# Switching on a bill whose end comes before its next occurrence would leave it
# on with nothing left to generate.
ALREADY_ENDED = "This recurring transaction has already ended. Move its end date to turn it back on."


def ends_before_start(start: Optional[_Date], end: Optional[_Date]) -> bool:
    return start is not None and end is not None and end < start


class RecurringTransactionCreate(BaseModel):
    description: str
    amount: Decimal
    currency: str = "USD"
    type: Literal["debit", "credit"]
    frequency: RecurringFrequency  # fork #87: an unknown value ran monthly
    interval: RecurringInterval = 1  # fork #88: every N frequency units
    weekend_adjustment: WeekendAdjustment = "none"
    day_of_month: Optional[DayOfMonth] = None
    business_day: Optional[BusinessDay] = None
    count_saturdays: bool = False
    holiday_calendar: Optional[HolidayCalendar] = None
    grace_days: GraceDays = 0
    match_keywords: MatchKeywords = None
    amount_tolerance_percent: AmountTolerance = Decimal("0")
    start_date: _Date
    end_date: Optional[_Date] = None
    account_id: uuid.UUID
    # Fork F-004: a transfer schedule from account_id to this account.
    destination_account_id: Optional[uuid.UUID] = None
    destination_amount: DestinationAmount = None  # fork #43: upstream's amount bounds
    category_id: Optional[uuid.UUID] = None
    skip_first: bool = False  # Set true when first occurrence already created as a transaction
    auto_generate: bool = True  # Materialize occurrences; when false, wait for the real charge
    # A copy of a paused bill starts paused.
    is_active: bool = True
    # The existing transaction this bill is made from. It is linked to the new
    # bill, so it stops offering "make recurring" and counts as the first
    # occurrence the series already has.
    source_transaction_id: Optional[uuid.UUID] = None
    # Split across categories; every occurrence starts with these parts.
    category_lines: Optional[TransactionCategoryLinesInput] = None
    is_provision: bool = False  # fork #99: counts only what its month has left, never generated
    provision_include_group: Optional[bool] = None  # fork #121: a provision counts its category's whole group

    # Trimmed and upper-case, never empty or null. Whether the code is
    # supported is checked against the account in the service, as for a
    # transaction (#497).
    @field_validator("currency", mode="before")
    @classmethod
    def check_currency(cls, value: object) -> object:
        return clean_currency_input(value, allow_null=False)

    @field_validator("amount")
    @classmethod
    def check_amount_bounds(cls, value: Decimal) -> Decimal:
        return bounded_money(value)

    @model_validator(mode="after")
    def check_date_range(self) -> "RecurringTransactionCreate":
        if ends_before_start(self.start_date, self.end_date):
            raise ValueError(END_BEFORE_START)
        return self


class RecurringTransactionUpdate(BaseModel):
    description: Optional[str] = None
    amount: Optional[Decimal] = None
    currency: Optional[str] = None
    type: Optional[Literal["debit", "credit"]] = None
    frequency: Optional[RecurringFrequency] = None
    interval: Optional[RecurringInterval] = None  # fork #88
    weekend_adjustment: Optional[WeekendAdjustment] = None
    day_of_month: Optional[DayOfMonth] = None
    business_day: Optional[BusinessDay] = None
    count_saturdays: Optional[bool] = None
    holiday_calendar: Optional[HolidayCalendar] = None
    grace_days: Optional[GraceDays] = None
    match_keywords: MatchKeywords = None
    amount_tolerance_percent: Optional[AmountTolerance] = None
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

    # The column is NOT NULL: an explicit null or an empty code is a 422, not
    # a 500 at commit. Leaving it out changes nothing.
    @field_validator("currency", mode="before")
    @classmethod
    def check_currency(cls, value: object) -> object:
        return clean_currency_input(value, allow_null=False)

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


class HolidaySubdivision(BaseModel):
    code: str
    name: str


class HolidayCalendarCountry(BaseModel):
    country: str
    subdivisions: list[HolidaySubdivision]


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
    business_day: Optional[int] = None
    count_saturdays: bool = False
    holiday_calendar: Optional[str] = None
    grace_days: int = 0
    match_keywords: Optional[str] = None
    amount_tolerance_percent: float = 0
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
    # "detected" when Securo created it from a pattern in the transactions
    # (ADR 0077); null when a person made it.
    source: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def next_due_date(self) -> _Date:
        """The day the next occurrence is actually due.

        ``next_occurrence`` is the nominal pointer the schedule advances by;
        a weekend adjustment or a business-day rule moves the real day.
        """
        from app.services.recurring_transaction_service import adjust_weekend_date

        return adjust_weekend_date(
            self.next_occurrence,
            self.weekend_adjustment,
            business_day=self.business_day,
            count_saturdays=self.count_saturdays,
            holiday_calendar=self.holiday_calendar,
        )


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
