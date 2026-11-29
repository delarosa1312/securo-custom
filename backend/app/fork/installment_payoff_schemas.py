"""#27: request and response shapes of the installment payoff (preview, then apply)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field

from app.core.money import MAX_MONEY_AMOUNT

from app.fork.transaction_delete_schemas import DeletionRowRead, SeriesAfterRead


class PayOffInstallments(BaseModel):
    # None: today. Not after today, not before the purchase date.
    paid_on: Optional[date] = None
    # None: the parcel chosen plus the parcels removed. Less for a discount, more for fees.
    amount: Optional[Decimal] = Field(default=None, gt=0, le=MAX_MONEY_AMOUNT)
    # The parcels the preview listed as removed (its apply_body); required to apply, which is refused when the pick
    # under the lock differs.
    transaction_ids: Optional[list[uuid.UUID]] = None
    preview: bool = False


class PaymentWasRead(BaseModel):
    date: str
    amount: Decimal
    status: str


class PaymentRead(DeletionRowRead):
    was: PaymentWasRead


class PayOffRead(BaseModel):
    kind: str
    payment: PaymentRead
    default_amount: Decimal
    removed: list[DeletionRowRead]
    kept: list[DeletionRowRead] = []
    series_after: SeriesAfterRead
    apply_endpoint: Optional[str] = None
    apply_body: Optional[dict] = None
    applied: bool = False
    removed_ids: list[uuid.UUID] = []
