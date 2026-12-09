"""Fork #122 MCP tools: category usage and merge, category update, tags and the imported-tag migration.

The same code as the REST routes (`app/fork/category_management.py`, `app/fork/tag_migration.py`). Writes preview
first; `apply=true` from an external token with a write role performs them (`_can_apply`).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import category_management as management
from app.fork import tag_migration
from app.schemas.category import CategoryUpdate
from app.services import category_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.fork_transaction_delete import _uuid
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_ID = {"type": "string", "format": "uuid"}


def _plain(value: Any) -> Any:
    """JSON-safe: MCP serializes the result as it is, and a UUID is not."""
    return str(value) if value is not None and not isinstance(value, (bool, int, float, str)) else value


@tool(
    name="list_category_usage",
    description=(
        "List every category with what points at it: transactions (also through splits), budgets, recurring "
        "schedules, provisions, rules that assign it and forecast exclusions, and `unused` when nothing does. "
        "unused_only=true lists only the unused ones. Use it before merging or retiring a category."
    ),
    parameters={
        "type": "object",
        "properties": {"unused_only": {"type": "boolean"}},
        "additionalProperties": False,
    },
    tags=["read", "categories"],
)
async def list_category_usage(*, session: AsyncSession, ctx: CallContext, unused_only: bool = False) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    items = await management.usage_overview(session, ws_id, bool(unused_only))
    return {"items": items, "total": len(items)}


@tool(
    name="propose_merge_categories",
    description=_PROPOSAL_PREFACE
    + (
        "Merge one category into another: its transactions, split lines, budgets, recurring schedules, provisions, "
        "rules and forecast exclusions move to the target, then the source is archived (hidden, never deleted) unless "
        "archive=false, which deletes it. The preview lists what moves and any blocker (a provision never moves into "
        "a category treated as a transfer or ignored). Merging an archived, empty source again is refused."
    ),
    parameters={
        "type": "object",
        "properties": {
            "source_id": _ID, "target_id": _ID, "archive": {"type": "boolean"}, "apply": _APPLY_FIELD,
        },
        "required": ["source_id", "target_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "categories"],
)
async def propose_merge_categories(
    *, session: AsyncSession, ctx: CallContext, source_id: str, target_id: str, archive: bool = True, apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    source, target = _uuid(source_id), _uuid(target_id)
    if source is None or target is None:
        return {"error": management.NOT_FOUND}
    try:
        planned = await management.preview_merge(session, ws_id, source, target, bool(archive))
    except (category_service.CategoryTransferError, management.CategoryNotFound) as exc:
        return {"error": str(exc)}
    nothing = not any(planned["moves"].values())
    cat = await category_service.get_category(session, source, ws_id)
    if cat is not None and cat.is_hidden and nothing:
        return {"error": "This category is already merged and archived: nothing is left to move", **planned}
    if planned["blockers"] or not _can_apply(ctx, apply is True):
        return planned
    try:
        return await management.apply_merge(session, ws_id, source, target, bool(archive))
    except ValueError as exc:
        return {**planned, "error": str(exc)}


@tool(
    name="propose_update_category",
    description=_PROPOSAL_PREFACE
    + (
        "Change a category: name, icon, color, group_id, treat_as_transfer, is_ignored, is_hidden. The preview shows "
        "each field before and after. Refused when a provision counts the category and it would become a transfer or "
        "ignored, or when split transactions use it and it would be hidden or ignored."
    ),
    parameters={
        "type": "object",
        "properties": {
            "category_id": _ID,
            "name": {"type": "string", "minLength": 1, "maxLength": 100},
            "icon": {"type": "string"},
            "color": {"type": "string"},
            "group_id": {"type": ["string", "null"], "format": "uuid"},
            "treat_as_transfer": {"type": "boolean"},
            "is_ignored": {"type": "boolean"},
            "is_hidden": {"type": "boolean"},
            "apply": _APPLY_FIELD,
        },
        "required": ["category_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "categories"],
)
async def propose_update_category(
    *, session: AsyncSession, ctx: CallContext, category_id: str, apply: bool = False, **fields: Any,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    cid = _uuid(category_id)
    category = await category_service.get_category(session, cid, ws_id) if cid else None
    if category is None:
        return {"error": management.NOT_FOUND}
    try:
        data = CategoryUpdate(**fields)
    except (ValidationError, TypeError) as exc:
        return {"error": f"Invalid category fields: {exc}"}
    changes = data.model_dump(exclude_unset=True, mode="json")
    changes = {key: value for key, value in changes.items() if str(getattr(category, key, None) or "") != str(value or "")
               or isinstance(value, bool) and bool(getattr(category, key)) != value}
    if not changes:
        return {"error": "no changes provided"}
    preview = {
        "category": {"id": str(category.id), "name": category.name},
        "changes": {
            key: {"from": _plain(getattr(category, key)), "to": value} for key, value in changes.items()
        },
        "apply_endpoint": f"PATCH /api/categories/{category.id}",
    }
    try:
        await management.refuse_provision_flags(session, ws_id, category, changes)
    except category_service.CategoryVisibilityError as exc:
        return {**preview, "error": str(exc)}
    if not _can_apply(ctx, apply is True):
        return preview
    try:
        await category_service.update_category(
            session, category.id, ws_id, CategoryUpdate(**{k: v for k, v in fields.items() if k in changes}),
        )
    except (category_service.CategoryVisibilityError, category_service.CategoryGroupNotFoundError) as exc:
        return {**preview, "error": str(exc)}
    return {**preview, "applied": True}


@tool(
    name="list_tags",
    description=(
        "List the tags in use with how many transactions carry each. Native tags are hashtags in a transaction's "
        "notes (#work); a hashtag found in notes is a tag. Tags the migration kept as a notes line "
        "(\"Tags (Meu Dinheiro): [...]\") are not listed until propose_migrate_imported_tags converts them."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "tags"],
)
async def list_tags(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    items = await tag_migration.list_tags(session, ws_id)
    return {"items": items, "total": len(items)}


@tool(
    name="propose_migrate_imported_tags",
    description=_PROPOSAL_PREFACE
    + (
        "Convert tags imported as a notes line (\"Tags (Meu Dinheiro): [\\\"name one\\\"]\") into native hashtags "
        "(#name-one), appended to the notes with no duplicates; the original line and every other character of the "
        "notes stay. Without transaction_ids it returns the preview: each transaction, the tags it would get and its "
        "notes after. To apply, call again with apply=true and transaction_ids from the preview's apply_body. "
        "Running it again changes nothing."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_ids": {"type": "array", "items": _ID, "minItems": 1, "maxItems": 2000, "description": "Applies only with `apply=true`: the transactions from the preview's apply_body."},
            "apply": _APPLY_FIELD,
        },
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "tags"],
)
async def propose_migrate_imported_tags(
    *, session: AsyncSession, ctx: CallContext, transaction_ids: list[str] | None = None, apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    preview = await tag_migration.preview(session, ws_id)
    if transaction_ids is None:
        return preview
    ids = [_uuid(value) for value in transaction_ids]
    if None in ids:
        return {"error": tag_migration.CHANGED, "error_code": "changed"}
    if not _can_apply(ctx, apply is True):
        return {**preview, "selected": len(ids)}
    try:
        return await tag_migration.apply(session, ws_id, [value for value in ids if value is not None])
    except tag_migration.TagMigrationRefused as exc:
        return {"error": str(exc), "error_code": exc.code}
