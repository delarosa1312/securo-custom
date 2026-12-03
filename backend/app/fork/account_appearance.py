"""Account appearance (#119, D-040): an optional icon and colour, a household choice like the available-balance switch.

Nothing here reads or writes money. The icon is a catalogue name (lower-case words and hyphens) or one emoji, the
colour is `#RRGGBB`. An empty string is "none" (it clears the field).
"""

from __future__ import annotations

import re
from typing import Annotated, Optional

from pydantic import AfterValidator, BeforeValidator

ICON_MAX_LENGTH = 50  # the column's width, as for categories
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _blank_is_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


def _check_icon(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if len(value) > ICON_MAX_LENGTH:
        raise ValueError("icon is too long")
    if _NAME.match(value):
        return value
    # One emoji (or a sequence joined into one glyph): no ASCII letters, digits or spaces.
    if not any(ch.isascii() for ch in value) and len(value) <= 16:
        return value
    raise ValueError("icon must be an icon name or a single emoji")


def _check_color(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not _COLOR.match(value.strip()):
        raise ValueError("color must look like #0F766E")
    return value.strip().upper()


AccountIconName = Annotated[Optional[str], BeforeValidator(_blank_is_none), AfterValidator(_check_icon)]
AccountColor = Annotated[Optional[str], BeforeValidator(_blank_is_none), AfterValidator(_check_color)]
