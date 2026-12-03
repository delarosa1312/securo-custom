"""#121 (D-042): request and response shapes of settlement, stale parcels and stopped patterns."""

import uuid
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class SettleRequest(BaseModel):
    # The purchase total the user gave; the remaining is that total less the payments recorded.
    purchase_total: Optional[Decimal] = Field(default=None, gt=0)


class UnsettleRequest(BaseModel):
    # Also forget the purchase total given: without it the forecast no longer treats the purchase as paid up.
    clear_total: bool = False


class CancelStaleRequest(BaseModel):
    # Exactly the parcels the preview listed (cancel_body).
    transaction_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class StaleParcelRead(BaseModel):
    id: uuid.UUID
    installment_number: Optional[int] = None
    date: str
    amount: Decimal
    description: str


class SettlementRead(BaseModel):
    series_id: uuid.UUID
    settled: bool
    settled_at: Optional[str] = None
    known_total: Optional[Decimal] = None
    paid_amount: Decimal
    reason: Optional[str] = None  # "settled", "paid_to_total" or none
    stale: list[StaleParcelRead]
    cancel_body: Optional[dict] = None
    applied: Optional[bool] = None


class SuppressRequest(BaseModel):
    normalized_key: str = Field(min_length=1, max_length=255)
    direction: str = Field(pattern="^(inflow|outflow)$")


class SuppressedRead(BaseModel):
    id: uuid.UUID
    normalized_key: str
    direction: str
    created_at: Optional[str] = None
