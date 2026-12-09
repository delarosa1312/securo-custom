"""Server-checked MCP proposals (#159, D-051).

An external client's proposal tool used to apply on a first call with `apply=true`, with whatever arguments it
carried, as often as it was called. Here the server holds the preview: a preview hands out a `proposal_id`, and an
apply must present it. The server then checks that the id belongs to this tool, workspace and user, that the
arguments are the previewed ones, and that rerunning the preview (no writes) gives the same fingerprint, claims the
id atomically, applies once, and keeps the result so a retry gets the same answer instead of a second write.

Called from `mcp_server.registry.call_tool` for every tool registered with `is_proposal=True`, so no tool changes.
The in-app agent (`ctx.external` false) keeps its behavior; only a stray `proposal_id` argument is dropped.
Every proposal result also carries `status` (`preview` | `applied` | `rejected`) and, when rejected, `error_code`.
Existing keys (`error`, `applied`, ids, existing `error_code` values) are never reworded.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from typing import Any

from mcp_server.registry import ToolSpec

logger = logging.getLogger(__name__)

PROPOSAL_TTL_SECONDS = 24 * 3600
# An apply that never finished (process killed) must not lock its id for a day.
CLAIM_TTL_SECONDS = 120
KEY_PREFIX = "securo:mcp:proposal:"
CONTROL_FIELDS = ("apply", "proposal_id")

PROPOSAL_ID_FIELD: dict[str, Any] = {
    "type": "string",
    "maxLength": 100,
    "description": (
        "External clients only. The `proposal_id` returned by this tool's preview. Required together with "
        "apply=true, with the same arguments as the preview."
    ),
}

STATUS_PREVIEW = "preview"
STATUS_APPLIED = "applied"
STATUS_REJECTED = "rejected"

PREVIEW_REQUIRED = "preview_required"
STALE_PROPOSAL = "stale_proposal"
PROPOSAL_NOT_FOUND = "proposal_not_found"
PROPOSAL_IN_PROGRESS = "proposal_in_progress"
STORE_UNAVAILABLE = "proposal_store_unavailable"
NOT_APPLIED = "not_applied"

_MESSAGES = {
    PREVIEW_REQUIRED: "Nothing was changed. Show this preview to the user and, once they agree, call this tool again "
    "with apply=true, the same arguments and this proposal_id.",
    STALE_PROPOSAL: "Nothing was changed. The arguments or the data differ from the preview that was shown. Show "
    "this fresh preview to the user and apply with the new proposal_id once they agree.",
    PROPOSAL_NOT_FOUND: "Nothing was changed. This proposal_id is unknown, expired or belongs to another tool, "
    "workspace or user. Show this preview to the user and apply with the new proposal_id once they agree.",
    PROPOSAL_IN_PROGRESS: "Nothing was changed by this call. Another call is applying this proposal right now; "
    "repeat it in a moment to read the result.",
    STORE_UNAVAILABLE: "Nothing was changed. The proposal store is unreachable, so changes cannot be applied right "
    "now. Previews still work; try again later.",
    NOT_APPLIED: "Nothing was changed. The tool returned the preview again instead of applying it.",
}


def with_proposal_id_fields(tools: list[dict[str, Any]], proposals: set[str]) -> None:
    """Add the optional `proposal_id` input to every proposal tool in a `tools/list` payload (copies the schema)."""
    for item in tools:
        if item["name"] not in proposals:
            continue
        schema = dict(item["inputSchema"])
        properties = dict(schema.get("properties") or {})
        if "apply" in properties and "proposal_id" not in properties:
            properties["proposal_id"] = PROPOSAL_ID_FIELD
            schema["properties"] = properties
            item["inputSchema"] = schema


def error_code_for(error: str) -> str:
    """Map an existing `error` string to a stable code. The string itself is never changed."""
    text = error.lower()
    if "not found" in text or "not visible" in text or text.startswith("unknown category") or "does not exist" in text:
        return "not_found"
    if "duplicate" in text or "already exists" in text:
        return "duplicate"
    if "nothing to change" in text or "no changes" in text or "already read like" in text or "already has that" in text:
        return "no_change"
    if "already" in text or "closed account" in text or "synced" in text or "cannot be edited" in text:
        return "conflict"
    return "validation"


def envelope(result: Any, status: str, error_code: str | None = None) -> Any:
    """`status` and, when rejected, `error_code` on a result dict. Any other shape is returned as it is.

    An existing top-level `status` key (a record's own status, one tool) moves to `record_status`: the envelope
    needs the name, and the value is not lost.
    """
    if not isinstance(result, dict):
        return result
    out = dict(result)
    if "status" in out and out["status"] not in (STATUS_PREVIEW, STATUS_APPLIED, STATUS_REJECTED):
        out["record_status"] = out.pop("status")
    out["status"] = status
    if status == STATUS_REJECTED:
        existing = out.get("error_code")
        out["error_code"] = existing if existing else error_code or "validation"
    return out


def classify(result: Any) -> Any:
    """A result with no proposal bookkeeping: `rejected` when it carries an `error`, else `preview`."""
    if isinstance(result, dict) and result.get("error"):
        return envelope(result, STATUS_REJECTED, error_code_for(str(result["error"])))
    return envelope(result, STATUS_PREVIEW)


def args_hash(arguments: dict[str, Any]) -> str:
    payload = {k: v for k, v in arguments.items() if k not in CONTROL_FIELDS}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def fingerprint(preview: Any) -> str:
    return hashlib.sha256(json.dumps(preview, sort_keys=True, default=str).encode()).hexdigest()


class _StoreUnavailable(Exception):
    pass


async def _redis():
    from app.core import redis as redis_module

    try:
        return await redis_module.get_redis()
    except Exception as exc:  # noqa: BLE001
        raise _StoreUnavailable(str(exc)) from exc


async def _load(client, proposal_id: str) -> dict[str, Any] | None:
    try:
        raw = await client.get(KEY_PREFIX + proposal_id)
    except Exception as exc:  # noqa: BLE001
        raise _StoreUnavailable(str(exc)) from exc
    if not raw:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


async def _save(client, proposal_id: str, record: dict[str, Any]) -> None:
    try:
        await client.set(KEY_PREFIX + proposal_id, json.dumps(record, default=str), ex=PROPOSAL_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        raise _StoreUnavailable(str(exc)) from exc


async def _claim(client, proposal_id: str) -> bool:
    try:
        return bool(await client.set(f"{KEY_PREFIX}{proposal_id}:claim", "1", nx=True, ex=CLAIM_TTL_SECONDS))
    except Exception as exc:  # noqa: BLE001
        raise _StoreUnavailable(str(exc)) from exc


async def _release(client, proposal_id: str) -> None:
    try:
        await client.delete(f"{KEY_PREFIX}{proposal_id}:claim")
    except Exception:  # noqa: BLE001
        logger.warning("could not release the claim on proposal %s; it expires on its own", proposal_id)


def _rejected(preview: Any, code: str, proposal_id: str | None = None) -> Any:
    out = envelope(preview, STATUS_REJECTED, code)
    if isinstance(out, dict):
        out["applied"] = False
        out["error"] = _MESSAGES[code]
        if proposal_id:
            out["proposal_id"] = proposal_id
    return out


def _no_store(code: str = STORE_UNAVAILABLE) -> dict[str, Any]:
    return {"applied": False, "status": STATUS_REJECTED, "error_code": code, "error": _MESSAGES[code]}


async def _call(spec: ToolSpec, session, ctx, arguments: dict[str, Any], apply: bool) -> Any:
    clean = {k: v for k, v in arguments.items() if k not in CONTROL_FIELDS}
    return await spec.handler(session=session, ctx=ctx, **clean, apply=apply)


async def _issue(client, spec: ToolSpec, ctx, workspace_id, arguments: dict[str, Any], preview: Any) -> str:
    proposal_id = "prp_" + uuid.uuid4().hex
    await _save(
        client,
        proposal_id,
        {
            "tool": spec.name,
            "workspace_id": str(workspace_id),
            "user_id": str(ctx.user_id),
            "args_hash": args_hash(arguments),
            "fingerprint": fingerprint(preview),
            "state": "pending",
        },
    )
    return proposal_id


async def _fresh_preview(spec, session, ctx, workspace_id, arguments, code: str, client) -> Any:
    """The rejection that carries a new preview and, when the preview is clean, a new id (one call to recover)."""
    preview = await _call(spec, session, ctx, arguments, False)
    if isinstance(preview, dict) and preview.get("error"):
        return classify(preview)
    new_id = None
    try:
        new_id = await _issue(client, spec, ctx, workspace_id, arguments, preview)
    except _StoreUnavailable:
        return _no_store()
    return _rejected(preview, code, new_id)


async def run_proposal(spec: ToolSpec, session, ctx, workspace_id, arguments: dict[str, Any] | None) -> Any:
    arguments = dict(arguments or {})
    properties = (spec.parameters or {}).get("properties") or {}
    if not ctx.external or "apply" not in properties:
        # Internal runtime (and any tool without an apply switch): exactly as before.
        arguments.pop("proposal_id", None)
        return await spec.handler(session=session, ctx=ctx, **arguments)

    proposal_id = arguments.get("proposal_id")
    wants_apply = bool(arguments.get("apply"))

    if not wants_apply:
        preview = await _call(spec, session, ctx, arguments, False)
        if isinstance(preview, dict) and preview.get("error"):
            return classify(preview)
        try:
            client = await _redis()
            new_id = await _issue(client, spec, ctx, workspace_id, arguments, preview)
        except _StoreUnavailable:
            # Previews still work; an apply will say why it cannot go ahead.
            return envelope(preview, STATUS_PREVIEW)
        out = envelope(preview, STATUS_PREVIEW)
        if isinstance(out, dict):
            out["proposal_id"] = new_id
        return out

    try:
        client = await _redis()
        return await _apply(spec, session, ctx, workspace_id, arguments, proposal_id, client)
    except _StoreUnavailable:
        return _no_store()


async def _apply(spec, session, ctx, workspace_id, arguments, proposal_id, client) -> Any:
    if not isinstance(proposal_id, str) or not proposal_id:
        return await _fresh_preview(spec, session, ctx, workspace_id, arguments, PREVIEW_REQUIRED, client)

    record = await _load(client, proposal_id)
    # An id that is not ours is answered like an unknown one: nothing says it exists for someone else.
    if (
        record is None
        or record.get("tool") != spec.name
        or record.get("workspace_id") != str(workspace_id)
        or record.get("user_id") != str(ctx.user_id)
    ):
        return await _fresh_preview(spec, session, ctx, workspace_id, arguments, PROPOSAL_NOT_FOUND, client)

    if record.get("args_hash") != args_hash(arguments):
        return await _fresh_preview(spec, session, ctx, workspace_id, arguments, STALE_PROPOSAL, client)

    if record.get("state") == "applied":
        return _replayed(record)

    if not await _claim(client, proposal_id):
        return _no_store(PROPOSAL_IN_PROGRESS)
    try:
        # Another call may have finished between the read and the claim.
        record = await _load(client, proposal_id) or record
        if record.get("state") == "applied":
            return _replayed(record)

        current = await _call(spec, session, ctx, arguments, False)
        if isinstance(current, dict) and current.get("error"):
            return classify(current)
        if fingerprint(current) != record.get("fingerprint"):
            return await _fresh_preview(spec, session, ctx, workspace_id, arguments, STALE_PROPOSAL, client)

        try:
            result = await _call(spec, session, ctx, arguments, True)
        except Exception:
            await session.rollback()
            raise
        if not isinstance(result, dict):
            return result
        if result.get("error"):
            await session.rollback()
            return classify(result)
        if result.get("applied") is False or fingerprint(result) == fingerprint(current):
            return _rejected(result, NOT_APPLIED)
        applied = envelope({"applied": True, **result}, STATUS_APPLIED)
        record.update({"state": "applied", "result": applied})
        try:
            await _save(client, proposal_id, record)
        except _StoreUnavailable:
            logger.error("proposal %s applied but its result could not be stored", proposal_id)
        return applied
    finally:
        await _release(client, proposal_id)


def _replayed(record: dict[str, Any]) -> Any:
    stored = record.get("result")
    out = dict(stored) if isinstance(stored, dict) else {"status": STATUS_APPLIED, "applied": True}
    out["replayed"] = True
    return out


def classify_failure(kind: str, message: str) -> dict[str, Any]:
    """structuredContent for an `isError` result of a proposal tool (access denied or invalid argument)."""
    code = "forbidden" if kind == "forbidden" else "validation"
    return {"status": STATUS_REJECTED, "error_code": code, "error": message, "applied": False}
