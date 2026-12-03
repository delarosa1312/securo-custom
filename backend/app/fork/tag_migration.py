"""#122 (D-043): imported tag markers become native tags, preview first.

Securo's tags are hashtags in a transaction's notes (`#work`, found by ``_parse_hashtags``, filtered and listed
from there). The migration writes tags it could not make into a hashtag as a notes line,
``Tags (Meu Dinheiro): ["name one", "other"]``. This module reads that line and appends the matching hashtags
(`name one` becomes `#name-one`) with upstream's ``notes_with_tags_added``, so a tag already in the notes is never
added twice and a second run changes nothing. The marker line and every other character of the notes stay.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services.transaction_service import _TAG_CHAR_CLASS, _parse_hashtags, notes_with_tags_added

MARKER = re.compile(r"^[ \t]*Tags \(Meu Dinheiro\):[ \t]*(\[.*\])(?:[ \t]+#\S+)*[ \t]*$", re.MULTILINE)  # hashtags we appended may trail the line
NOTES_LIMIT = 1000  # transactions.notes is String(1000)
CHANGED = "These transactions changed since the preview; preview again"
_UNSUPPORTED = re.compile(rf"(?:(?!{_TAG_CHAR_CLASS}).)+", re.DOTALL)


class TagMigrationRefused(ValueError):
    def __init__(self, message: str, code: str = "changed") -> None:
        super().__init__(message)
        self.code = code


def hashtag(name: str) -> str | None:
    """The native tag for an imported name: unsupported characters become a hyphen; None when nothing is left."""
    cleaned = _UNSUPPORTED.sub("-", name.strip()).strip("-")
    return f"#{cleaned}" if cleaned else None


def imported_names(notes: str | None) -> list[str]:
    """The tag names in the marker lines of ``notes``, in order, each once."""
    names: list[str] = []
    for match in MARKER.finditer(notes or ""):
        try:
            parsed = json.loads(match.group(1))
        except ValueError:
            continue
        for item in parsed if isinstance(parsed, list) else []:
            if isinstance(item, str) and item.strip() and item not in names:
                names.append(item)
    return names


def plan(notes: str | None) -> dict[str, Any] | None:
    """What migrating these notes does, or None when there is nothing to do."""
    names = imported_names(notes)
    if not names:
        return None
    tags, unusable = [], []
    for name in names:
        tag = hashtag(name)
        if tag is None:
            unusable.append(name)
        elif tag not in tags:
            tags.append(tag)
    present = set(_parse_hashtags(notes))
    to_add = [tag for tag in tags if tag not in present]
    updated = notes_with_tags_added(notes, to_add) if to_add else notes
    too_long = updated is not None and len(updated) > NOTES_LIMIT
    return {
        "tags": tags, "to_add": to_add, "already": [tag for tag in tags if tag in present], "unusable": unusable,
        "new_notes": updated, "too_long": too_long,
    }


async def _candidates(session: AsyncSession, workspace_id: uuid.UUID, ids: set[uuid.UUID] | None = None, lock: bool = False):
    query = select(Transaction).where(
        Transaction.workspace_id == workspace_id, Transaction.notes.ilike("%Tags (Meu Dinheiro)%"),
    ).order_by(Transaction.date, Transaction.id).execution_options(populate_existing=True)
    if ids is not None:
        query = query.where(Transaction.id.in_(ids))
    if lock:
        query = query.with_for_update()
    return list((await session.execute(query)).scalars().all())


async def list_tags(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every tag in use (a hashtag in notes) with how many transactions carry it. Reads only."""
    counts: dict[str, int] = {}
    rows = await session.execute(select(Transaction.notes).where(
        Transaction.workspace_id == workspace_id, Transaction.notes.ilike("%#%")))
    for (notes,) in rows.all():
        for tag in set(_parse_hashtags(notes)):
            counts[tag] = counts.get(tag, 0) + 1
    return [{"tag": tag, "transactions": count} for tag, count in sorted(counts.items(), key=lambda i: (-i[1], i[0]))]


async def preview(session: AsyncSession, workspace_id: uuid.UUID, limit: int = 200) -> dict[str, Any]:
    """The transactions that carry an imported marker and what each would get. Reads only."""
    items, totals = [], {"transactions": 0, "to_change": 0, "already_done": 0, "unusable": 0, "too_long": 0}
    new_tags: set[str] = set()
    for tx in await _candidates(session, workspace_id):
        found = plan(tx.notes)
        if found is None:
            continue
        totals["transactions"] += 1
        totals["unusable"] += len(found["unusable"])
        if found["too_long"]:
            totals["too_long"] += 1
        elif found["to_add"]:
            totals["to_change"] += 1
            new_tags.update(found["to_add"])
        else:
            totals["already_done"] += 1
        if found["to_add"] and not found["too_long"] and len(items) < limit:
            items.append({
                "id": str(tx.id), "date": tx.date.isoformat(), "description": tx.description,
                "add": found["to_add"], "unusable": found["unusable"], "notes_after": found["new_notes"],
            })
    return {
        "kind": "migrate_imported_tags", **totals, "new_tags": sorted(new_tags), "items": items,
        "truncated": totals["to_change"] > len(items),
        "apply_endpoint": "POST /api/tags/migrate-imported",
        "apply_body": {"transaction_ids": [item["id"] for item in items]},
    }


async def apply(session: AsyncSession, workspace_id: uuid.UUID, transaction_ids: list[uuid.UUID]) -> dict[str, Any]:
    """Append the hashtags to exactly these transactions' notes (those still needing it); nothing else changes."""
    wanted = set(transaction_ids)
    if not wanted or len(wanted) != len(transaction_ids):
        raise TagMigrationRefused(CHANGED)
    try:
        rows = await _candidates(session, workspace_id, wanted, lock=True)
        if {row.id for row in rows} != wanted:
            raise TagMigrationRefused(CHANGED)  # a row that is not ours, or lost its marker
        changed = skipped = 0
        for row in rows:
            found = plan(row.notes)
            if found is None or not found["to_add"] or found["too_long"]:
                skipped += 1
                continue
            row.notes = found["new_notes"]
            changed += 1
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    return {"applied": True, "changed": changed, "skipped": skipped}
