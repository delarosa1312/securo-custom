"""The primary amount both legs of a cross-currency transfer carry (fork #151).

A transfer of BRL 6,000.00 that arrives as EUR 1,000.00 is one movement of
money, so its two legs read one primary amount: the amount actually exchanged,
not each leg's own market conversion (which differs by the day's rate and made
the Cash Flow FX adjustment move when the display currency was switched and
back). One rule, shared by creation, recurring generation, the restamp and the
FX healers. The first that applies wins:

1. an amount the user typed in the primary currency, on either leg;
2. the native amount of the leg that already is in the primary currency;
3. the debit leg's market conversion at the transfer date.

Native amounts, `amount_account` and typed conversions are never written here.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from app.core.currency import same_currency

CENT = Decimal("0.01")
# `fx_rate_used` is Numeric(20, 10): store at that scale so a rerun sees no change.
RATE_SCALE = Decimal("1E-10")


def is_cross_currency_pair(debit, credit) -> bool:
    return not same_currency(debit.currency, credit.currency)


def typed_pair_amount(debit, credit, primary_currency: str) -> Optional[Decimal]:
    """Rule 1: the amount typed in the primary currency on either leg."""
    for leg in (debit, credit):
        if leg.amount_primary_typed is not None and same_currency(
            leg.amount_primary_typed_currency, primary_currency
        ):
            return Decimal(str(leg.amount_primary_typed)).quantize(CENT)
    return None


def pair_primary_amount(
    debit,
    credit,
    primary_currency: str,
    *,
    typed: Optional[Decimal] = None,
    market: Optional[Decimal] = None,
) -> Optional[Decimal]:
    """The one primary amount of a cross-currency pair, or None when no rule has one.

    `typed` is the typed amount found on either leg (rule 1) and `market` the
    debit leg's conversion (rule 3); the caller supplies them because reading
    them needs the session or the leg's own bookkeeping.
    """
    if typed is not None:
        return Decimal(str(typed)).quantize(CENT)
    for leg in (debit, credit):
        if leg.amount is not None and same_currency(leg.currency, primary_currency):
            return Decimal(str(leg.amount)).quantize(CENT)
    if market is None:
        return None
    return Decimal(str(market)).quantize(CENT)


def apply_pair_amount(debit, credit, primary: Optional[Decimal]) -> None:
    """Stamp both legs with the pair's primary amount and each leg's own rate."""
    for leg in (debit, credit):
        leg.amount_primary = primary
        amount = Decimal(str(leg.amount)) if leg.amount is not None else None
        if primary is None or not amount:
            leg.fx_rate_used = None if primary is None else leg.fx_rate_used
        else:
            leg.fx_rate_used = (primary / abs(amount)).quantize(RATE_SCALE)


async def settle_pair_amount(session, user_id, workspace_id, debit, credit) -> None:
    """After both legs are stamped: give a cross-currency pair its one primary amount."""
    from app.fork.workspace_currency import primary_currency_in

    # Each owner's rows are valued in that owner's currency (#440): a pair whose
    # legs belong to two people has no one amount to give it.
    if not is_cross_currency_pair(debit, credit) or debit.user_id != credit.user_id:
        return
    primary = await primary_currency_in(session, user_id, workspace_id)
    value = pair_primary_amount(
        debit,
        credit,
        primary,
        typed=typed_pair_amount(debit, credit, primary),
        market=debit.amount_primary,
    )
    if value is not None:
        apply_pair_amount(debit, credit, value)


async def settle_pair_of(session, tx) -> None:
    """After a healer stamped one leg: bring its partner to the pair's one amount."""
    from sqlalchemy import select

    from app.models.transaction import Transaction

    if tx.transfer_pair_id is None:
        return
    legs = (
        await session.execute(
            select(Transaction).where(
                Transaction.transfer_pair_id == tx.transfer_pair_id,
                Transaction.workspace_id == tx.workspace_id,
            )
        )
    ).scalars().all()
    by_type = {leg.type: leg for leg in legs}
    if len(legs) != 2 or set(by_type) != {"debit", "credit"}:
        return
    await settle_pair_amount(session, tx.user_id, tx.workspace_id, by_type["debit"], by_type["credit"])
