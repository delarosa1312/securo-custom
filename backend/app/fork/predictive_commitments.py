"""Predictive forecast: explicit commitments versus patterns inferred from history (#84, D-029).

- An installment parcel is the payment of one purchase that ends: it never forms a detected pattern.
- ``include_detected`` false leaves detected patterns out; ``explain`` returns each event's source, totals per
  source and the overdue unrecorded occurrences (reported only: they count nowhere, Q12).
"""
from __future__ import annotations

from typing import Any


def is_installment_parcel(tx: Any) -> bool:
    """A parcel of a native, recognized or provider-synced installment purchase."""
    return tx.total_installments is not None or tx.installment_series_id is not None
