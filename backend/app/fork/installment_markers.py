"""#28: the parcel markers an export leaves in a row, and the limits recognition works within.

A keyword marker ("PARC 03/10", "PARC03/10", "Parcela 2 de 6", "Parcela 2/6") or the migration's note line
("Parcela (...): 3/10") names a parcel. A bare "3/10" is not read: "01/26" is as often a reference month as a parcel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_COUNT = 72
# Days between two parcels one number apart; a card bill moves by a few days from month to month.
STEP_MIN_DAYS, STEP_MAX_DAYS = 20, 40
# How far a parcel's amount may move from the previous one and stay in the same purchase.
AMOUNT_SHARE, AMOUNT_FLOOR = "0.05", "1.00"
# An existing parcel this close in date, with the same account, count, number and amount, is the same charge. Wide
# enough for a purchase-day date against a statement date; parcels a month apart never come this close.
DUPLICATE_DAYS = 20

_KEYWORD = re.compile(r"\b(?:parcela|parc)\.?\s*(\d{1,3})\s*(?:/|de)\s*(\d{1,3})\b", re.IGNORECASE)
_NOTE_LINE = re.compile(r"^\s*parcela\b[^:\n]*:\s*(\d{1,3})\s*/\s*(\d{1,3})\s*$", re.IGNORECASE | re.MULTILINE)
_EDGES = " -:/.,*()#"

DESCRIPTION, NOTE = "description", "note"


@dataclass(frozen=True)
class Marker:
    number: int
    count: int
    where: str  # DESCRIPTION or NOTE
    base: str  # the description without the marker, casefolded, to group the parcels of one purchase


def _base(text: str) -> str:
    return " ".join(text.split()).strip(_EDGES).casefold()


def _valid(number: int, count: int) -> bool:
    return 1 <= number <= count and 2 <= count <= MAX_COUNT


def find(description: str | None, notes: str | None) -> Marker | None:
    """The parcel this row says it is, or None."""
    text = description or ""
    hit = _KEYWORD.search(text)
    if hit and _valid(int(hit[1]), int(hit[2])):
        return Marker(int(hit[1]), int(hit[2]), DESCRIPTION, _base(text[: hit.start()] + " " + text[hit.end() :]))
    note = _NOTE_LINE.search(notes or "")
    if note and _valid(int(note[1]), int(note[2])):
        return Marker(int(note[1]), int(note[2]), NOTE, _base(text))
    return None
