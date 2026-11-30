"""#39 (B3): a bank's pending row that posts under the same id with another amount or date takes the bank's figures.

Upstream's same-id path (`connection_service._refresh_provider_values`) corrects a row's amount, type and payee from
the payload the provider sent last, but only for providers that can read that payload back
(`parse_raw_transaction`); Pluggy could not, so a posted row kept its pending amount and the sync rewrote the opening
balance row to make the ledger meet the bank's balance. No path took the bank's date. Here:

- `parse_pluggy_raw` reads a stored Pluggy payload back, as `PluggyProvider._list_transactions` read it;
- `take_settled_date` gives a row that settles (pending to posted, same id) the bank's posted date, when the row
  still holds the date the bank sent last (a date the user changed stays), and its effective date with it.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.providers.base import TransactionData
from app.services.credit_card_service import apply_effective_date


def _pluggy_date(raw: dict, status: str) -> Optional[date]:
    from app.providers.pluggy import _add_months

    try:
        on = date.fromisoformat(str(raw["date"])[:10])
    except (KeyError, ValueError):
        return None
    meta = raw.get("creditCardMetadata") or {}
    number, purchase = meta.get("installmentNumber"), meta.get("purchaseDate")
    # The listing's Mercado Pago rule: an installment not billed yet dated on its purchase moves N-1 months on.
    if status == "pending" and isinstance(number, int) and number > 1 and purchase and raw.get("date") == purchase:
        try:
            return _add_months(date.fromisoformat(str(purchase)[:10]), number - 1)
        except ValueError:
            return on
    return on


def parse_pluggy_raw(raw: dict, payee_source: str = "auto") -> Optional[TransactionData]:
    """A stored Pluggy transaction payload as the listing parsed it: amount, type, date, status and payee."""
    from app.providers.pluggy import PluggyProvider

    if not raw.get("id"):
        return None
    try:
        signed = Decimal(str(raw.get("amount", 0)))
    except (InvalidOperation, ValueError):
        return None
    kind = str(raw.get("type") or "").upper()
    txn_type = "debit" if kind == "DEBIT" else "credit" if kind == "CREDIT" else ("credit" if signed >= 0 else "debit")
    status = "pending" if raw.get("status") == "PENDING" else "posted"
    on = _pluggy_date(raw, status)
    if on is None:
        return None
    return TransactionData(
        external_id=str(raw["id"]), description=raw.get("description", ""), amount=abs(signed), date=on,
        type=txn_type, currency=raw.get("currencyCode"), status=status,
        payee=PluggyProvider._extract_payee(raw, txn_type, payee_source),
    )


def take_settled_date(provider, transaction, txn_data, account, payee_source: str) -> None:
    """The bank's posted date for a synced row that settles under its own id. Must run before
    `_merge_sync_metadata`, while ``raw_data`` still holds the payload the bank sent last."""
    if transaction.source != "sync" or transaction.status != "pending" or txn_data.status != "posted":
        return
    if txn_data.date == transaction.date or not isinstance(transaction.raw_data, dict):
        return
    parse = getattr(provider, "parse_raw_transaction", None)
    previous = parse(transaction.raw_data, payee_source) if parse is not None else None
    if previous is None or previous.date != transaction.date:
        return
    transaction.date = txn_data.date
    if transaction.bill_id is None:
        apply_effective_date(transaction, account)
