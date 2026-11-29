"""#33 (D-020): request and response shapes of the delete preview and the installment cancellation."""

import uuid
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class CancelInstallments(BaseModel):
    # None: every parcel still to come from the one in the path; otherwise exactly these (as the preview listed).
    transaction_ids: Optional[list[uuid.UUID]] = Field(default=None, min_length=1)
    preview: bool = False


class DeletionRowRead(BaseModel):
    id: uuid.UUID
    date: str
    description: str
    amount: Decimal
    currency: str
    type: str
    status: str
    account: Optional[str] = None
    parcel: Optional[str] = None
    warnings: list[str] = []
    warning_codes: list[str] = []
    note: Optional[str] = None
    note_code: Optional[str] = None


class SeriesAfterRead(BaseModel):
    parcels: int
    total: Decimal
    reads: str
    numbers: list[int] = []


class DeletionRead(BaseModel):
    kind: str
    deleted: list[DeletionRowRead]
    kept: list[DeletionRowRead] = []
    series_after: list[SeriesAfterRead] = []
    amount_cancelled: Optional[Decimal] = None
    apply_endpoint: Optional[str] = None
    apply_body: Optional[dict] = None
    applied: bool = False
    deleted_ids: list[uuid.UUID] = []
