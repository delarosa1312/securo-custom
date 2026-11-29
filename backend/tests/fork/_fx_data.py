"""#20 dataset: three currencies whose rates move between saving, a past month and today. Synthetic data only.

Primary BRL. Today is 2026-11-20 (`_budget_data.TODAY`). USD -> BRL: 5.00 (1 Sep), 5.20 (10 Oct), 5.40 (31 Oct),
6.00 (today); USD -> EUR: 0.80 (1 Sep), 0.75 (today), so EUR -> BRL 6.25, 6.50, 6.75, 8.00. Every row and rule
was saved on 1 Sep, so a future one carries the 1 Sep conversion.

Holdings: Checking 1,000 BRL and Savings 500 BRL (the harness base), Travel 130 USD, Euro 100 EUR (opened 1 Sep).
- A: posted 30 USD on 10 Oct, saved R$ 156.00.
- G: posted 2 USD on 5 Nov saved without a conversion (no rate then): reads at 5 Nov's rate (5.40), R$ 10.80.
- B: pending 10 USD on 28 Nov, Trips, saved R$ 50.00.
- C: rule 10 USD on the 25th, Trips, saved R$ 50.00.
- D: transfer rule 20 USD from Travel to Checking on the 27th, receiving 110 BRL.
- E: pending transfer of 10 EUR from Euro to Travel on 3 Dec, receiving 12 USD.
- F: posted future installment 5 EUR on 5 Dec, saved R$ 31.25.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.account import Account
from app.models.category import Category
from tests.fork import _budget_data as data
from tests.fork import _projection_data as pdata

D = date
RATES = {
    "BRL": [(D(2026, 9, 1), "5.00"), (D(2026, 10, 10), "5.20"), (D(2026, 10, 31), "5.40"), (D(2026, 11, 20), "6.00")],
    "EUR": [(D(2026, 9, 1), "0.80"), (D(2026, 11, 20), "0.75")],
}

# Every balance view, all accounts, at the harness dates (each day's rate before today, today's after).
EXPECTED_ALL = {
    D(2026, 10, 31): Decimal("2715.00"),  # 1,500 + 100 x 5.40 + 100 x 6.75
    D(2026, 11, 10): Decimal("2704.20"),  # 1,500 + 98 x 5.40 + 100 x 6.75
    D(2026, 11, 20): Decimal("2888.00"),  # 1,500 + 98 x 6.00 + 100 x 8.00
    D(2026, 11, 25): Decimal("2828.00"),  # C -60
    D(2026, 11, 30): Decimal("2758.00"),  # D -120 +110, B -60
    D(2026, 12, 1): Decimal("2758.00"),
    D(2026, 12, 31): Decimal("2640.00"),  # E -80 +72, F -40, C -60, D -10
}
# Checking only: BRL, it receives D's 110 BRL each month.
EXPECTED_CHECKING = {
    D(2026, 10, 31): Decimal("1000.00"), D(2026, 11, 10): Decimal("1000.00"), D(2026, 11, 20): Decimal("1000.00"),
    D(2026, 11, 25): Decimal("1000.00"), D(2026, 11, 30): Decimal("1110.00"), D(2026, 12, 1): Decimal("1110.00"),
    D(2026, 12, 31): Decimal("1220.00"),
}
# The rate change on what was held the day before, in the Cash Flow's past window.
FX_CHANGE = {
    D(2026, 10, 10): Decimal("51.00"),  # 130 x 0.20 + 100 x 0.25
    D(2026, 10, 31): Decimal("45.00"),  # 100 x 0.20 + 100 x 0.25
    D(2026, 11, 20): Decimal("183.80"),  # 98 x 0.60 + 100 x 1.25
}


@dataclass
class Built:
    checking: Account
    travel: Account
    euro: Account
    trips: Category


async def rates(session):
    for quote, points in RATES.items():
        for when, rate in points:
            await data.usd_rate(session, quote, rate, when=when)


async def build(session, user, ws):
    b = await pdata.Base(session, user, ws).build()
    await rates(session)
    opened = pdata.OPENED
    travel = await data.account(session, user, ws, "Travel", currency="USD")
    euro = await data.account(session, user, ws, "Euro", currency="EUR")
    trips = await b.category("Trips")
    await data.budget(session, user, ws, trips, "200")
    await b.txn(travel, "130", opened, "credit", source="opening_balance", amount_primary="650.00")
    await b.txn(euro, "100", opened, "credit", source="opening_balance", amount_primary="625.00")
    await b.txn(travel, "30", D(2026, 10, 10), amount_primary="156.00")  # A
    await b.txn(travel, "2", D(2026, 11, 5))  # G, no conversion saved
    await b.txn(travel, "10", D(2026, 11, 28), status="pending", amount_primary="50.00", cat=trips)  # B
    rule = await b.rule(travel, "10", D(2026, 11, 25), cat=trips)  # C
    rule.amount_primary = Decimal("50.00")
    transfer = await b.rule(travel, "20", D(2026, 11, 27))  # D
    transfer.destination_account_id = b.checking.id
    transfer.destination_amount = Decimal("110")
    transfer.amount_primary = Decimal("100.00")
    pair = uuid.uuid4()  # E
    out_leg = await b.txn(euro, "10", D(2026, 12, 3), status="pending", source="transfer", amount_primary="62.50")
    in_leg = await b.txn(travel, "12", D(2026, 12, 3), "credit", status="pending", source="transfer",
                         amount_primary="62.50")
    out_leg.transfer_pair_id = in_leg.transfer_pair_id = pair
    await b.txn(euro, "5", D(2026, 12, 5), amount_primary="31.25")  # F
    await session.commit()
    return Built(b.checking, travel, euro, trips)


async def build_single_currency(session, user, ws):
    """A BRL-only workspace with every kind of item, to compare responses byte for byte."""
    b = await pdata.Base(session, user, ws).build()
    await rates(session)
    trips = await b.category("Trips")
    await data.budget(session, user, ws, trips, "200")
    await b.txn(b.checking, "30", D(2026, 10, 10), cat=trips)
    await b.txn(b.checking, "10", D(2026, 11, 28), status="pending", cat=trips)
    await b.rule(b.checking, "10", D(2026, 11, 25), cat=trips)
    transfer = await b.rule(b.checking, "20", D(2026, 11, 27))
    transfer.destination_account_id = b.savings.id
    await b.transfer(b.checking, b.savings, "15", D(2026, 12, 3), status="pending")
    await b.txn(b.savings, "5", D(2026, 12, 5))
    await session.commit()
    return b
