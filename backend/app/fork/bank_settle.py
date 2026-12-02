"""#39 (B3): a bank's pending row that posts under the same id with another amount or date takes the bank's figures.

Upstream's same-id path (`connection_service._refresh_provider_values`) corrects a row's amount, type and payee from
the payload the provider sent last, but only for providers that can read that payload back
(`parse_raw_transaction`); Pluggy could not, so a posted row kept its pending amount and the sync rewrote the opening
balance row to make the ledger meet the bank's balance. No path took the bank's date. Here:

- `parse_pluggy_raw` reads a stored Pluggy payload back, as `PluggyProvider._list_transactions` read it;
- `take_bank_date` gives a pending row the bank sends again under its id (still pending, or posted) the bank's
  new date, when the row still holds the date the bank sent last (a date the user changed stays), and its effective
  date with it. Taking a pending re-read's date too keeps that check true when the row posts later.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional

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


def _installment_moved(raw: dict) -> bool:
    """Whether `_pluggy_date` moved this pending payload off its purchase date (the Mercado Pago rule)."""
    meta = raw.get("creditCardMetadata") or {}
    number, purchase = meta.get("installmentNumber"), meta.get("purchaseDate")
    return (raw.get("status") == "PENDING" and isinstance(number, int) and number > 1 and bool(purchase)
            and raw.get("date") == purchase)


def _back_to_purchase(previous_raw: dict, new_raw) -> bool:
    """A parcel the listing dated N-1 months on that posts still dated on its purchase: keep the month it was in."""
    if not _installment_moved(previous_raw) or not isinstance(new_raw, dict):
        return False
    purchase = str((previous_raw.get("creditCardMetadata") or {}).get("purchaseDate"))[:10]
    return str(new_raw.get("date") or "")[:10] == purchase


def take_bank_date(provider, transaction, txn_data, account, payee_source: str) -> None:
    """The bank's new date for a pending synced row it sends again under its own id. Must run before
    `_merge_sync_metadata`, while ``raw_data`` still holds the payload the bank sent last."""
    from app.providers.pluggy import PluggyProvider

    # Pluggy only (#39's decision): other providers keep upstream's dates.
    if not isinstance(provider, PluggyProvider) or transaction.source != "sync" or transaction.status != "pending":
        return
    if txn_data.date == transaction.date or not isinstance(transaction.raw_data, dict):
        return
    parse = getattr(provider, "parse_raw_transaction", None)
    previous = parse(transaction.raw_data, payee_source) if parse is not None else None
    if previous is None or previous.date != transaction.date:
        return
    if txn_data.status == "posted" and _back_to_purchase(transaction.raw_data, txn_data.raw_data):
        return
    transaction.date = txn_data.date
    if transaction.bill_id is None:
        apply_effective_date(transaction, account)


def keep_posted_payload(transaction, txn_data) -> Callable[[], None]:
    """A posted row the bank sends again as pending keeps the posted payload and text: they are what later reads
    compare against (`_refresh_provider_values`), so a stale read must not become the row's "last sent". Call the
    returned function after `_merge_sync_metadata`."""
    if not (transaction.status == "posted" and txn_data.status == "pending"):
        return lambda: None
    raw = dict(transaction.raw_data) if isinstance(transaction.raw_data, dict) else transaction.raw_data
    description, original = transaction.description, transaction.original_description

    def restore() -> None:
        transaction.raw_data = raw
        transaction.description, transaction.original_description = description, original

    return restore
