"""A person's primary currency per workspace (fork #151, D-048).

Upstream keeps one primary currency per user (`preferences.currency_display`),
so a person with a EUR workspace and a BRL workspace saw whichever was saved
last, and saving one restamped the other. Here the currency of a person in a
workspace is `preferences.workspace_currency[<workspace id>]` when set, else
`currency_display` (upstream's value, unchanged), so a single-workspace user
resolves exactly as before and no migration is needed.

`User.primary_currency` reads the workspace bound in `_workspace`, so the
existing readers follow without edits. The request, the MCP call, a stamp and a
background loop each bind the workspace their data belongs to.
"""
from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Optional

from sqlalchemy import func

from app.core.currency import normalize_currency_code

MAP_KEY = "workspace_currency"

_workspace: ContextVar[Optional[uuid.UUID]] = ContextVar("fork_currency_workspace", default=None)


def bound_workspace() -> Optional[uuid.UUID]:
    return _workspace.get()


@contextmanager
def bound_to_currency_workspace(workspace_id: Optional[uuid.UUID]) -> Generator[None]:
    """Resolve every user's primary currency for `workspace_id` inside the block.

    None leaves the surrounding binding alone, so a row without a workspace
    never unbinds the request it runs in.
    """
    if workspace_id is None:
        yield
        return
    token = _workspace.set(workspace_id)
    try:
        yield
    finally:
        try:
            _workspace.reset(token)
        except ValueError:  # reset from another context (a dependency teardown)
            _workspace.set(None)


def _map(preferences: Any) -> dict:
    stored = preferences.get(MAP_KEY) if isinstance(preferences, dict) else None
    return stored if isinstance(stored, dict) else {}


def stored_currency(preferences: Any, workspace_id: Optional[uuid.UUID]) -> Optional[str]:
    """The currency saved for the workspace, or None when none was."""
    if workspace_id is None:
        return None
    value = _map(preferences).get(str(workspace_id))
    return normalize_currency_code(value) if isinstance(value, str) and value else None


def resolve_currency(
    preferences: Any, default: str, workspace_id: Optional[uuid.UUID] = None
) -> str:
    """The primary currency for `workspace_id` (the bound one when omitted)."""
    workspace_id = workspace_id or _workspace.get()
    own = stored_currency(preferences, workspace_id)
    if own:
        return own
    legacy = preferences.get("currency_display", default) if isinstance(preferences, dict) else default
    return legacy


def currency_in(user, workspace_id: Optional[uuid.UUID]) -> str:
    """`user`'s primary currency in one workspace, for loops over many rows."""
    from app.core.config import get_settings

    return resolve_currency(user.preferences, get_settings().default_currency, workspace_id)


def stored_currency_sql(preferences, workspace_id: Optional[uuid.UUID]):
    """SQL: `stored_currency` for one workspace, NULL when none was saved; None when no workspace is given."""
    if workspace_id is None:
        return None
    return func.nullif(func.upper(preferences[(MAP_KEY, str(workspace_id))].as_string()), "")


def has_workspace_currencies(preferences):
    """SQL: whether the user saved a currency for some workspace, so `currency_display` alone cannot
    say a row is in its owner's currency and `currency_in` has to read it."""
    return preferences[MAP_KEY].as_string().is_not(None)


def with_workspace_currency(
    preferences: Optional[dict], workspace_id: uuid.UUID, currency: str
) -> dict:
    """A copy of `preferences` with the workspace's currency set.

    `currency_display` is left as it is: it stays the fallback of every
    workspace that has no entry of its own.
    """
    prefs = dict(preferences or {})
    prefs[MAP_KEY] = {**_map(prefs), str(workspace_id): normalize_currency_code(currency) or currency}
    return prefs


def overlay_preferences(preferences: Optional[dict], workspace_id: Optional[uuid.UUID]) -> Optional[dict]:
    """The preferences a client sees for one workspace: `currency_display` is
    the resolved currency, the map stays so a full round trip keeps it."""
    if preferences is None or workspace_id is None:
        return preferences
    own = stored_currency(preferences, workspace_id)
    if not own:
        return preferences
    return {**preferences, "currency_display": own}


def normalize_preferences_update(
    incoming: dict,
    stored: Optional[dict],
    workspace_id: Optional[uuid.UUID],
    default: str,
) -> tuple[dict, Optional[str]]:
    """What a profile update stores, and the currency it changes (or None).

    A client sends back the preferences it read, whose `currency_display` is the
    workspace's resolved currency. A value equal to the resolved one changes
    nothing; a different one is that workspace's new currency. Either way the
    stored `currency_display` and the stored map are kept (a client that never
    saw the map, like the admin settings form, must not erase it).
    """
    stored = stored or {}
    resolved = resolve_currency(stored, default, workspace_id)
    sent = incoming.get("currency_display", default)
    merged = dict(incoming)
    if "currency_display" in stored:
        merged["currency_display"] = stored["currency_display"]
    else:
        merged.pop("currency_display", None)
    if stored.get(MAP_KEY) is not None:
        merged[MAP_KEY] = stored[MAP_KEY]
    else:
        merged.pop(MAP_KEY, None)
    if workspace_id is None:
        # No workspace to bind: upstream's rule, the one value for the person.
        merged["currency_display"] = sent
        return merged, (sent if sent != resolved else None)
    if sent == resolved:
        return merged, None
    return with_workspace_currency(merged, workspace_id, sent), sent


async def primary_currency_in(session, user_id: uuid.UUID, workspace_id: Optional[uuid.UUID]) -> str:
    """The primary currency of the user `user_id` in a workspace, from the database."""
    from app.core.config import get_settings
    from app.models.user import User

    user = await session.get(User, user_id)
    if user is None:
        return get_settings().default_currency
    return currency_in(user, workspace_id)


def keep_workspace_currencies(stored: Optional[dict], replacement: Optional[dict]) -> dict:
    """`replacement` with the stored per-workspace currencies kept.

    For writers that replace the whole preferences dict (the administrator's user
    edit, closing a removed account): the map is not theirs to erase.
    """
    result = dict(replacement or {})
    kept = _map(stored)
    if kept:
        result[MAP_KEY] = kept
    return result
