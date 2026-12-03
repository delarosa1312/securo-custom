"""#28 (D-026): request and response shapes of the installment recognition preview, apply and undo."""

import uuid
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.fork.installment_markers import MAX_COUNT


class ApplyRecognition(BaseModel):
    # Exactly the rows of one candidate, as the preview's apply_body lists them.
    transaction_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_COUNT)
    # The purchase total the user saw; a different one now (rows edited since) refuses the apply.
    estimated_total: Optional[Decimal] = None
    # #86: the rows are two or more whole candidates of one purchase, to become one series (the preview's
    # combine_with[].apply_body). Off by default: the rows must then be exactly one candidate.
    combine: bool = False
    # #121: the rows may be paid from different accounts (each keeps its own); only with `combine`.
    cross_account: bool = False
    # #121: the purchase total the user gave; the remaining is measured against it.
    purchase_total: Optional[Decimal] = Field(default=None, ge=0)


class RecognizedParcelRead(BaseModel):
    id: uuid.UUID
    date: str
    description: str
    amount: Decimal
    status: str
    source: str
    installment_number: int
    marker: str


class DuplicateRead(BaseModel):
    id: uuid.UUID
    installment_number: int
    existing_id: uuid.UUID
    existing_date: str
    existing_description: str


class CombineRead(BaseModel):
    """Another candidate this one can be combined with, and the purchase as one series if they are."""

    description: str
    numbers: list[int]
    others_amount: Decimal
    recorded_numbers: list[int]
    recorded_amount: Decimal
    missing_before_last: list[int]
    remaining_count: int
    remaining_amount: Decimal
    estimated_total: Decimal
    total_is_estimate: bool
    cross_account: bool = False
    suggested_total: Optional[Decimal] = None
    apply_body: dict


class CandidateRead(BaseModel):
    account_id: uuid.UUID
    account: Optional[str] = None
    description: str
    type: str
    currency: str
    total_installments: int
    recorded_count: int
    recorded_numbers: list[int]
    recorded_amount: Decimal
    first_number: int
    last_number: int
    missing_before_last: list[int]
    remaining_count: int
    parcel_amount: Decimal
    remaining_amount: Decimal
    last_expected: str
    estimated_total: Decimal
    total_is_estimate: bool
    suggested_total: Optional[Decimal] = None
    known_total: Optional[Decimal] = None
    accounts: list[str] = []
    numbers: list[int]
    parcels: list[RecognizedParcelRead]
    extends_series_id: Optional[uuid.UUID] = None
    extends_numbers: list[Optional[int]] = []
    twin: bool = False
    duplicates: list[DuplicateRead] = []
    refusal: Optional[str] = None
    apply_body: Optional[dict] = None
    combine_with: list[CombineRead] = []


class AppliedRead(CandidateRead):
    applied: bool
    series_id: uuid.UUID


class RecognizedSeriesRead(BaseModel):
    series_id: uuid.UUID
    account: Optional[str] = None
    description: str
    currency: str
    total_installments: Optional[int] = None
    installment_total_amount: Optional[Decimal] = None
    total_is_estimate: bool
    recorded_count: int
    numbers: list[Optional[int]]
    can_undo: bool = True
    last_number: int
    remaining_count: int
    remaining_amount: Decimal
    recorded_amount: Decimal = Decimal("0")
    known_total: Optional[Decimal] = None
    settled_at: Optional[str] = None
    recognized_at: Optional[str] = None


class RecognitionRead(BaseModel):
    candidates: list[CandidateRead]
    recognized: list[RecognizedSeriesRead]
    apply_endpoint: str
    as_of: str


class UndoneRead(BaseModel):
    undone: bool
    series_id: uuid.UUID
    transaction_ids: list[uuid.UUID]
