# MCP tool text convention

For anyone adding or editing a tool in `backend/mcp_server/tools/` (fork #158, D-050). External MCP clients (ChatGPT
among them) read every description and parameter description as untrusted content, and treat text that tells the
assistant how to behave or what to say as a prompt injection. The tool text therefore states facts about the tool.

## The convention

A description says, in the third person and present tense:

1. what the tool does and which tool family it belongs to (read, preview, preview and apply);
2. what it reads or changes, with scope and limits (workspace, date range, page size, currencies);
3. how it is authorized (an external MCP token with write access for `apply=true`; the workspace role is rechecked on
   every call);
4. the fields the result carries, when a caller needs them.

It does not:

- address the reader ("you", "the user MUST ...", "tell the user", "ask the user", "do not silently ...");
- prescribe wording for the reader's replies ("describe results as ...", "NEVER say 'Done'");
- name the model, the assistant or the LLM as an audience;
- use modal capitals (MUST, NEVER, ALWAYS, STRICT, IMPORTANT, REQUIRES).

Safety facts stay, phrased as server behaviour: "the server executes only a current, unchanged preview, once" instead
of "never apply without confirmation". A fact about the data may use "never" in lower case ("never below zero", "is
never touched"). Hints about tool order ("Call list_budgets first to find the budget_id") are allowed: they describe a
data dependency. Behaviour guidance for Securo's own agent goes in `_RUNTIME_GUARDRAIL`
(`backend/app/agents/runtime/executor.py`), never in tool text. `error` values keep their wording.

`backend/tests/fork/test_mcp_tool_text.py` scans every tool description and parameter description for these patterns
and fails the build, so a new tool follows the convention.

## Proposals

Every `propose_*` description opens with the one shared paragraph (`_PROPOSAL_PREFACE` in `proposals.py`), followed by
the tool's own sentence. Do not write a second paragraph about confirmation in a tool.

Apply-only arguments say "Applies only with `apply=true`" in their own description. The list is `APPLY_ONLY` in `backend/app/fork/mcp_proposals.py` (the arguments the stale check ignores, #159); a test pins the descriptions to it. `propose_cancel_installments.transaction_ids` also scopes the preview, so its text says the apply must send the same ids; `undo_series_id` selects the undo preview and is not apply-only.

## Annotations

| Hint | Rule |
| --- | --- |
| `title` | a short human name ("Create payee"); derived from the tool name, with a few overrides in `fork_tool_hints.py`; also a top-level `title` on the tool |
| `readOnlyHint` | true for every tool that is not a `propose_*`; a test runs each one and fails on any INSERT, UPDATE or DELETE (limit: a read that converts currencies can fill the shared exchange-rate cache; no ledger row changes) |
| `readOnlyHint` false | every `propose_*`: it executes with `apply=true` for an external token. A preview-by-default tool still writes, so it is never marked read-only |
| `destructiveHint` false | only the proposals in `ADDITIVE_PROPOSALS` (their apply only inserts rows; `propose_create_transaction` is not one, its save can pair the new row with an existing one as a transfer leg); every other proposal omits it, which the spec reads as true. `propose_create_rule` is not additive: it can overwrite categories of existing transactions |
| `idempotentHint` true | every `propose_*`: an apply with the same `proposal_id` returns the stored result and writes nothing more (D-051, `mcp-apply.md`); reads omit it |
| `openWorldHint` false | every tool; nothing reaches outside Securo's ledger |

Annotations are hints for clients. They never replace server-side authorization.

## Before and after

### The shared proposal paragraph (52 tools)

Before:

> [PROPOSAL, PREVIEW ONLY, NOT EXECUTED. The user MUST confirm before the change happens. In Securo's UI an Apply button + diff card render automatically, do not duplicate the details in your reply. When you are running through an external MCP client (no Apply button in chat), pass apply=true on a follow-up call AFTER the user explicitly confirms in the conversation. Never set apply=true on the first call. Describe results as 'I prepared a proposal…' / 'Here's a preview…', NEVER as 'I created' / 'Done' / 'Ready' unless the response includes applied=true.]

After:

> Preview by default: returns the proposed change with `status: preview` and a `proposal_id`; nothing is written. Execution: the same tool with `apply=true`, that `proposal_id` and the same arguments, together with any apply-only arguments the tool's schema names (such as `allow_duplicate`), once the user has approved the previewed change; it runs for an external MCP token with write access to this workspace, once, and only while that preview is current and unchanged. Otherwise nothing is written and the result carries `status: rejected`, an `error_code` and a fresh preview.

### propose_create_payee (the first tool ChatGPT blocked)

Before: the old paragraph, then "Build a preview for adding a payee (counterparty) that does not exist yet. Returns any payee that already uses the same name, because the workspace refuses duplicates. `tax_ids` are validated on preview, so an invalid document is refused before anything is written."
Annotations before: `readOnlyHint` false, `openWorldHint` false (destructive by default).

After: the new paragraph, then the same tool sentence.
Annotations after: `title` "Create payee", `readOnlyHint` false, `destructiveHint` false, `idempotentHint` true, `openWorldHint` false.

### propose_update_transaction (the second)

Before: the old paragraph, then the tool sentence (unchanged).
Annotations before: `readOnlyHint` false, `openWorldHint` false.
After: the new paragraph, then the same tool sentence. Annotations: `title` "Update transaction", `readOnlyHint` false, `idempotentHint` true, `openWorldHint` false; `destructiveHint` stays at the spec default (true) because it edits existing rows.

### propose_categorize

Before: "... left as is (`skipped_split_count`). Tell the user, and change its parts in the app instead."
After: "... left as is (`skipped_split_count`); its parts are changed in the app."

### propose_create_budget

Before: "STRICT: if the user mentions a category that does NOT match an existing one (call list_categories first to verify), do not silently substitute a different category, instead, ask the user to confirm an alternative or call propose_create_category first to add the missing one."
After: "The category must already exist (list_categories returns the ids); propose_create_category adds a missing one."

### list_transactions

Before: "If you only need a count (e.g. 'how many uncategorized?'), call with limit=1 and read `total` instead of paginating through everything. ... use the `currency` filter, don't text-search the description."
After: "A count alone (e.g. 'how many uncategorized?') is `total` with limit=1, with no need to page through everything. ... is the `currency` filter, not a text search on the description."

### list_groups

Before: "... so a single call gives the model everything it needs to propose a transaction with equal/exact/percent splits."
After: "... which is enough to propose a transaction with equal/exact/percent splits."

### The `apply` parameter

Before: "External clients only. When true (and the call is authenticated with an external MCP token), executes the change instead of returning a preview. Ignored by Securo's internal runtime."
After: "External MCP tokens only. When true, executes the change instead of returning a preview. Securo's built-in agent never sets it."

### propose_create_goal, parameter `initial_amount`

Before: "How much you've already saved". After: "Amount already saved".

## Where the behaviour guidance went

Securo's own agent still needs "a preview is not a completed change", "the diff card renders by itself" and "never
pass `apply`". They are rule 1 of `_RUNTIME_GUARDRAIL` (a system prompt, where assistant behaviour belongs), covered by
`test_in_app_agent_prompt_still_says_a_preview_is_a_preview`.

## Manual validation in ChatGPT (not automated, not claimed)

Run by Matheus with the personal and business connections after the release. This guide does not say ChatGPT is fixed.

1. Reconnect or refresh the connector so ChatGPT re-reads the tool list; open the tool list and confirm titles such as
   "Create payee" and that no description starts with "[PROPOSAL".
2. Ask for a new payee with a synthetic name and a valid CNPJ; expect a preview, then approve and expect the payee.
3. Ask to change a transaction's payee and add an invoice reference to its notes; same sequence.
4. Repeat each call five times over a day, with and without ChatGPT's own tool approval on; note any "blocked by
   OpenAI's safety checks" message with the time and tool name.
5. Confirm the "potentially unsafe instructions" warning no longer appears when the connector is added.
