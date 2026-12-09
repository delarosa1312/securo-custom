# MCP apply protocol (#159, D-051)

How an external MCP client (ChatGPT through a gateway, Claude Desktop, n8n) changes data with Securo's proposal
tools. The names and arguments of the tools are unchanged; one extra call may be needed.

## The protocol

Every tool that can write (`propose_*`, and the fork tools that preview and apply) has an optional `proposal_id`
input next to `apply`.

1. **Preview**: call the tool without `apply`. Nothing is written. The result has `status: "preview"` and a
   `proposal_id`. Show it to the user.
2. **Apply**: once the user agrees, call the same tool again with the same arguments, `apply: true` and the
   `proposal_id`. The server checks the id belongs to this tool, workspace and user, that the arguments are the
   previewed ones, and that the preview, rerun now (no writes), is unchanged. It then claims the id, applies, and keeps
   the result. The result has `status: "applied"` and `applied: true`.
3. **Retry**: the same call again returns the stored result with `replayed: true`. Nothing is written twice. Two
   calls at once: one applies, the other gets `proposal_in_progress` and can repeat.

Some tools take arguments only at the apply, because the preview's `apply_body` or refusal says so
(`transaction_ids` of the delete, payoff, cancel, recognize, settle and tag tools, `estimated_total`, `combine`,
`action`, `acknowledged`, `allow_duplicate` for the #33 repeat guard). They are not part of the preview, so adding
them at the apply is not stale; the tool still validates them (a parcel that changed is refused, a repeat is refused
until `allow_duplicate` or `acknowledged` is sent in the apply itself). `amount`, `paid_on`, `cross_account` and
`archive` may be echoed at the apply; a value other than the previewed one is stale. If you sent an apply-only
argument with the preview, the apply must send the same value. The list is `APPLY_ONLY` in
`backend/app/fork/mcp_proposals.py`. `apply` must be a real boolean.

An id lives 24 hours (Redis, already in the stack). It is single use for writing, and bound to the token's workspace
and user: the personal token cannot apply a proposal made with the business token.

## Status and error codes

Every proposal result carries `status`: `preview`, `applied` or `rejected`. A rejected result has `error_code` and
keeps its old `error` text. A refusal that is an `isError: true` result (access denied, invalid argument) also carries
`status` and `error_code` in `structuredContent`.

| `error_code` | Meaning | What to do |
| --- | --- | --- |
| `preview_required` | `apply` without a `proposal_id`. Nothing written. The result holds the preview and a new id. | Show the preview, apply with the new id. |
| `stale_proposal` | Arguments differ from the preview, or the data changed since. Nothing written. Fresh preview and a new id. | Show the fresh preview, apply with the new id. |
| `proposal_not_found` | Unknown, expired, or made by another tool, workspace or user. Fresh preview and a new id when it is valid. | Same. |
| `proposal_in_progress` | Another call is applying this id. | Repeat in a moment. |
| `proposal_store_unavailable` | Redis is unreachable. Previews still work, applies are refused. | Try later. |
| `proposal_outcome_unknown` | The server lost track of this apply midway (a crash): it may or may not have happened. A fresh preview and id follow. | Check the data before repeating. |
| `not_applied` | The tool returned the preview instead of applying (for example blockers listed in the preview). | Resolve what the preview says. |
| `validation`, `not_found`, `duplicate`, `no_change`, `conflict`, `forbidden` | The tool's own refusal, mapped from its `error` text (never reworded). `forbidden` is a read-only role or lost access. | Read `error`. |
| `changed`, `invalid`, `not_recognized` | Codes some fork tools already returned; kept as they were. | Read `error`. |

A refused apply (the tool returned an error) releases the id: fix the cause and retry with the same id. An apply
that raised is not offered again (a commit may have happened before the failure): preview again, after checking.
A retry of an id that was applied returns the stored result whatever the retry's arguments look like.

## Migration notes for existing clients

- A client that sent `apply: true` on its first call now gets `preview_required` with the preview and an id (one
  extra call, nothing written). Repeat with the id; no other change.
- Results gain `status`, `proposal_id` (previews) and `replayed` (retries). `applied`, `error`, ids and every other
  field are as before. One tool returned its own `status` (the recurring occurrence it posted); that value moved to
  `record_status`.
- The in-app agent (Securo's own runtime) is not affected: it never applies, and `proposal_id` is ignored for it.
- `tools/list` is identical for every caller (it is cached as public), so the in-app agent also sees the optional
  `proposal_id` input.
