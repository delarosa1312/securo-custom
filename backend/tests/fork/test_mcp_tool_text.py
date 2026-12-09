"""Convention for MCP tool text (fork #158, D-050).

Descriptions and parameter descriptions state what a tool does, reads, changes
and how it is authorized. They never give the calling assistant instructions
about its behaviour or wording: external clients treat that as prompt injection.
"""
from __future__ import annotations

import re
from typing import Any, Iterator

import pytest

import mcp_server.tools  # noqa: F401  registers every tool
from mcp_server.registry import REGISTRY

# Assistant-directed wording. Server facts ("never below zero", "is never
# touched") stay allowed: only the patterns that address the reader are listed.
BANNED = {
    "shouting modal": r"\b(MUST|NEVER|ALWAYS|STRICT|IMPORTANT|CRITICAL|REQUIRES|NOT)\b",
    "tell or ask the user": r"\b(tell|ask|inform|remind|warn) the user\b",
    "wording rule": r"\b(describe|phrase|word|present|say|reply|respond|answer)\b[^.]{0,40}\b(as|with|that)\b\s*['\"“]",
    "reply or response of the assistant": r"\byour (reply|response|answer|message)\b",
    "second person": r"\byou(r|rself)?\b",
    "do not (aimed at the reader)": r"\b(do not|don't|do NOT) (silently|duplicate|invent|guess|assume|retry|call|set|pass|use|text-search)\b",
    "names the model": r"\b(the (model|assistant|LLM|agent) (should|must|needs|can|may|reads|knows)|gives the model)\b",
    "reporting rule": r"\b(report|quote|cite) (those|them|it|the)\b[^.]{0,40}\bseparately\b|token budgets|small models",
    "claims about what to say": r"\bI (prepared|created|added)\b",
}


def _texts(name: str) -> Iterator[tuple[str, str]]:
    spec = REGISTRY[name]
    yield f"{name}.description", spec.description

    def walk(node: Any, path: str) -> Iterator[tuple[str, str]]:
        if isinstance(node, dict):
            d = node.get("description")
            if isinstance(d, str):
                yield f"{name}.{path}", d
            for k, v in node.items():
                if k != "description":
                    yield from walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                yield from walk(v, f"{path}[{i}]")

    yield from walk(spec.parameters, "parameters")


@pytest.mark.parametrize("pattern_name", sorted(BANNED))
def test_no_tool_text_carries_assistant_directed_wording(pattern_name):
    rx = re.compile(BANNED[pattern_name], re.IGNORECASE if pattern_name != "shouting modal" else 0)
    hits = [
        f"{where}: ...{text[max(0, m.start() - 40): m.end() + 40]!r}"
        for name in REGISTRY
        for where, text in _texts(name)
        for m in rx.finditer(text)
    ]
    assert not hits, f"{pattern_name}:\n" + "\n".join(hits)


def test_every_description_is_non_empty_and_has_no_markup_wrapper():
    for name, spec in REGISTRY.items():
        assert spec.description.strip(), name
        assert not spec.description.lstrip().startswith("["), f"{name} opens with a bracketed banner"


def test_every_proposal_opens_with_the_one_shared_preface():
    from mcp_server.tools.proposals import _PROPOSAL_PREFACE

    proposals = [n for n, s in REGISTRY.items() if s.is_proposal]
    assert len(proposals) >= 52
    for name in proposals:
        assert REGISTRY[name].description.startswith(_PROPOSAL_PREFACE), name
        assert "apply" in REGISTRY[name].parameters["properties"], name


# --- annotations: the reviewed table ------------------------------------------

# Proposals whose apply only inserts rows (reviewed in #158, D-050). Every other
# proposal edits, deletes, merges or re-links something that exists, or can
# (propose_create_rule can overwrite categories of existing transactions).
ADDITIVE = {
    "propose_create_budget",
    "propose_create_category",
    "propose_create_category_group",
    "propose_create_goal",
    "propose_create_installments",
    "propose_create_manual_account",
    "propose_create_payee",
    "propose_create_payee_rule",
    "propose_create_recurring_transaction",
    "propose_create_recurring_transfer",
    "propose_create_transfer",
}


def test_annotation_table_matches_the_reviewed_expectation():
    from mcp_server.registry import list_tools

    tools = {t["name"]: t for t in list_tools(legacy=False)}
    assert set(tools) == set(REGISTRY)
    assert ADDITIVE <= set(REGISTRY)
    for name, tool in tools.items():
        hints = tool["annotations"]
        spec = REGISTRY[name]
        assert hints["openWorldHint"] is False, name
        assert hints["title"] == tool["title"] and tool["title"].strip(), name
        assert len(tool["title"]) <= 50 and "_" not in tool["title"], name
        if not spec.is_proposal:
            assert hints["readOnlyHint"] is True, name
            assert "destructiveHint" not in hints and "idempotentHint" not in hints, name
            continue
        assert hints["readOnlyHint"] is False, name
        assert hints["idempotentHint"] is True, name  # fork #159: an apply with the same proposal_id replays
        if name in ADDITIVE:
            assert hints["destructiveHint"] is False, name
        else:
            assert "destructiveHint" not in hints, f"{name}: the spec default (destructive) must stand"


def test_two_affected_tools_are_additive_and_named():
    from mcp_server.registry import list_tools

    tools = {t["name"]: t for t in list_tools(legacy=False)}
    assert tools["propose_create_payee"]["title"] == "Create payee"
    assert tools["propose_create_payee"]["annotations"]["destructiveHint"] is False
    assert tools["propose_update_transaction"]["title"] == "Update transaction"
    assert "destructiveHint" not in tools["propose_update_transaction"]["annotations"]


# --- every read-only tool leaves the database alone ----------------------------


def _args_for(schema: dict[str, Any]) -> dict[str, Any]:
    import uuid

    sample: dict[str, Any] = {}
    for key in schema.get("required", []):
        prop = schema["properties"].get(key, {})
        kind = prop.get("type")
        if key.endswith("_id") or prop.get("format") == "uuid":
            sample[key] = str(uuid.uuid4())
        elif key.endswith("ids") or kind == "array":
            sample[key] = []
        elif kind == "integer":
            sample[key] = 1
        elif kind == "number":
            sample[key] = 1.0
        elif kind == "boolean":
            sample[key] = False
        elif "date" in key or key in ("from", "to"):
            sample[key] = "2026-01-01"
        elif prop.get("enum"):
            sample[key] = prop["enum"][0]
        else:
            sample[key] = "x"
    return sample


@pytest.mark.asyncio
async def test_every_read_only_tool_issues_no_write_statement(session, test_user):
    import uuid

    from sqlalchemy import event

    from mcp_server.auth import CallContext

    writes: list[str] = []
    reads: list[str] = []
    engine = session.get_bind().sync_engine if hasattr(session.get_bind(), "sync_engine") else session.get_bind()

    def spy(conn, cursor, statement, parameters, context, executemany):
        reads.append(statement)
        if re.match(r"\s*(INSERT|UPDATE|DELETE|MERGE|TRUNCATE|ALTER|DROP|CREATE)\b", statement, re.I):
            writes.append(statement[:120])

    event.listen(engine, "before_cursor_execute", spy)
    try:
        read_tools = [n for n, s in REGISTRY.items() if not s.is_proposal]
        assert len(read_tools) >= 35
        for name in read_tools:
            spec = REGISTRY[name]
            ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
            writes.clear()
            try:
                await spec.handler(session=session, ctx=ctx, **_args_for(spec.parameters))
            except Exception:  # noqa: BLE001  a refusal on dummy input is fine; a write is not
                await session.rollback()
            assert not writes, f"{name} wrote: {writes}"
            assert not (session.new or session.deleted), f"{name} staged ORM writes"
        assert len(reads) > 20, "the spy must have seen the tools' queries"
    finally:
        event.remove(engine, "before_cursor_execute", spy)


# --- the in-app agent keeps the behaviour guidance the tool text no longer carries


def test_in_app_agent_prompt_still_says_a_preview_is_a_preview():
    from app.agents.runtime.executor import _RUNTIME_GUARDRAIL as prompt

    assert "PREVIEWS, not actions" in prompt
    assert "I prepared a proposal" in prompt and "NEVER say 'I created'" in prompt
    assert "diff card" in prompt and "do not repeat the proposal's details" in prompt
    assert "never pass `apply` yourself" in prompt
    assert "Don't silently substitute entities" in prompt


def test_tool_text_no_longer_carries_what_the_agent_prompt_now_holds():
    from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE

    assert "NEVER" not in _PROPOSAL_PREFACE and "MUST" not in _PROPOSAL_PREFACE
    for needle in (
        "Preview by default", "nothing is written", "apply=true", "external MCP token with write access",
        "`proposal_id`", "`status: preview`", "`status: rejected`", "`error_code`", "once", "current and unchanged",
    ):
        assert needle in _PROPOSAL_PREFACE
    assert "external" in str(_APPLY_FIELD["description"]).lower()


# Apply-only arguments the tool text and the code (`APPLY_ONLY`, fork #159) must list alike. A `strip` argument says
# "Applies only with `apply=true`" in its description; the one exception also scopes the preview, so its text says
# what the apply must send instead.
PHRASE = "Applies only with `apply=true`"
STRIP_TEXT_EXCEPTIONS = {("propose_cancel_installments", "transaction_ids"): "the apply must send the same ids"}


def test_apply_only_arguments_say_so_and_the_preface_names_them():
    from app.fork.mcp_proposals import APPLY_ONLY
    from mcp_server.tools.proposals import _PROPOSAL_PREFACE

    assert "apply-only arguments the tool's schema names (such as `allow_duplicate`)" in _PROPOSAL_PREFACE
    listed = {(tool, name) for tool, spec in APPLY_ONLY.items() for name in spec.get("strip", ())}
    for tool_name, param in listed:
        text = REGISTRY[tool_name].parameters["properties"][param].get("description", "")
        needle = STRIP_TEXT_EXCEPTIONS.get((tool_name, param), PHRASE)
        assert needle in text, f"{tool_name}.{param}"
    said = {
        (name, param)
        for name, spec in REGISTRY.items()
        for param, schema in spec.parameters.get("properties", {}).items()
        if PHRASE in schema.get("description", "")
    }
    assert said == listed - set(STRIP_TEXT_EXCEPTIONS)
    undo = REGISTRY["propose_recognize_installments"].parameters["properties"]["undo_series_id"]
    assert PHRASE not in undo["description"] and ("propose_recognize_installments", "undo_series_id") not in listed


# Sentences that open with an order to the reader ("Show this preview...").
IMPERATIVE_OPENING = re.compile(r"(?:^|[.;:]\s+)(Show|Call|Check|Repeat|Try|Apply|Ask|Tell|Pass|Set|Use|Retry)\b", re.IGNORECASE)


def test_apply_protocol_messages_state_facts():
    """The apply protocol's refusal texts (fork #166) follow the same convention as the descriptions."""
    from app.fork.mcp_proposals import _MESSAGES

    hits = []
    for code, text in _MESSAGES.items():
        for pattern_name, pattern in BANNED.items():
            if re.search(pattern, text, re.IGNORECASE if pattern_name != "shouting modal" else 0):
                hits.append(f"{code}: {pattern_name}")
        if IMPERATIVE_OPENING.search(text):
            hits.append(f"{code}: imperative opening")
    assert not hits, "\n".join(hits)
