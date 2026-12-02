"""#28 (D-026): request and response shapes of the installment recognition preview, apply and undo."""

import uuid
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.fork.installment_markers import MAX_COUNT


class ApplyRecognition(BaseModel):
    # Exactly the rows of one candidate, as the preview's apply_body lists them.
    transaction_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_COUNT)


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


class CandidateRead(BaseModel):
    account_id: uuid.UUID
    account: Optional[str] = None
    description: str
    type: str
    currency: str
    total_installments: int
    recorded_count: int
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
    parcels: list[RecognizedParcelRead]
    duplicates: list[DuplicateRead] = []
    refusal: Optional[str] = None
    apply_body: Optional[dict] = None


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
    recorded_count: int
    numbers: list[Optional[int]]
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
