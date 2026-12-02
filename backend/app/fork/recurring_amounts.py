"""Fork #43: a recurring transfer's destination amount takes upstream's bounds on ``amount`` (#1873).

``destination_amount`` is ``Numeric(15, 2)`` like ``amount``, so it is greater than zero, at most
9999999999999.99 and rounded to cents, with the same messages as ``bounded_money``. ``None`` stays allowed: a
transfer between accounts in one currency has no destination amount.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Optional

from pydantic import AfterValidator

from app.core.money import bounded_money


def bounded_destination_amount(value: Optional[Decimal]) -> Optional[Decimal]:
    return bounded_money(value, "destination_amount") if value is not None else None


DestinationAmount = Annotated[Optional[Decimal], AfterValidator(bounded_destination_amount)]
