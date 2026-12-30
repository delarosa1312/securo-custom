# Decisions

Short records of fork-level choices. Upstream's own records are in `docs/adr/`; ours never go there.
Format: context, decision, consequence. Newest last. A changed decision gets a new entry that names the old one.

## D-001 Base on v0.22.0, not on upstream main (2026-11-26)

Production runs upstream `v0.22.0` (`bde1168f`). Upstream `main` was 38 commits ahead, including migrations `132`
and `133`. Starting from the production version keeps the first custom release free of an unrelated upstream
upgrade. `main` follows stable tags only; `upstream-main` mirrors upstream `main`.

## D-002 Fork code in fork-only paths, minimal hooks in upstream files (2026-11-26)

Upstream releases every few days. Each line we change in an upstream file is a possible conflict per release.
Logic goes in `backend/app/fork/`, `backend/mcp_server/tools/fork_*.py`, `frontend/src/fork/`, `fork/`; upstream
files get a call, an import or a column. Every hook is a row in the patch inventory (`UPSTREAM.md`).

## D-003 Fork migrations are a second Alembic branch (2026-11-26, verified on PostgreSQL in #1)

Upstream ADR 0010 keeps one numbered line and renumbers on collision. A numbered migration of ours would collide
with every upstream release and force edits to applied migrations. Ours live in
`backend/alembic/fork_versions/` with branch label `fork` and ids `f001...`; deploy runs `alembic upgrade heads`.
Cost: `alembic.ini` gains `version_locations`, the migrate command and the schema test use `heads`, and we keep a
check of our own line.

Outcome (#1, scratch `pgvector/pgvector:pg16`, upstream `132` and `133` brought in on a throwaway branch):
- Root `f000` is empty, `down_revision = "131"`, `branch_labels = ("fork",)`. Until upstream adds a migration
  after `131` there is one head (`f000`); from the first sync on there are exactly two (`133` and `f000`).
- With two heads, `alembic upgrade head` fails ("Multiple head revisions"); `upgrade heads` works on a fresh
  database, on one at `131`, on one at upstream `133` and on one built before the sync. So the migrate command and
  the two PostgreSQL tests that migrate (`test_schema_matches_migrations_postgres.py`,
  `test_agent_tool_name_lengths_postgres.py`) use `heads` now, not at the first sync.
- `alembic current --check-heads` passes with both rows in `alembic_version` and fails while either line is
  behind, so upstream's startup gate keeps working unchanged.
- Upstream's `check_migration_chain.py` reads only `versions/` and stays green; `fork/tools/check_fork_migrations.py`
  checks our line (in `check.sh`).
- Downgrade our line only: `alembic downgrade fork@<target>` (for example `fork@f000` removes every fork migration).
  Never `fork@base`: the branch's base is upstream's first migration, and it starts downgrading upstream's line.
- Not changed: the Helm chart (`charts/securo`) still runs `upgrade head`; we deploy with Compose. A Helm deploy of
  the fork would need the same one-word change.

## D-004 Fork strings in fork locale bundles (2026-11-26)

Upstream requires every key in all 20 locale files and tests it. Adding our keys there means 20 conflict-prone
files per feature. Fork strings live in `frontend/src/fork/locales/en.json` and `pt-BR.json`, merged into the
`translation` namespace by one hook in `lib/i18n.ts`; other languages fall back to English. A feature prepared
for upstream moves its keys into the 20 files at that point.

## D-005 Projections are virtual (2026-11-26)

Budget-derived and historical estimates are computed at read time and never stored as transactions. Existing
"provision" recurring expenses are a workaround to retire by a guided, previewed transition, never automatically.

## D-006 CLAUDE.md is force-added (2026-11-26)

Upstream ignores `CLAUDE.md` and `.claude/`. We track ours with `git add -f` and leave `.gitignore` identical to
upstream.

## D-007 No Dashing tooling here (2026-11-26)

Dashing's coordinator and quality tools carry Dashing assumptions. This repository has four small scripts in
`fork/tools/` and a written process (`PROCESS.md`); state lives in GitHub issues and the memory folder. No
registry or orchestration framework until a concrete need shows up twice.

## D-008 E2E runs on a local Compose stack with a REST seed and a Playwright package of our own (2026-11-26)

Upstream has no end-to-end suite. `fork/tools/stack.sh` runs upstream's `docker-compose.yml` plus
`fork/stack/compose.yml` (own project name, loopback ports, project volumes, no host secrets or backup folder,
agents profile on for MCP, a scrubbed environment) built from the worktree. The backend runs from its image, not
upstream's `./backend:/app` bind mount: with the mount, root-owned folders and caches landed in the worktree and
35 host backend tests then failed on permissions. `fork/stack/seed.py` loads a synthetic data set through the
public REST API (stdlib only), so the seed follows upstream's validation instead of writing rows directly;
`backend/scripts/seed_perf.py` was not enough (no budgets, pending rows, installments or transfers). Scenarios
live in `fork/e2e/` with their own `package.json` (Playwright, the machine's Chromium), so `frontend/package.json`
stays upstream's. A scenario drives the screen, calls REST and calls MCP as an external client, and saves
screenshots and JSON responses as evidence.

## D-009 Fork fields on an upstream response only when a fork option is on (2026-11-26, #5)

The budget-aware Cash Flow mode adds a trend figure, a summary figure and an explanation block to
`GET /api/reports/cash-flow`. Adding optional fields to upstream's `ReportResponse` would put `null` keys in every
response with the mode off. Instead the fork returns `CashFlowBudgetResponse`, a subclass of `ReportResponse`, only
when `budget_forecast=true`, and the route's response model is the union of both; with the option off the body is
upstream's byte for byte (tested). Query limits stay upstream's without the option (`months` 12, upstream's exact
422), wider only with it (24). Later fork options on upstream reports (F-003, F-006) follow the same pattern.
Known edges: the route's OpenAPI advertises `months` up to 24 and a union response for every caller, and when
`months` is out of range together with another invalid parameter the 422 lists only the other one (upstream lists
both); a request with only `months` out of range gets upstream's exact body.

## D-010 F-001: the dashboard keeps computing Available balance in the browser (2026-11-26)

Upstream sums the headline from `GET /api/accounts` in the browser. F-001 keeps that and adds one predicate to the
existing filter, instead of making the dashboard call the new server route: no new request, loading state or
layout change in an upstream page. The server figure (`app/fork/available_balance.py`) uses the same inputs and
the same rule (converted balance, or the native one with `fx_fallback` when no rate exists), and the fork tests
pin both to the issue's worked example so they cannot drift apart unnoticed. The route lives under
`/api/accounts` so the existing `accounts` token scope covers it; it is mounted before upstream's accounts
router because `/{account_id}` would otherwise take the path.

## D-011 F-004: an occurrence ledger and a row lock for every schedule; a transfer occurrence is one pair (2026-11-26, #6)

Upstream's `generate_pending` reads due schedules without a lock and advances each pointer in memory, so the
hourly job and the Generate button (or two workers) can write the same occurrence twice. The fork adds
`recurring_occurrences` (migration `f002`): one row per schedule and nominal occurrence date, unique, with a
state (`generated`; `skipped` and `overridden` are reserved for F-005, #7) and the transaction it produced.
Generation takes the schedules in id order, locks each row (`SELECT ... FOR UPDATE`, re-reading its pointer) and
claims the occurrence in a savepoint before writing; a claim that loses the unique key advances the pointer and
writes nothing. This covers every schedule, not only transfers, and is tested on PostgreSQL with two racing runs,
with the lock and with the unique key alone.

A transfer schedule is an upstream `recurring_transactions` row with `destination_account_id`, and
`destination_amount` between currencies (the only rate policy: the user fixes the amount received; without it a
cross-currency schedule is refused). The source is `account_id`, the type debit, no category. Both legs of an
occurrence carry `recurring_transaction_id`, so upstream's "already generated" checks and projection suppression
see each account's leg; the month summary, which expects one row per occurrence, counts transfer schedules apart.
Projections expand a transfer schedule into two leg proxies in fork code, and views that count income and
expense drop them. Upstream's on-demand FX sync commits the session, so it runs before the pair's savepoint and
the legs are stamped from stored rates only: the pair stays one unit. That commit releases the schedule lock
early; the unique claim still keeps the occurrence single. Bank rows never match a transfer schedule or leg: on a
bank-connected account the generated pending leg stays beside the bank's own row, and on a manual account a
statement import lands beside the posted leg, as an unpaired debit, until the user resolves it (deleting a leg
deletes both legs of the pair). Upstream does upgrade an ordinary generated placeholder in place; letting it do so
for a transfer leg could rewrite one leg's amount under a tolerance and leave the pair unequal, so no matching was
added here (coordinator, 2026-11-26).

An edit that leaves a transfer's fields alone (deactivating, an end date, a new description or amount) is not
judged again, so a schedule whose account was closed can still be stopped; changing an account or the amount
received is judged in full and refused while an account is closed.

## D-012 F-006: projections agree by shared rules, not one engine (2026-11-26, #8)

The dashboard card, chart, Cash Flow report, calendar and predictive forecast keep their own code. Each gets
the smallest hook that makes it count the same components the same way (`PROJECTIONS.md`), reusing the
dashboard's helpers, and a harness (`tests/fork/test_projection_reconciliation.py`) reads every view at the same
dates so a drift fails a test. One shared engine would rewrite most of upstream's reporting and conflict with
every sync. Rules taken: rules on closed accounts never project; rows outside P&L move a balance on their own
date; the predictive forecast follows included liquid accounts and card spending and counts overdue rows
tomorrow (since D-034 every view also counts overdue unrecorded occurrences tomorrow); scheduled credits net against budget spending (Q9), never below zero. Differences that answer another
question (predictive scope and currency, accrual Cash Flow timing, the chart's current month) stay and are
listed there.

## D-013 Releases: our own images from a script, one tag variable, two rollbacks (2026-11-26, #2)

Production runs upstream's prebuilt images on Coolify. Our images replace every backend-image service and the
frontend at once, because they must agree on the migration heads. Choices:
- The release logic lives in `fork/release/` (`build.sh`, `record.py`, tested by `test.sh`), and
  `.github/workflows/fork-release.yml` only calls it: the fork had never run a workflow, and the same script
  proves itself locally. Images build from `git archive` of a commit on `main` that contains the upstream base
  tag, so nothing untracked reaches them. The image tag is the version verbatim (`v0.22.0-custom.1`); upstream's
  `type=semver` would treat `-custom.1` as a prerelease, and no `latest` is pushed.
- The production override changes images only, with one required variable `SECURO_CUSTOM_TAG` (`${...:?}`): a
  missing tag stops the deploy, and moving between custom releases is one variable. Coolify takes one compose
  file per resource, so `render.py` merges upstream's file with our overrides without interpolating into
  `fork/deploy/coolify/*.yml`, and `check.sh` fails when they are stale after an upstream sync.
- Health checks and limits start in staging only; production keeps upstream's settings until staging has run on
  them.
- Rollback A (keeps data): `alembic downgrade fork@<previous fork head>` with the new image, then the previous
  images; back to stock `alembic downgrade fork@f000` then `alembic downgrade fork@f000-1`, which removes the
  empty root. Always `fork@`: a bare `f000-1` resolves to `131` and Alembic then also downgrades every upstream
  migration above `131` (checked against Alembic's revision logic in the #2 deep review). Rollback B: restore the
  pre-deploy `pg_dump -Fc` (read to the end before anything is stopped) into a side database, swap it in, restore
  the volumes. `record.py` says which applies: a release that moved upstream's line since the previous release
  (or, for a return to stock, past the fork root's parent) can only be restored.
Rehearsed on synthetic data in #2 (DEPLOY.md, Rehearsal).

## D-014 Upstream sync: one script, a thin workflow, proposals only (2026-11-26, #3)

Upstream releases every few days and the fork must stay cheap to upgrade. `fork/tools/sync_upstream.py` (stdlib,
`git` and `gh`) holds all the logic and runs the same way by hand and in `.github/workflows/fork-upstream-sync.yml`,
which only schedules it. It merges stable release tags only, never upstream `main`; fast-forwards `upstream-main`
only with a plain push when a release is synced; trial-merges in a temporary detached worktree; and proposes a pull
request (clean) or an issue (conflicts, or a push GitHub refused). It never resolves a conflict, force-pushes,
merges, tags or deploys, and a dry run is the default. Overlaps are computed from git (files both upstream and
`main` changed since the base tag) and matched to the patch inventory, so a hook missing from the inventory shows up
as drift instead of being missed. The migration check upgrades a scratch database with `main` first and the merge
second, the deploy path. Security comes from upstream advisories first and release-note words second, since
`v0.19.0` fixed an advisory its notes do not mention.
The workflow runs in two jobs (review of #3): the release's own code (chain checks, uv, alembic) runs only in a
read-only job, and the write job runs git and `gh` only, redoing the merge and refusing unless its tree equals the
tested one, so a compromised release cannot use the write token before a person reviews it. Residual: the
migration results the write job publishes come from the job that ran the release's code; tree equality guards what
is pushed, not that text (the tool keeps it inert: mentions and markers defanged, fences closed). The read-only job
uses no cache, so the release's code cannot plant one that `main`'s CI restores. A dry run with failed checks fails
in the read-only job, since it has no write job. The tool owns only a
marked block of a proposal's body, so notes added by hand survive the daily run, and it lists files a person changed
on the sync branch instead of calling the merge untouched.
Consequences: with the default token most syncs need one local command, because GitHub refuses that token's pushes
of workflow-file changes (an optional `FORK_SYNC_TOKEN` removes the step; it is a secret of the `fork-sync`
environment limited to `main`, because a repository secret would reach the release's own workflows on the pushed
sync branch); upstream workflow files run in the fork once merged, so the report lists them for review; while "Allow GitHub Actions to create
and approve pull requests" is off, a clean sync needs one click to open its pull request; a pull request opened by
the default token starts no CI, so the tool dispatches `ci.yml` (`actions: write`) and links the run; the closed
proposals' branches stay until Matheus deletes them.

## D-015 F-005: a series is a chain of schedules; one occurrence lives in the ledger; deletion is recoverable (2026-11-26, #7)

Upstream edits a recurring schedule in place, so a new salary or a new price rewrites every month it ever
projected, and its delete is permanent. The fork keeps upstream's rows and adds three columns (migration `f003`)
and one use of the F-004 ledger:

- **Change from a date on** ends the current schedule the day before (`end_date`) and starts a successor that
  points back (`predecessor_id`). History keeps the old values because it still belongs to the old row; every
  report, projection and generation already reads an ended schedule correctly. Without a date the whole series is
  corrected in place (upstream's update), for a mistake. Rows the schedule already wrote are sorted the same way
  by every action: posted and dated today or earlier never change; pending or later rows follow the change (new
  values, or removed when the dates move and the row is still to come); a row edited on its own keeps its values.
  The preview lists each group before anything is written. An occurrence belongs to the part its nominal date
  falls in, whatever its row's date. The successor starts on the first occurrence from the date under its rule
  (day 5 changed to 20 from 1 January starts on 20 January); the weekend rule alone moves no nominal date, so
  skips stay. A schedule turning into a transfer or back cannot carry its rows, so its scheduled rows are removed
  (listed first); a pair with one posted leg is history. When rows to come are removed, the pointer goes back to
  their first occurrence (never before a posted one), so it is due again rather than lost.
- **One occurrence** is a ledger row: `skipped` (never written, out of every projection) or `overridden` (written
  now, ahead of time, with its own amount or date). Generation already refuses any date with a ledger row, so a
  skip or an edit is never written again by the hourly job or a second worker; projections leave out the nominal
  date through the one helper every view shares (`_materialized_recurring_occurrences`), for every ledger state
  (a row linked ahead sits on another date). Skipping or editing at the pointer moves the pointer past it, so
  bank matching (which reads `next_occurrence`) expects the next one. Undoing a skip behind the pointer brings
  the pointer back only when every occurrence between is in the ledger: one that upstream's bank or import
  match passed gets the ledger row of the transaction it matched; one with no transaction at all refuses.
- **Overdue occurrences** (Q12) are the dates between the pointer and today with no ledger row and no row: a list
  of their own with Record, Skip and Link; Upcoming starts tomorrow. Since D-034 (Q52) every projection counts
  them from tomorrow until one of those actions takes them out.
- **Delete** sets `deleted_at` and `is_active = false` on every part of the series, remembering
  `active_before_delete`: every upstream reader already ignores inactive schedules, so nothing generates, projects
  or matches it, and its rows stay. Restore puts each part back as it was and records occurrences that fell while
  it was deleted as skipped (nothing is backfilled). Delete permanently is only offered on a deleted series and
  is upstream's delete (rows stay, unlinked). Upstream's `DELETE` route and the MCP
  `propose_cancel_recurring_transaction` delete mode keep their meaning for API and assistant clients. An edit
  of a deleted schedule is refused (it would generate while hidden); Restore brings it back, marking the missed
  occurrences of each part that was active as skipped.

The ledger is now part of backups (it holds the user's skips and edits, not only bookkeeping), and a restore
inserts a series' parts predecessor first, as PostgreSQL checks `predecessor_id` row by row.

## D-016 F-003: the spending estimate is a chosen method on top of the schedules; upstream's mean stays the default (2026-11-29, #9)

Upstream has two estimates of unscheduled spending: the Cash Flow's `baseline=true` (a mean per day of all income
and spending over up to 12 months, replacing the recurring rules) and the predictive burn (debits of the last 90
days / 90, on top of the schedules). One exceptional expense moves both for months. The fork adds, per workspace
(migration `f004`, three tables: settings, category exclusions, transaction marks):

- **Methods** in the pure `app/fork/discretionary_estimate.py`: mean, median and trimmed mean (20% each way) of
  monthly totals of the last N complete months (1 to 24, 6 by default), a fixed monthly amount, or the remaining
  budgets only. `securo` (no settings row) runs upstream's code unchanged, so every response stays upstream's.
- **Layer rule.** With a chosen method "Include estimate" no longer replaces the rules: scheduled rows count as
  without it, budgets when in the view, and the estimate is added as spending only (no estimated income). So it
  can be combined with "Include budgets". A history line is counted at most once, in the first of: a schedule
  carries it (a row of an active rule or of an earlier part of a continuing series (F-005 `predecessor_id`), a
  parcel of an installment series with parcels to come), the user marked it,
  its category is excluded, its category is budgeted while budgets are in the view. A payment typed by hand
  that matches an active outgoing rule (upstream's predictive test `_is_manual_bill_payment`: same merchant name,
  amount within its margin) is the rule's bill, so it counts as scheduled in both engines. A deleted rule replaced
  by a new one is caught only by that test; anything else is the user's to mark.
- **What the projection already holds covers the estimate.** Spending of the counted kind that the Cash Flow
  shows on its own future date (pending rows, rows dated after today, accrual card purchases billed later) comes
  off the estimate of the month it falls in, as spending so far does for the current month. Without this a
  pending grocery purchase counted twice: as itself and as estimate.
- **Exclusions never write to a transaction or category.** A mark is a row in `forecast_transaction_exclusions`
  (unique per transaction, deleted with it); category exclusions likewise. Both also apply to `securo`, which then
  averages without them; no report of the past reads them.
- **Refunds** net per category and month, floored at zero; uncategorized credits never net, and a reimbursement
  booked in another category does not net (the user marks the purchase instead) (Q21). The current month adds the
  monthly amount minus what was already spent and what is already projected, from tomorrow, never below zero
  (Q22). Amounts spread evenly per day, as F-002.
- **Account filter.** The history methods read only the filtered accounts. A fixed amount has no per-account
  share, so under a filter it is explained ("placement": "apart") and not subtracted from the chart.
- **Screens.** A settings button beside "Include estimate" on the Cash Flow opens "Estimate settings" with the
  resulting monthly figure; no Workspace settings section (Q23). "Leave out of forecasts" sits under "Exclude from
  reports" in the transaction dialog, saved when the dialog's save is sent (after the installment scope
  question), and Estimate settings lists the period's ten largest expenses with tick boxes (Q24). The settings
  preview counts every unsaved change, marks and categories included.
- **Explanation.** Responses carry `discretionary_estimate` only when F-003 changed the number (D-009 pattern;
  with `securo`, only while a mark or an excluded category falls in the period it reads);
  `GET /api/forecast/discretionary-estimate` and MCP `get_discretionary_estimate` explain and preview.

The dashboard's "typical spending" band (a median of daily changes) is a different figure and stays upstream's.
`/api/forecast` stays closed to access tokens, as upstream's forecast route is; MCP is the external path.

## D-017 F-007: installments stay upstream's rows; the fork keeps a series true to them (2026-11-29, #10)

The investigation (#10, findings comment) found upstream's installment series covers most of a purchase's life:
one row per parcel, scoped edits and deletes, projections that count parcels as ordinary rows. The fork adds no
model and no migration, only three corrections Matheus agreed (Q25 to Q28):

- **Count and total follow the rows after a delete** (`app/fork/installment_lifecycle.py`, called from
  `delete_transaction` and `bulk_delete_transactions`, including a parcel removed as the other leg of a transfer):
  the highest parcel number left and the sum of the parcels left. The highest number, not the number of rows, so
  parcels are never renumbered and a middle parcel deleted alone leaves the count as it was; the sum of the rows, as
  upstream already does after an amount edit. Only series Securo created and that held no synchronized parcel before
  the delete: a bank reports its own count and total, and its duplicate check matches synchronized parcels on the
  count, so changing it could duplicate a parcel at the next sync. The figures are written in a transaction of their
  own after the delete is committed, with the parcels locked in parcel order: written inside the delete, two deletes
  in one series deadlocked (each held its own row and updated the other's) and the losing request had already
  removed its attachment files. If the recompute itself is refused, the delete stands and the next delete or amount
  edit in that series fixes the figures.
- **"This and future" leaves a later posted parcel's amount** (with its currency and FX, which give the amount its
  meaning, and its split across categories, whose parts are amounts); the other scoped fields still apply. A
  synchronized posted parcel is not skipped: upstream refuses any edit that would change its amount, and that
  refusal stays. "All installments" keeps reaching every parcel.
- **The delete scope prompt on the account page and the dashboard**, with upstream's own dialog wording.

Everything else is documented in `docs/fork/guides/installments.md` (Q27) or split into issues #26 (series view and
MCP), #27 (pay off the rest) and #28 (recognize imported series, preview first) (Q28).

## D-018 Sync to v0.23.0: both sides' intent kept; upstream's accrual chart kept (2026-11-29, #25)

Upstream `v0.23.0` conflicted with seven fork hooks, all in money logic or its tests. Rule applied: neither side is
preferred; each hand resolution keeps what upstream fixed and what the fork intends, and a conflict of intent goes
to Matheus with both sides and an example. The resolutions and their reasons are in `UPSTREAM.md`, record
"v0.22.0 to v0.23.0".

One conflict of intent: upstream #1930 makes the dashboard chart (Balance Evolution) a reporting-date view in
credit-card accrual mode, where F-006 (D-012) kept every balance view but the Cash Flow report on the row's own date.
Decision (Matheus, Q31, 2026-11-29): keep upstream's (option A). In
accrual the chart joins the Cash Flow as a bill-date view, and F-006's scheduled moves follow it so a schedule's card
purchase lands on its bill's due date like the rows. Cash mode, the default, is unchanged. Option B, a hook that keeps
the chart on cash dates, would undo an upstream fix and grow the patch; it stays one revert plus that hook away.

Redundant since this sync: F-004's transfer amount check, now refused first by upstream's schema (retired). A
consequence for later syncs: the fork's copies of upstream code (F-005's successor validation repeats
`create_recurring_transaction`'s checks, its recorded row repeats `generate_pending`'s, F-003's history repeats the
estimate's read) must be compared with upstream's at every sync; this one lacked the workspace-category rule (#1890),
the viewer's currency (#1849) and the amount bound (#1873), added here.

## D-019 One exchange-rate rule in every projection; saved conversions never rewritten (2026-11-29, #20)

Context: each view converted foreign money at its own date. Future rows and recurring rules used the conversion
saved when they were created, the chart and calendar converted past days at today's rate, the card a past month at
that month's rate, the calendar showed a transfer schedule's saved conversion on both legs. With USD moving from
5.00 to 6.00 the card, Cash Flow and calendar disagreed by up to 20 on a 10 USD rule and row.

Decision (Matheus, Q1 and Q2, 2026-11-29, both recommended):

- A posted row keeps the conversion saved with it; one saved without a conversion reads at its own date's rate.
- A balance on a day before today is converted at that day's stored rate.
- Today's balance and everything after today (pending and future-dated rows, overdue pending rows, recurring
  occurrences, each leg of a transfer, claims) are converted at today's rate, from the item's own amount; a
  transfer between accounts in different currencies moves the total by the difference of its two amounts.
- No switch: this is a consistency fix like F-006 (D-012). A workspace without a foreign currency is unchanged.
- On screen, only when a foreign currency is in view: a line under the Cash Flow chart and the calendar and in the
  net worth tooltip naming today's rate, and an "Exchange-rate change" row in the Cash Flow tooltip (English and
  pt-BR).
- Kept as upstream: budget limits convert at the month's rate; the account page's income and expenses at today's.
  Decided without objection: the predictive forecast counts a cross-currency transfer between two available
  accounts by its difference; a row saved ahead keeps its saved conversion once its date arrives (nothing
  changes a record automatically); the assistant's `list_accounts` fills `balance_primary`.

Consequence: past days are rebuilt per currency through each view's own balance helpers (`fx_projection_hooks`),
so a later upstream change to a view's dates is followed automatically; `test_fx_past_days.py` forces the
rebuild on every F-006 component and fails if a view's own dates drift from it. With no rate for today a pending
or future row keeps its saved conversion instead of 1:1 (a recurring occurrence reads as upstream). A row in
another currency than its account's moves the balance by its account amount in every view. A row saved without a conversion reads at its own date's rate in the
balances, calendar and Cash Flow; the monthly totals (card income and expenses, spending, budget actuals, trend,
income and expenses report) still read it unconverted, as upstream (follow-up). The rule and its known limits are
in `PROJECTIONS.md`.

## D-020 MCP deletion: upstream's delete services, a preview that names side effects, pending parcels only (2026-11-29, #33)

An assistant connected through MCP could record refunds but not cancel the rest of an installment purchase: no
tool deleted a transaction. Two proposals now do, through the services the screen uses, so no deletion rule exists
only for MCP:

- `propose_delete_transaction` is the screen's single delete (`delete_transaction`, scope "this"). The screen deletes
  without a warning; the preview lists the rows that go (a transfer's other leg too), the count and total the
  purchase will store (D-017), and what else follows: an invoice it pays reopens, a bank row may come back on the
  next sync, a recurring occurrence reads as removed, group balances change. Refusals stay the service's (a
  mortgage principal row) and the write gate is every proposal's (an external caller with a write role).
- `propose_cancel_installments` is the screen's "Delete selected" (`bulk_delete_transactions`) over the parcels
  still to come of one series made in Securo: pending, dated after today and not marked paid; from one parcel on,
  or the ones named. Securo creates every parcel after the first as pending and nothing posts it when its date
  passes, so a pending parcel dated today or earlier may already be on a bill: it is kept and the preview says why.
  No posted parcel, no "all" scope (the screen's "This and future" keeping paid parcels is #44). It refuses a
  parcel whose delete reaches beyond its row (a transfer leg, an invoice payment, a mortgage breakdown, a recurring
  match, a bank row): that one goes through the single delete, whose preview names the side effect.
- The apply picks the parcels again with the series locked in parcel order (as F-007's recompute locks them) and
  reads them fresh; the response describes that pick, so a parcel posted meanwhile is kept and not reported as
  cancelled. Confirming with the preview's `transaction_ids` turns such a change into a refusal. Before calling
  upstream's service the session's identity map is emptied: the session does not expire objects on commit, so
  the service's locked read would otherwise get the preview's copy (a transfer linked meanwhile would lose only one
  leg). A transfer whose other leg is in another workspace is refused: upstream finds the leg by pair id alone.
  PostgreSQL tests hold these races.
- Over REST the same code answers `GET /api/transactions/{id}/delete-impact` (the preview of upstream's delete) and
  `POST /api/transactions/{id}/cancel-installments` (with `preview`), so the cancellation's rules are not MCP's
  alone; plain `bulk-delete` stays upstream's "Delete selected".
- A repeated refund (a retried call) is the risk of recording refunds through MCP. `propose_create_transaction`'s
  preview lists a row already recorded with the same account, type, amount, currency, date and description
  (`already_recorded`) and rows of the same account, type and amount within three days (`similar_recorded`); its
  apply refuses the exact repeat unless `allow_duplicate=true` (Matheus, 2026-11-29). Check then insert: two
  applies at the same moment are not serialized. The screen still lets people type identical rows.
- #53 (Matheus, 2026-11-29, Q36): Securo's own chat card for a new transaction shows the same two lists and creates
  through `POST /api/transactions/create-checked`, a fork route that runs the same check and answers 409
  (`already_recorded`, the rows found) unless `allow_duplicate=true`, then calls upstream's own create handler. The
  card opts in; `POST /api/transactions`, which the screens use, is unchanged. The card shows the row found and its
  button becomes "Add anyway", also when the repeat is found only at Apply (Matheus, 2026-11-29, mock-up a). "Add
  anyway" sends the ids of the rows it showed (`acknowledged`), not `allow_duplicate`, so a second click on the same
  card (remounted after the stream, another browser, a retry) is refused again for the copy it made.
- #44 (Matheus, 2026-11-29, Q30 and Q34): the screen's "This and future" and "All installments" follow the same rule
  through upstream's `delete_transaction` (`installment_lifecycle.why_kept`, read under upstream's row lock): only
  parcels still to come go, the parcel clicked included; posted, paid and due ones stay, and a range with none is
  refused. "This one" is unchanged. `GET /api/transactions/{id}/delete-scope` previews it. Rows that arrive from a
  bank or a file are marked paid on arrival (upstream #15), so a scope keeps them too. The screen asks again only
  when a parcel of the range stays (Matheus, 2026-11-29: "Second dialog", mock-up a), on the Transactions page,
  the account page and the dashboard.
- In Securo's own chat the two tools render a card like F-005's, marked "Deletes": the rows that go, for a
  cancellation the parcels that stay and why, the purchase's count and total after, and Apply, which calls the
  previewed route only (the cancellation with the parcels it listed). Matheus's choice, 2026-11-29.
- No refund action and no new model: a credit in the purchase's category plus the cancellation nets the purchase
  to 0.00 in every view. A refund-to-purchase link would need a table of its own (findings on #33).

## D-021 Recovery starts from the database revision; production's starting point is read (2026-11-29, #40)

Context: `DEPLOY.md` said a failed `migrate` changed nothing and assumed production ran stock `v0.22.0` (D-001).
Tested on throwaway PostgreSQL with synthetic data and the released images (#40): `backend/alembic/env.py` runs
`alembic upgrade heads` as one transaction, both lines together, so a failure anywhere leaves the starting
revision; only a migration that commits on its own (none up to v0.23.0 and `f004`) can leave a revision in
between, with objects of the failed step unrecorded. A killed run is rolled back but can hold its locks until its
statement ends. An image older than the database refuses it.

Decision:

- Every recovery reads `alembic_version` first and takes the row of "Recovery by database state"; reverting the
  image tag is never a step on its own.
- Production's images (by image id), upstream version and revision are read with read-only commands before the
  first change and every deploy; the stock rollback compose is pinned to the version that check prints. No
  `alembic` command counts as read-only: loading the migrations can create the instance secret.
- Return to stock stays Rollback A as released (coordinator's decision, 2026-11-29, option A): the fork
  migrations are not edited. Stock misreads active recurring transfers (one-sided debits), handled dates after the
  next due date (written again) and trashed schedules (Inactive); a read-only pre-check lists them, transfers are
  switched off before the downgrade, the rest is handled after.
- Rollback B runs in two guarded parts: nothing live changes until a side copy restored completely, and the
  database swap is one transaction.

Consequence: a release whose migrations commit on their own must say so in its record, and its rollback is
Rollback B. The custom path on v0.23.0 was tested with #25's migration files before that sync was merged.

## D-024 One installment purchase is listed and written as a series, on screen and over MCP (2026-11-30, #26)

A parcel showed only its `n/N` badge: the other parcels of its purchase could be found only by searching and widening
the dates, and an assistant saw each parcel as a plain transaction. Nothing new is stored; the series is the one
upstream already finds:

- `installments_of=<any parcel id>` on `GET /api/transactions` and MCP `list_transactions` lists every parcel of
  that purchase, posted and pending, whatever the date range, through upstream's `_get_series_transactions` (the
  series id, or the bank's fingerprint for synchronized parcels that have none). A row that is not a parcel lists
  itself; an id from another workspace lists nothing. Upstream's fingerprint matches account, purchase date and
  count only; the list also matches the total and the type, as the sync does, so two bank purchases on one card the
  same day stay apart.
- On screen (Q42) the `n/N` badge and a "See all N installments" link under the edit dialog's title open one dialog
  with every parcel, its date, status and amount, and the posted and pending totals; a row opens that parcel's edit
  dialog where the page can open one (not for a viewer on Transactions, nor a row shared from another workspace).
  The header gives the purchase's stored total and, when Securo holds fewer rows than its count (a bank purchase,
  or parcels deleted), how many are recorded. Events from the dialog stop at the badge, so the row under it neither
  opens nor shows its menu.
- MCP writes go through the screen's services with the usual preview then apply: `propose_create_installments`
  (upstream's "Repeat as installments", with #33's repeat guard on the first parcel), `propose_update_installments`
  (the screen's This / This and future / All scopes and F-007's rule that a posted later parcel keeps its amount,
  Q25; a parcel from a bank only with "this", as on screen, since upstream's scope would reach a purchase made the
  same day; a split later parcel is refused in the preview, as the apply would), `propose_post_installment` (upstream's "post today"; refused for a posted or bank-synchronized parcel).

Consequence: the list and the tools read the series exactly as the edit and delete scopes find it, so what the
dialog shows is what a scoped edit or delete reaches.

## D-025 Paying off an installment purchase: one parcel carries the payment, the parcels still to come go (2026-11-30, #27)

Paying off early took two steps by hand (delete the later parcels, then edit the one that carries the payment). One
action now does both in one database transaction, with a preview first:

- From a pending parcel's edit dialog, "Pay off remaining" (Q43, Q44; MCP `propose_pay_off_installments`, REST
  `POST /api/transactions/{id}/pay-off`). The parcel becomes posted on the payment date (today by default, never
  after today or before the purchase) with the amount paid (by default itself plus the parcels removed; less for a
  discount, more for fees). The parcels after it that are still to come (pending, dated after today, not marked
  paid, as in D-020 and #44) are deleted through upstream's bulk delete; the others are listed under "Stays" with
  the reason. The purchase then reads true (Q26).
- Only from a parcel still to come (Q46): one dated today or earlier may already be on a bill, so the refusal names
  the next parcel to pay off from. Only a purchase made in Securo: a bank reports its own payoff.
- The apply re-picks the parcels with the series locked and must match the preview's `transaction_ids`; any change
  meanwhile refuses with nothing written. A group split or a split across categories on the paying parcel is
  rescaled to the amount paid, the cents left over on the largest part.
- Q45, upstream's scoped edit: an amount sent back unchanged (the form's echo) is no longer copied to the other
  parcels with "All installments"; a typed new amount still is. Upstream's own test now expects that.

- Upstream's bulk delete removes the attachment files before the rows. Inside a payoff that delete only collects the
  files (`app/fork/deferred_files.py`, one hook in `bulk_delete_transactions`), and the payoff deletes them after its
  commit: an aborted payoff keeps the removed parcels and their files. Every other delete cleans files as before.

Consequence: no posted parcel and no parcel on a bill already is removed by a payoff, and history is never
rewritten.

## D-026 Imported installments: recognized from their markers, preview first, applied one purchase at a time (2026-12-02, #28)

Rows from a file import or the migration keep their parcel only in the text ("PARC 03/10", a note
`Parcela (...): 3/10`). Matheus's rules (phase 4): preview first, never duplicate, never rewrite history, an explicit
confirmation per series; the screen tells apart the original count, the parcels still to come and the obligation.

- **Markers**: a keyword ("PARC 03/10", "PARC03/10", "Parcela 2 de 6", "Parcela 2/6") or the migration's note line.
  A bare "3/10" is not read: reference months ("Condo Fee 01/26") look the same. Count from 2 to 72, number from 1
  to the count.
- **One purchase**: same account, description without the marker (case ignored), count, type and currency; each
  parcel 20 to 40 days per number after the previous one, amount within 5% (at least 1.00). Two purchases of the
  same store and count at other amounts stay apart.
- **Never proposed**: rows with a series id or a parcel number, `source = sync`, transfers, rows without a marker.
- **Never duplicate**: no row is ever created. A run that repeats a parcel Securo already holds (same account, count
  and number, amount within 0.01, date within 20 days) is shown with it and refused. A run that continues a series
  recognized before (same purchase key, close amount, numbers it does not hold) joins that series instead of
  starting a second one; one that repeats a number it holds is refused. Runs with the same parcels at the same
  amounts are flagged as one file imported twice.
- **Apply** (REST `POST /api/installments/recognition/apply`, MCP `propose_recognize_installments`): the account and
  then the rows asked for are locked, the candidates are found again, and exactly that set must still be one
  candidate with the total the user saw; any change refuses (409, code `changed` or `duplicate`) with nothing
  written. It sets `installment_number`, `total_installments`, `installment_total_amount` (recorded parcels plus the
  missing ones at the last parcel's amount, on every row of the series) and `installment_series_id`. No other field
  changes. `installment_purchase_date` stays empty: the export does not give it.
- **A recognized series behaves as a series**: upstream's backend scopes ("This and future", "All installments")
  required a purchase date; one hook in `_is_installment` also accepts a series id (upstream's own series always
  carry both), so the scope the screen already offers is applied, with #44's rules on delete.
- **A recognized series keeps its figures**: a fork table (`recognized_installment_series`, migration `f005`, unique
  per workspace and series id, so a backup restored as a new workspace keeps its records) lists the series applied
  here. Upstream's amount resync and F-007's resync after a delete leave them alone, as they do a bank's: the
  export's count includes parcels never imported. Undo clears the four fields and the record.
- **Paying off a recognized series** (#27, D-025): the count ends at the last parcel left, as for any series, and the
  total is those parcels: the ones before the paid one, recorded at their amount or never imported at the amount
  recognition used for them, plus the amount paid. Never the rows alone (that drops the parcels never imported) and
  never the stored total less what was removed (that keeps the parcels the payoff settles). 3 to 6 of 10 at 45.00,
  paid off at 5/10 for 80.00: 5/5, 90.00 + 90.00 + 80.00 = 260.00.

Consequence: recognition writes only the installment fields of rows the user picked, and Undo returns them to what
they were. Not done: an import-time column mapping for installment fields (the issue's optional idea); the badge's
tooltip shows the stored total without saying it is estimated (an upstream component).

## D-029 Predictive forecast: an installment purchase projects only the parcels it has left; detected patterns optional, each event labelled (2026-12-02, #84)

The 2026-12-02 functional review found the predictive forecast (`GET /api/forecast/cashflow`, MCP
`get_cashflow_forecast`) projecting finished installment purchases as monthly bills, and no way to tell an explicit
commitment from an inference. Example (synthetic): checking 1,000, 4 x 100 paid 15 Aug to 15 Nov, today 20 Nov,
90 days: -100 on 15 Dec, 15 Jan and 15 Feb (700 instead of 1,000).

- **A detected installment purchase projects only the parcels it has left.** When every sampled row of a detected
  pattern (the detector keeps the latest five) is a parcel of one purchase, in sequence (one count, one series id,
  numbers rising by one; from the parcel fields, or from the marker when #28 has not recognized it: D-026's
  markers), the pattern projects count minus number occurrences and stops. The number is the purchase's latest
  parcel dated today or earlier, a pending one included (the detector reads posted rows only; the forecast counts
  that row tomorrow). A name shared by two purchases, or by a purchase and a bill, keeps upstream's pattern. Every occurrence the walk
  reaches uses one, also one a pending or future-dated parcel row stands for (that row is the parcel and counts
  once, as itself). Paid 4 of 4: nothing. 3 of 10 synced and 7 not reported by the bank yet: one a month, seven
  times. A 1/1 count is a one-off charge (some connectors tag every card charge so), not a parcel.
- **Upstream's detector and burn are unchanged.** The first build dropped parcels from detection; the deep review
  showed that put a running bank purchase's history into the burn beside its pending rows (counted twice: a bank
  parcel has no series id) and lost the parcels a bank had not reported yet. Capping keeps the subscriptions list
  (`GET /api/forecast/recurring`, `get_recurring_subscriptions`), the burn and the F-003 predictive estimate as
  they were.
- **Detected patterns stay in by default** (upstream; coordinator decision B2). `include_detected=false` leaves them
  out and nothing else changes.
- **`explain=true`** adds a source to each event (`event_sources` beside `events`; `detected_installment` for a
  parcel inferred from history) and totals per source (the burn as `estimate`). Without either parameter the body is upstream's. With it, `commitments.overdue` reports the
  overdue unrecorded occurrences (count, outflow, inflow, transfer, oldest date; None when there are none) on the
  accounts the forecast follows, through #85's `overdue_occurrences.summarize`, so the Cash Flow and the forecast
  report them with one helper. Reported only under Q12; since D-034 the forecast counts them tomorrow (source `overdue_schedule`) and the
  field describes them. Difference kept: the helper applies the shared gate (`overdue_counts`) but not the
  forecast's own rule filters (a card, a card credit), so such an occurrence is reported although the forecast
  leaves it out; the field is informational.
- **Horizon up to 730 days** (24 months) in REST and MCP, and in the predictive explanation of the estimate.
- **A standalone transfer between two included accounts** whose legs cancel on the same day adds nothing to gross
  inflow and outflow, as a recurring transfer between them already did. Its legs still stand for a detected
  occurrence of the same name, so the balance never moves.

Consequence: a 4 x 100 purchase fully paid projects nothing; with its last parcel pending on 15 Dec, exactly that
-100; 3 of 10 synced, 7 more 50s. Known limit, as upstream's `covers()`: a row of the same name within half a
period (a one-off at the same store) stands for an occurrence, so it also uses up a parcel. Not done: a workspace default for `include_detected` (would need a migration);
MCP does not enforce the horizon bounds it advertises (upstream's registry passes arguments unchecked; REST does).

## D-030 Cash Flow summary: overdue pending rows get their own figures (2026-12-02, #85)

Context: upstream seeds the Cash Flow's forward walk with pending rows dated today or earlier but shows them in no
summary figure, so Starting + Income - Expenses missed the Ending Balance by their amount (review finding C).

Decision (coordinator, wave 4, C1): two figures, Overdue Pending Income and Overdue Pending Expenses, shown only
when not zero, inserted before Ending Balance. Projected Income and Expenses stay future-dated; Starting Balance
stays the current balance. Rejected: folding the amount into Projected Expenses ("projected" would include a past
row and disagree with the bars) or into Starting Balance (it stops being "Saldo Atual"). The figures are whole
rows as the walk counts them, less the share a bar after today already shows, so the identity holds to the cent
except in the cases `docs/fork/PROJECTIONS.md` lists (future transfers, split rows' other shares, reporting dates
across today, saved conversions of foreign rows). The response also gets ISO `start_date`, `forecast_start` and `end_date`,
and the overdue schedule occurrences as a count and amount only (finding F, Q12 stands: numbers unchanged; since
D-034 they are counted and get Overdue Scheduled figures of their own).

Consequence: with no overdue pending row the summary is upstream's four figures; `meta` always has the new keys.

## D-031 Recognized installments before their first release: dates tell purchases apart, Combine, undo trace, a clearing rollback (2026-12-02, #86)

A synthetic review of #28 (D-026) before release v0.23.0-custom.3 found a repeated purchase stranded, credits proposed
as purchases, no way to join a purchase split by one irregular amount, no trace of an undo and a rollback that left
recognized rows behind. Matheus's #28 rules stand (preview first, never duplicate, never rewrite history, one
confirmation per series); the coordinator decided to build Combine (wave 4).

- **Same number, other dates, other purchase**: a parcel number a recognized series already holds counts as a repeat
  only when the two rows are within 20 days (the duplicate rule's window); more than 20 days apart it is another
  purchase of the same store, listed and applied on its own (a re-export shifted by 21 days or more is therefore not
  caught: the cadence rule needs about a month per number, and the window had to fit inside it). A run joins a recognized series only when it holds none
  of its numbers and every parcel, in number order, stays 20 to 40 days per number after the one before. The twin
  flag (one file imported twice) needs the same number, amount and a date within 20 days. A = 1 to 4 of 6 at 45.00
  from March, B = 1 to 2 of 6 at 45.00 from May: two series of 6, 270.00 each, in either order; a true twin is still
  refused once its pair is applied.
- **Debits only**: a credit that names a parcel is a refund, not a purchase, and is never proposed, and a credit that
  carries parcel fields (a bank's refund) never refuses a debit parcel as its duplicate. A refund is a plain credit
  (D-020).
- **Combine**: two or more candidates of one purchase key (account, text, count, type, currency) with different
  parcel numbers, in cadence, none refused and none joining a recognized series, become one new series; the total is
  measured from all their rows, and the parcels not recorded are estimated at the regular amount (the last amount of
  the part with the most parcels), never at a fee or a payoff lump: 1 to 3 at 100.00 with 4/10 at 700.00 combine to
  1,000.00 recorded plus 6 x 100.00 = 1,600.00 (at the lump it would be 5,200.00). Whether a lump settled the rest
  is not in the export; the confirmation shows the total and the guide says to check it. Overlapping numbers, another
  key, a part out of cadence or a part of a candidate refuse with nothing written (409 `not_combinable`, or `changed`
  for a partial set). The preview lists each candidate's `combine_with` (the other part and the purchase as one
  series); the card offers "Combine" with a second confirmation; REST `combine: true` on apply; MCP
  `propose_recognize_installments` with `combine`; a combination is applied only with the total the user saw
  (`estimated_total` required). When every candidate that pairs with one also fits together, the card offers them all
  in one Combine, so no part is left to apply alone as a second purchase. Combine joins candidates only, never a
  series already recognized: a purchase recognized one statement at a time whose next part differs in amount is
  undone first, then combined (the guide says so). Rejected:
  widening the amount tolerance for a first or last parcel (a payoff lump still splits) and documenting overlapping
  totals (two series claiming one count).
- **Undo keeps its trace**: Undo clears the four fields as before and sets `undone_at` on the record instead of
  deleting it; only records without `undone_at` count as recognized. Re-applying makes a new record. Undo takes the
  account lock as apply does, so it and a join of the next statement take turns. Undo is refused (409
  `not_undoable`, no Undo on the screen) once a payoff ended the purchase early (a row's count no longer the
  export's): the rows would come back without what the payoff settled, and the payoff could not be repeated.
- **Rollback**: `f005`'s downgrade first clears the four fields on the rows of every series still recognized, then
  drops the table. Without it those rows would read as ordinary series after `alembic downgrade fork@f004` (upstream's
  resync would shrink their count and total) and after a later upgrade they could neither be undone nor proposed.
  Cleared, they are candidates again; re-applying is one confirmation per purchase. A purchase paid off after
  recognition comes back with the export's figures, not the payoff's: rollback is the emergency path, and the release
  record says so.

`f005` was never released, so it was edited in place (the `undone_at` column and the clearing downgrade); a database
that ran the #28 version of f005 (a local or test stack only) needs `downgrade fork@f004` and `upgrade heads` once.

## D-032 MCP covers the everyday writes REST has: pending create, one-off transfer, `auto_generate` (2026-12-02, #87)

Context: the owner runs his finances through an assistant over external MCP. The 2026-12-02 review (findings H, I)
found that MCP posted a row dated in 30 days (it counted in balances until a second call made it pending), could
make a transfer only from two creates and a link (three applies, not atomic), and could not set `auto_generate`.
REST `POST /api/recurring-transactions` stored any frequency (`biennial`) and then ran it monthly.

Decision:
- **Pending create**: `propose_create_transaction` takes `status` (posted, pending) and `is_paid`, shows both in the
  preview and passes them to upstream's `TransactionCreate`. Left out: posted and unpaid, upstream's contract.
- **One-off transfer**: fork tool `propose_create_transfer` calls the service REST `POST /api/transactions/transfer`
  calls, so both legs are written in one commit. Posted only, as REST (no pending transfers: new semantics REST does
  not have). The preview shows both legs and the available balance before and after, summed as
  `get_available_balance` sums it; a transfer dated after today changes nothing today, since the current balance
  leaves future rows out, and a bank-connected account shows the bank's balance, so its leg is listed as moving when
  the bank reports it. The preview converts with stored rates only, so it fetches and writes nothing. Between
  currencies without `destination_amount` the apply converts at the market rate of the date, and refuses (pass
  `destination_amount`) when no rate is known, where upstream's service would write the credit at 1:1.
- **Repeat guard on the transfer**: D-020's rule on the outgoing leg (same account, type, amount, currency, date and
  description). The way through is `acknowledged`, the ids the preview listed (#53), not `allow_duplicate`: a retried
  apply meets the copy it made and is refused again.
- **`auto_generate`** on the plain and transfer recurring create and update tools, shown in the preview; left out:
  true on create, unchanged on update. Switching it on shows what the hourly run then writes at once: the occurrences
  dated today or earlier that are not rows yet (the overdue list, Q12), with their count and total.
- **Frequency**: `RecurringTransactionCreate.frequency` is `RecurringFrequency`, as Update already is: an unknown
  value gets 422 (MCP: an error) instead of a monthly schedule. Rows already stored with an unknown frequency are
  not touched; an edit that builds a new part from one (change from a date) is now refused instead of copying it.

Consequence: an assistant records a bill due later, a transfer and a schedule that waits for the real charge in one
confirmed call each, with the same results as the screen and REST.

## D-033 A series changed from a date pauses, resumes and ends as one (2026-12-02, #70)

F-005 (D-015) splits a series into parts; #58 refuses the activity and end date of an earlier part, so the row
menu's Pause (upstream's `PATCH is_active` on the current part) left the earlier part generating and projecting
while the series read "paused". Coordinator decision for the Personal Workflow Acceptance milestone: build
whole-series pause and resume, and End before the change date.

- **The series runs while any part runs.** Pause of the current part pauses every part, in upstream's update and
  commit (one fork hook after the #58 guard). Resume reactivates each part, the current one included, only while it
  has an occurrence left (`end_date` empty or the pointer at or before it), so a part generation finished, or an End
  cancelled, stays inactive and bank matching never expects it; no state column. Occurrences that fell while paused
  are generated on resume, as upstream's resume of a plain series does. Only a change of the series' activity acts
  (the edit form sends it back with every save). REST, the row menu and MCP behave alike; the MCP update, transfer
  update, cancel and end previews list the parts in `series_parts`. The earlier part on its own stays refused (#58).
  A series never split takes upstream's path unchanged.
- **End** on a date inside an earlier part (refused before as `END_BEFORE_PART`) ends that part on that date (never
  later than it already ended: the date may fall in a gap before a later part's start) and every later part on that
  date; a later part then has an end before its start, so it keeps no occurrence and is inactive. Its scheduled
  rows after the date are offered for deletion like the rest; posted rows stay. Only a date before the first part's
  start is refused. The End dialog accepts dates from the series' first start, still opens on the current part's
  start or today (its default never cancels a change to come), and names the first values a date cancels.
- **The list row** of a split series stays its current part (every action goes there) but reads as the series:
  Active while any part runs, the earliest next occurrence of a running part, and after an End before a change date
  the values of the part that still runs. Edit opens the stored current part with the series' activity (the form
  sends it back on every save). After an End before a change, Edit still opens the current part, whose values no
  longer run (a known limit: the running part's values are corrected before ending).
- **Not done:** an End cannot be undone on a split series (the earlier part's shortened end is refused by #58, as an
  End of a plain series is undone only by editing its end date); "change from a date" recreates the later values.

Options weighed: pausing only the earlier part through a second request from the screen (MCP and REST clients would
still leave it running), a "paused" column per series (a migration for state the parts already hold), deleting the
later parts on End (a deletion of a schedule the user did not ask for). Existing series paused before this keep their
rows as they are: nothing is repaired automatically; such a series now reads Active and Pause stops every part.

## D-033 (#88) A recurring schedule repeats every N periods (2026-12-02, #88)

Context: a licence renewed every two years, a review every three months or a fee every 18 months could only be
kept as a yearly, monthly or quarterly rule that projected and generated occurrences that never come. Upstream has
no interval.

Decision:
- **Column**: `interval` on `recurring_transactions` (fork migration `f006`), whole number from 1 to 24, default 1.
  Rules saved before the migration read 1 and keep their schedule. REST and MCP refuse 0, 25 and an explicit null.
- **Stepping**: the next date repeats upstream's one-period step N times, so month-end clamping (31 to 30 and back)
  and 29 February keep upstream's rules. Generation, the recurring list, the calendar, Upcoming, the dashboard, the
  month summary, matching, F-005 occurrences and both Cash Flow modes step the same way.
- **Predictive forecast**: a span with a detector cadence maps to it (every 2 weeks: biweekly; every 3 months:
  quarterly; every 6 months: semiannual; every 12 months: yearly). A longer span has none, so no detected item is
  taken as that rule's twin.
- **Editing**: the interval is a value of the schedule, like the frequency. A change of interval asks "from when?"
  as any other value change (F-005); the new part starts on the first date of the new spacing counted from the
  part's own start (every 2 years from 2024 changed to every 3 from mid-2024 continues in 2027). "Correct the whole
  series" and a plain edit recompute the next occurrence from the start date.
- **Pointer after a change**: a smaller interval can put a date before the old next occurrence (every 3 years to
  every year). The next occurrence is then searched from the earlier of the old one and tomorrow, never before kept
  history and never inside the period of the old rule's last date before its pointer (that date is covered, even
  when a bank charge matched it early and left no occurrence row), and moves past dates already recorded or
  skipped; past dates the new rule has are not made overdue. The
  same holds for a change of frequency or day from a date or for the whole series (F-005 code), where a date could
  be lost the same way; upstream's plain edit of frequency or day keeps its own rule.
- **Occurrences list**: without a range it reaches at least the next occurrence, so a date two years ahead can be
  skipped or recorded early; a part change line reads "every 2 years".
- **Screen**: "Repeat every [N] years" under the frequency (unit follows the frequency, en and pt-BR); the list and
  the price history read "Every 2 years" when N is more than 1 and upstream's label otherwise.
- **MCP**: `interval` on the create and update tools for plain and transfer schedules and on change from a date,
  shown in the preview; upstream's list already reports it. The in-app card applies the interval it previewed and
  says "Every 2 years".

Consequence: one rule projects and generates exactly the occurrences that happen; nothing stored before changes.

## D-034 Overdue unrecorded occurrences count from tomorrow; one shared projected seed (2026-12-02, #95)

Context: Q12 (2026-11-26) counted a schedule occurrence dated today or earlier nowhere until it was a row, so a
bill with automatic generation off left every projection once its date passed, while an overdue pending row
counted from tomorrow (D-012). Matheus's requirement 6.3 (Q52, 2026-12-02): an unpaid obligation must not vanish
because its date passed; both kinds are treated alike, with their original dates, counted once. The ledger and
dashboard lanes (#97, #98) also need the calendar's balance seed without copying it.

Decision:
- **What is overdue** is F-005's list (`recurring_lifecycle.overdue`): from each schedule's pointer to today, less
  what the ledger (recorded, skipped, edited) or a row linked on that date covers. Record, Skip and Link take an
  occurrence out; a materialized row suppresses it, so it never counts twice with its row.
- **Balances** (dashboard card and chart, calendar, Cash Flow, predictive) move it tomorrow, the first projected
  day, as an overdue pending row; the card carries it into the current and later months as it carries pending rows.
  The predictive forecast leaves out one on a card (card debt already owed, as card rows).
- **Month totals and budgets** count it in its due month, like a pending row dated that day: the fork's Q12 skip in
  `_get_recurring_projections` is removed (back to upstream's line), and the balance callers, which read from
  tomorrow, add the overdue ones through `projection_consistency.overdue_occurrences`.
- **Labels**: the calendar lists it on its due date with `status` "overdue" ("Rent (overdue since 10 Nov, counted
  tomorrow)"); the Cash Flow gets Overdue Scheduled Income and Expenses beside #85's Overdue Pending figures, so
  the summary still adds up and the user sees which action each needs; the predictive event names the due date and
  `explain` gives it the source `overdue_schedule`.
- **One gate**: whether an overdue occurrence counts is `projection_consistency.overdue_counts(rule, account, due,
  today)`, asked by `_get_recurring_projections` (card, chart, Cash Flow, P&L), the calendar, the predictive
  forecast and the overdue figures; per-occurrence rules (provisions, #99) go there. As an overdue pending row, it
  does not count on a bank-connected account (#39: the provider's balance may hold the charge; bank sync links a
  matching row anyway), nor on a rule with no account or with an account of another workspace. The overdue list
  still shows connected-account occurrences for the user to act on; the figures count all counted ones, past the
  list's 60 per schedule. The Cash Flow counts them in baseline mode too (money owed, not a rule estimate).
- **Projected seed**: `projection_consistency.projected_seed` is the calendar's seed and grid moves; the calendar
  calls it, and new views walk from it instead of rebuilding it.

Rejected: counting it on its own past date (a past day's balance would change with no row behind it); folding it
into the Overdue Pending figures (the user cannot tell a pending row to confirm from an occurrence to record);
suppressing it when a hand-typed row of the same amount exists (a guess; Link is the explicit way).

Consequence: an overdue bill paid by a row the schedule does not know counts twice until it is linked or skipped
(the reason for Q12, now a documented limit in `PROJECTIONS.md` with the overdue list, the calendar label and the
Cash Flow figures to find it). Q12's known limit is gone. No migration.

## D-035 Each view picks its own accounts, kept with the layouts (2026-12-02, #96)

Context: the owner switches accounts on and off in each balance view many times a day (what-if views). Upstream's
only scope is one global Collection that narrows every widget at once; the Transactions page has a URL account
filter. Requirements S1 to S5; Q53 says the selection lives server-side with the widget layout, no migration.

Decision:
- **Storage**: one more surface `account_scopes` in `ui_layouts` (same routes, same per user and workspace row),
  items `{id: <view id>, scope: {mode, account_ids?}}`. Not on the dashboard's own items: saving a selection would
  turn the default arrangement into a custom one, and "Reset layout" would wipe selections. Nothing saved reads
  exactly as upstream (`account_scopes` is left out).
- **Modes**: `all` (the active Collection's accounts, or every account: upstream's behaviour), `available` (F-001's
  accounts, within the active Collection, following the setting live), `custom` (exactly the ticked accounts; the
  global Collection does not narrow it, as the Transactions page's own filter already wins over it). A Collection is a
  preset: its accounts are copied into a custom list, the Collection is never written.
- **None** never reaches the API (the client turns `[]` into all): the hook gives `queryIds` (never empty) and
  `isNone`; a view fetches nothing and says so.
- **Defaults**: the existing Balance flow and Spending by category keep `all`, so a screen nobody touched shows
  upstream's numbers (fork rule 3); the new cash flow and ledger views (#97, #98) default to `available`.
- **Transactions page**: the URL account filter still wins (drill-down links); without it the saved scope applies in
  place of the Collection, in the list view only (the calendar has no selector and keeps upstream's scope, so its
  export does too). Choosing in the selector clears the URL account filter. With no account chosen, Export refuses
  instead of exporting everything.
- **Saving** sends the whole list of views, built when the change is made, and only after the saved list was read;
  choosing a view's own default saves nothing.
- **Rollback**: upstream's `GET /api/ui/layouts` parses every row with `extra="forbid"`, so before running an image
  without this hook run `DELETE FROM ui_layouts WHERE surface = 'account_scopes'`.
- No MCP tool: a view preference, not data an assistant reads; the REST routes are upstream's layout routes.

Consequence: every view's what-if selection survives reloads and devices, and the available-balance setting and
Collections stay as they were.

## D-036 Transactions ledger: the calendar's balances as a list that adds up (2026-12-02, #97)

Context: the Transactions list shows no balance and the calendar shows day totals, not rows in order. The owner
wants a statement: opening balance, each row with the balance after it, totals that add up to the closing balance,
and the everyday actions on each row.

Decision:
- **One calculation**: `GET /api/transactions/ledger` (MCP `get_ledger`, same service) returns the rows, the
  running balances, the confirmed and projected figures and the per-account balances. The screen does no money
  math. The day-end balances are the calendar's (`projection_consistency.projected_seed`, #95), so ledger and
  calendar agree on every day; a residual the rows do not explain (a past day revalued at its own rate) becomes an
  explicit adjustment row instead of a silent jump.
- **Overdue rows and occurrences** (F-006, Q52): they sit on tomorrow, the day they move the balance, and show their
  due date. Options were listing them on the due date with the move on tomorrow (a running balance that does not
  change at the row and jumps at no row) or on tomorrow (chosen: every balance change has its row). When tomorrow is
  outside the range they are listed on their due date, moving nothing in it.
- **Refunds**: income and expenses net per category over the range (Matheus's rule: a refund credited to an expense
  category nets that expense). "Record refund" opens the transaction form prefilled as a credit in the purchase's
  category.
- **Confirm** asks the day it was paid (today unless changed) and shows the expected day; the row's date becomes
  the paid day. No second date is stored and there is no reconciliation state.
- **Filters and pages** keep the balances of the full selection; adjustment rows hide while any filter is active.
- **Order**: date, then posted, pending, projected, then creation time; the cursor is that key, so pages never
  repeat or skip a row.
- **Accounts**: the ledger's own selection (#96, view `ledger`, default "available"), with the selector above the summary showing each account's confirmed balance; the page's explicit account filter (URL) wins, as on the list.
- Viewing writes nothing: no generation, no rate fetch.

Consequence: one number per day across calendar and ledger; a user or an assistant can read a month as a
statement and act on each row from it.

## D-037 Dashboard control center: one projection, read per account and per day (2026-12-02, #98)

Context: the dashboard showed one projected balance for the whole scope, no list of bills to pay or receive with
totals, no daily balance for the month and no month results with transfers in and out. MCP's snapshot took no
account list.

Decision:
- **One source**: balances per account read `get_summary`'s own pieces (posted balance at the cutoff, pending and
  future rows, recurring occurrences with transfer legs, open invoices with no account filter only), so the totals
  equal the card for the same month and scope (tested on every harness component; with no account filter the
  asset values are a figure of their own, as on the card). Groups follow F-001: available,
  reserved (checking, savings or wallet switched off), other (the rest, computed as the remainder so they add up).
- **Bills to pay and receive** list pending and future rows, recurring occurrences, overdue rows and overdue
  occurrences (Q52: an overdue occurrence keeps its due date and counts), open invoices (all accounts only) and
  card bills as information only (their purchases are already items). Totals are over the whole list, not the
  page shown. A transfer between two selected accounts is listed and counted in neither total. Overdue items show
  in the current month, or in a past month's own list.
- **Month flow** reads the calendar on movement dates (a bill or reporting date moves no money): opening, closing,
  daily balance, confirmed and projected income, expenses, transfers in and out, other movements. Transfer
  direction is relative to the selection. The lowest point and first negative day are taken from today on.
  Committed figures only: no estimate or budget.
- **Exchange Rate Adjustment**: a row in another currency than its account is shown at today's rate but moves the
  account by its saved conversion (#20). The difference is its own figure in the bills totals, the month flow and
  the Cash Flow summary (#85 F2), shown only when not zero, so each adds up.
- **Income by category** nets a category's credits against its debits (a refund lowers spending, Q9, Q21).
- **Calendar file untouched**: transfer in and out and the grouping are computed in fork code from the calendar's
  items, since the calendar belongs to the projections lane.

Consequence: REST `/api/dashboard/account-balances`, `/upcoming`, `/month-flow`, `/categories` and MCP
`get_account_balances`, `get_upcoming`, `get_month_flow`, `get_category_breakdown` answer the same figures;
`get_dashboard_snapshot` takes `account_ids`. Viewing writes nothing. No migration.

## D-038 Spending provisions: a recurring rule that counts only what is left of its month (2026-12-02, #99)

Context: the owner keeps monthly allowances ("Leisure 300", household) as recurring expenses so projections count
spending nobody schedules (PRODUCT.md "Existing data"). Each counted its full amount even after part of it was spent
in the category, so the month was counted twice, and the F-003 estimate counted the category again (triage T2 E).
He chose a Provision switch on recurring rules (Q53, "Go, with provisions").

Decision:
- **Field**: `recurring_transactions.is_provision` (boolean, not null, default false, fork migration `f007`). Existing
  rules read false and behave as before; nothing is converted. REST create, update and read; MCP
  `propose_create_recurring_transaction` and `propose_update_recurring_transaction` (`is_provision`, with
  `provision_this_month` in the preview: used, left, label).
- **What an occurrence counts**: `max(amount - used, 0)`, where `used` is the occurrence's calendar month of net
  spending in the rule's category: posted and pending expense rows less refunds (credits) in that category, floored at
  zero (Q9, Q21), on every account of the workspace (so every view, filtered or not, shows the same remaining), at the
  full row amount (the balance views' basis, not a group share), by the row's own date, exact category (not its
  group), P&L rows only (`counts_as_pnl`: no transfers, ignored rows or categories, rows kept out of P&L), split rows
  by their part in the category. A row in another currency converts at its day's stored rate; with none it is left
  out and reported. Labelled "Provision, X used". The month is the occurrence's nominal month, so a weekend
  adjustment (1 May moved to Friday 30 April) only changes the day the money leaves. Two provisions of one category
  share its month's spending once, in date order (outings 300 and cinema 100 with 120 spent leave 180 and 100), in
  every view, also one filtered to the account of only one of them. One fork module computes it
  (`app/fork/provisions.py`): `load` reads the spending and the category's provisions once per view, `count` and
  `dated` give each view the amount and the day; `load` also reads which occurrences are already a row, skipped or
  edited over its own months, so every view skips the same ones whatever window it reads, and a provision on a
  closed account takes no share of the spending. Every projection reads it: the shared rows
  (`_get_recurring_projections`: card, chart, Cash Flow, P&L, budgets), the Upcoming list, the calendar and the
  predictive forecast, and through them the ledger (#97: its rows carry `provision_used` and the nominal date, and
  offer only change from a date and end) and the dashboard views (#98: Upcoming with `provision_used`, month
  flow); #95's gate `overdue_counts` answers False for a provision. Lists show "Provision, X used"
  beside the description (`provision_used` on the projected row and the calendar item, localized on screen).
- **Days**: an occurrence after today counts on its date. One dated today or earlier counts what its month has left
  from tomorrow, while that month still has a day after today; a month that has ended counts nothing. A provision is
  never overdue (it is not in the overdue list: there is nothing to record), so Q52 does not apply to it. With
  nothing left an occurrence counts nowhere and is not listed. In accrual mode it still counts on its own day.
- **Never a row**: generation skips provisions (hourly run and button, also a run that selected the schedule just
  before it was switched: the lock re-reads it); switching on stops generation and moves nothing; switching off
  makes it a plain schedule that generates from its first occurrence after today (its pointer stood still, and
  catching up from there would write a row for every month already lived). Rows already generated stay untouched
  and count as spending of their month. A bank or hand-typed row is never matched to a provision (matching,
  reconciliation suggestions, and accepting a suggestion made before the switch), and the "generation failed" alert
  ignores it. Record, link and skip are refused (REST and MCP: "A provision is never recorded"), its occurrences
  list shows past and scheduled only, and the row menu has no "Occurrences" for it.
- **What can be a provision**: an expense with one category, not split, not a transfer schedule, not in a category
  treated as a transfer or ignored (its rows are not spending, so nothing would net and it would count on top of
  what was moved), not weekly or every two weeks (two occurrences in a month would each subtract the same month's spending); monthly to yearly are fine.
  Not made from a transaction (`source_transaction_id`, `skip_first`): that row would become its occurrence, so
  "Make recurring" does not offer the switch. Otherwise REST answers 400 and MCP an error, as for other refusals.
- **Spending estimate (F-003)**: with a chosen method, rows in the category of an active monthly provision (every
  month, not every N months, #88) that covers this month (started, not ended) are left out of the history and of
  the rows ahead, marked "scheduled" (the provision projects that spending). A yearly, quarterly, semiannual or
  every-N-months provision, one that ended or one that starts later leaves its category to the estimate: its own
  months are then counted by both (an over-projection, chosen over leaving the months between uncounted). With
  the Securo default, the predictive 90-day burn leaves the same categories out (`PredictiveEstimate.reportable`);
  the Cash Flow mean is upstream's and is not changed, since it replaces the rules anyway.
- **Series (F-005, #70)**: switched alone, the switch saves at once and reaches every part of the series that still
  runs, each checked. With other changes from a date it travels with them: the new part takes it, the old part
  keeps its own (so a provision can become a weekly plain schedule from January). A provision's day or frequency
  changes only for the whole series (from a date the month of the change would count twice or not at all).
- **Recurring screen**: a "Provision" switch under "Generate automatically" (which is hidden while it is on, since a
  provision never generates), disabled with the reason when the schedule cannot be one; a "Provision" badge beside
  the description. The month summary on the Recurring screen keeps the full amount (it sums the plan).

Consequence: a provision behaves like a per-category budget that lives on a recurring rule: Leisure 300 with 120
spent counts 180 for the rest of the month, 300 for each later month, and the estimate no longer counts Leisure on
top. Budgets of the same category see posted plus the provision's remaining, so the two never count the month twice.

## D-039 Transaction entry: one global create button, one dialog (2026-12-03, #116, #117)

Context: the "+" next to Transactions in the sidebar is 24px, hidden when the sidebar is collapsed, has no income or
transfer shortcut and does not exist on phones. The command palette linked `/transactions?new=1`, which nothing read.

Decision (#116): a floating split button at the bottom end for users who can write. The main part opens the same
`QuickAddTransaction` dialog as an expense; the arrow opens a click menu with Expense, Income and Transfer (the
transfer form saves through `transactions.createTransfer`, as the Transactions page does). `initialType` seeds a new
transaction's type and the dialog still lets it change. The palette asks for the dialog with a DOM event, so no page
needs a `?new=1` reader. The button sits under dialogs and fixed bottom bars (z-30) and the page content has
bottom padding, so footers stay reachable. The sidebar "+" stays and opens the same dialog.

## D-043 Categories: merge without delete, exclusion fix, provision guards, tags (2026-12-03, #122)

Context: upstream merges a category by deleting it with a destination. The forecast exclusion of the deleted
category was never repointed and cascaded away, so a merged category's spending silently came back into the
estimate. A provision could be moved into a transfer or ignored category, where its spending is not counted.
Native tags are hashtags in `Transaction.notes`; the migration left imported tags as a notes line
`Tags (Meu Dinheiro): ["name one", "other"]`, so they were not filterable.

Decision:
- **Usage** (`GET /api/categories/usage-overview`, `?unused_only=true`; MCP `list_category_usage`): per category the
  transactions (also through split lines), budgets, recurring schedules, provisions, recurring split lines, rules
  that assign it and forecast exclusions; `unused` when none.
- **Merge** (`GET /api/categories/merge-preview`, `POST /api/categories/merge`; MCP `propose_merge_categories`):
  everything moves to the destination through upstream's `_transfer_category_references`, then the source is hidden
  (archived, can be shown again) unless `archive=false`, which uses upstream's delete. The preview lists what moves,
  blockers and notes (`flags_differ`, `exclusion_differs`). A source that is archived and empty is refused.
- **Exclusion fix** (hook in `_transfer_category_references`, so the upstream delete is fixed too): the source's
  forecast exclusion moves to the destination, or is dropped when the destination already has one. The merged
  spending follows the destination's exclusion; the preview says when they differ.
- **Provision guards**: a provision never moves into a transfer or ignored category (merge, delete with a
  destination), and a category a provision counts cannot be made a transfer or ignored (update).
- A deleted provision still guards its category (restoring it must not put a provision in a transfer or ignored category), and deleted schedules count as usage, as upstream's delete counts them.
- **Tags** (`GET /api/tags`, `GET /api/tags/migrate-imported/preview`, `POST /api/tags/migrate-imported`; MCP
  `list_tags`, `propose_migrate_imported_tags`): the migration only appends hashtags (`name one` becomes
  `#name-one`, unsupported characters become `-`) with upstream's `notes_with_tags_added`; the marker line and
  all other text stay; a tag already in the notes is not added twice; a second run changes nothing; a note that
  would pass 1000 characters is skipped and counted. Apply takes the previewed transaction ids and is refused when
  one no longer matches. No tag table and no tag hierarchy: upstream's tags stay hashtags.
- **MCP** `propose_update_category` previews field changes and applies with the usual `apply=true` gate.

Consequence: merging keeps transactions, rules, schedules, budgets, exclusions and provisions; nothing is deleted
unless asked. No migration. Screens on the Categories page, reusing its dialogs and `CategorySelect`: an "Unused" toggle beside the expand/collapse control, a merge button in each row (dialog: pick the destination, see what moves and any blocker, choose hide or delete, default hide), and a "Normalize tags" button in the header (dialog: preview of the transactions and tags, then Apply for exactly those). REST and MCP are complete.

## D-042 Installment settlement, stopped detected payments and provision group scope (2026-12-03, #121)

Real migration data showed three limits: an early payoff leaves a "remaining" that a parcel's number invents, a wrong
inferred future payment cannot be stopped without turning detection off, and a provision on a parent category ignores
its children.

- **Purchase total**: the remaining of a recognized purchase is the total the user gave less the payments recorded,
  never negative (160 with 40, 40 and 80 leaves 0; 80 with 20 and 60 leaves 0). Without one nothing changes: a marker
  alone is all there is and no payment is made up from it. When a payment after the first is not near the regular
  amount the preview only offers `suggested_total` (count x regular amount); it is stored only when the user passes it
  as `purchase_total` (`recognized_installment_series.known_total`, f009). Nothing is inferred and no row is touched.
- **Cross-account**: a combination may take candidates of different accounts with `cross_account=true`; every row
  keeps its account. The preview lists those offers separately (`combine_with[].cross_account`).
- **Settlement**: `settled_at` on the recognition record (f009) marks a purchase paid off. The forecast then projects
  no more of its detected parcels and `explain` lists it under `commitments.stopped` with the reason `settled`. A
  purchase also counts as paid off for the forecast when its posted payments reach the total the user gave.
- **Stale pending parcels**: pending parcels still to come (the existing "still to come" rule: pending, after today,
  not marked paid) of a settled or paid-up purchase are flagged, never inferred from a marker. They are cancelled
  only with the exact ids the user confirmed, through the existing cancellation (so its protections apply); posted
  parcels are never touched. They are not hidden from the forecast before then: they are rows, so the user decides.
- **Stop projecting this**: `suppressed_detected_patterns` (f009) holds (pattern key, direction). The forecast skips
  that pattern (and, as for any detected pattern, its history stays out of the burn); `explain` reports it as
  `stopped`. History, transactions and the other patterns are unchanged. REST: `/api/installments/suppressed-patterns`.
- **Provision scope** (f010): `provision_include_group` is nullable; null or false is today's exact category. True
  counts every category of the provision's category's group (a category without a group stays exact). A group
  provision and a provision of one category inside the group never count the same money twice: the inner provisions
  count what they have left, the group counts what the whole group has left less what they count (Leisure 300,
  Entertainment 100, 40 spent in Entertainment: 200 + 60). The estimate leaves out every category of a group provision,
  as it does for an exact one. Refunds, pending rows and the floor at zero are as for an exact provision.
- Every action has REST and MCP (`propose_settle_installments`, `propose_stop_detected_payment`, and the new fields
  of `propose_recognize_installments` and the recurring tools); writes need `apply=true` from an external token.

Consequence: a recognized purchase can end where the user knows it ended, and the forecast stops asking for money that
is no longer owed, with every step visible in a preview and reversible (unsettle, resume, group scope off).


## D-040 Account selection in the page and one financial context (2026-12-03, #118)

- **Inline selector**: the same selection and the same saved scopes as D-035, drawn in the page (a checkbox per account,
  unticked accounts stay listed, All / Available / None, Collections as presets, balances beside each account: confirmed
  and projected at the end of the range). The popover stays the default for widgets; Transactions (List and Ledger) and
  Cash Flow use `variant="inline"`. The Dashboard balances widget keeps its popover until lane C adopts the variant.
- **One sentence**: "Showing X (source)", the source being this view's selection, the view's selection inside or instead
  of the Collection chosen at the top, or an account filter from the link or filter bar.
- **Context panel**: a collapsible section above List and Calendar fed by `GET /api/transactions/ledger` with `limit=1`,
  the same server figures as Ledger mode (the Ledger keeps its own always-open summary). It asks only while open, never
  sends the page's visibility filters, and says so: balances follow the accounts and the period, not the filters. Open or
  closed is remembered on the device.
- **Scopes**: Ledger keeps its own scope (`ledger`, default available) and List its own (`transactions`, default all):
  merging them would change what people already see, so it is left as is. The Calendar stays one account (the filter
  bar), since its day balances are per account; its panel follows the page's filter or the Collection.
- **Cash Flow**: the report endpoints already take account ids (also with estimate and budgets), so the tab got its own
  saved scope (`reports:cash-flow`); other report tabs keep the Collection.
- **Last mode**: `securo.transactions.view` in localStorage (device-local, like the page size); a link's `view` wins.
- **Reconciliation**: `test_cross_view_reconciliation.py`: ledger closing = month flow = calendar = Cash Flow report
  for the same scope and month on every F-006 component (the Cash Flow bill-date rows excepted as in
  PROJECTIONS.md). Viewing writes nothing (`test_viewing_future_months_writes_nothing`, REST GET).

### #119: account appearance (same D-040)

- **Columns, not a side table**: nullable `accounts.icon` (50) and `accounts.color` (7), migration f008, additive and
  reversible; nothing is backfilled, so every existing account looks as before and no balance is touched.
- **Fallback chain**: institution logo (an existing request), then the account's own icon and colour, then the type
  default. A colour without an icon draws the type icon on that colour; an icon without a colour uses slate.
- **Values**: an icon is a catalogue name or one emoji; a colour is `#RRGGBB` (stored upper-case); an empty value clears.
  The form offers eight colours, each at 4.5:1 or better against the white icon (tested).
- **Bank-connected accounts** may be decorated too (like `include_in_available`: a household choice, not provider data);
  their name, balance and history stay locked.
- **MCP**: `propose_set_account_appearance` (preview, then `apply`, external callers only); `list_accounts` returns both.
  Creating a manual account with a look is two steps (create, then set) so the create tool stays upstream's.
- **Not colour alone**: ledger rows already carry an icon and a word for overdue, pending, projected, skipped and
  transfers, and amounts a sign. Dashboard widgets are lane C's.

### #142: context panel beside the list (same D-040)

- **Left panel on wide screens** (`lg`, 18rem, sticky, collapsible, state remembered): one compact account table
  (Confirmed, Projected, Total), All / Available / None and collections on top, then Results (Income, Expenses, Result)
  with the rest behind Details. Same ledger endpoint, no new calculation. Stacked and folded by default on phones.
- **Skipped as not small**: status filter chips and a List running balance. Ledger mode keeps its own summary.
- **Trade-off**: at 1440 wide the list is 848px, so its last columns scroll horizontally; folding the panel gives them back.

## D-041 Dashboard widgets: three overlaps become modes of existing widgets, saved layouts are read through an alias map (2026-12-03, #120)

Decision: Month result becomes the "Summary" mode of Month results (`fork-results`, with Table and Chart);
Spending breakdown (`spending-distribution`) becomes the Donut form of By category (`fork-categories`, which also
takes side, confirmed or projected values and the budget beside expenses); Upcoming becomes `fork-payables` showing
both sides over the next 30 days. Overview, Account balances, Balance flow and Cash flow stay separate (different
meaning). Spending by category (`spending-by-category`) stays: its month-over-month chips and drill-down are not in
the fork categories widget, and the audit said to keep it until they are (overrule to merge it later).

Layouts: a layout item may carry a small `config` (scalars only, at most 8 keys; validated server side, additive,
old rows stay valid). `resolveLayout` maps the old ids through `LEGACY_WIDGETS` before it drops unknown ids, keeps
the first place and width, and a widget saved under both names keeps its own mode. It never writes: the migrated
arrangement is saved at the person's next change, so a rollback to the previous image still reads the old rows.
Account scopes need no mapping: none of the three old widgets had one (they used the Collection), and the merged
ones keep their existing view ids, so `account_scopes` rows are untouched.

Semantics that change for someone who had the old widgets: Month result figures now come from the month-flow
projection of the widget's own account selection (default: available accounts) instead of the summary endpoint
under the global Collection; Spending breakdown reads the categories route (refunds netted, confirmed or projected)
instead of the spending summary; Upcoming now lists pending rows and transfers as To pay and To receive do (the old
list showed recurring occurrences only), over today plus 30 days read from this and next month.

Also in D-041: the budget beside expenses is offered only while the widget shows every account (the budget plan is not
per account); the first mode change on a never-customised dashboard saves the default arrangement as the person's own
(the same as moving any widget); "See all" is shown for one side over a month only.
Decision (#117): the one dialog gets Expense, Income and Transfer tabs (the Transfer tab is the transfer form hosted in the
same shell and saved by `createTransfer`; the amount, description and date carry across a tab switch). The primary
fields are amount, date, description, account and category; everything else is under "More" or, by the user's
`transaction_fields` preference (always, collapsed, hidden, kept in the free-form `user.preferences`, no migration),
in the form. A field that holds a value is never hidden, and hidden fields stay mounted, so an edit sends them
unchanged. A new transaction takes its account's currency until a currency is chosen on purpose; an existing row
keeps its own. The posted/pending status is a footer switch (a date after today starts pending until it is used);
reconciled, scheduled and projected stay derived. One Repeat control: Once, Every N periods (the #88 interval) or
Installments; provisions stay on the Recurring page. Closing with changes asks first, and an amount error shows
after the field is left, not while typing.

## D-044 The forecast projects a given purchase total minus what is paid (2026-12-03, #138)

Context: #121 stored the purchase total the user gave, but the forecast used it only to stop a purchase that was paid
up (D-042). A detected pattern still projected `count - number` parcels at its typical amount and pending parcel rows
their own amounts, so a total of 160 paid as 40, 40 and 80 could still project a fourth parcel. Matheus chose option A
on the PR 126 review.

Decision: when a recognized series has a given total, what the forecast projects for it is at most the total less
what is paid, never negative, all in the series' own currency.
- Paid is the posted parcels dated today or earlier. A parcel imported as posted but dated later is still to come:
  its row projects it and it is not paid yet.
- Rows still to come (pending parcels of any date, later-dated posted ones) draw on the remainder in parcel order; the
  last one takes the rest and later ones project nothing. A row a card or provider account leaves out of the forecast
  still draws on it (the debt is owed). A paid-up purchase projects 0 (A: 160 as 40, 40, 80; B: 80 as 20 and 60).
- A detected pattern projects what is left after those rows: its typical amount until that runs out, the last parcel
  taking the rest (total 275, three of 50 paid: 50, 50, 25). The remainder is converted to the forecast's currency
  with today's rate and compared with the amount the pattern projects, so the detector's average does not matter.
- Nothing is invented: a total larger than the parcels cover does not raise a parcel above its own amount.
- Without a given total, and for series not recognized here, the forecast is exactly as before. The predictive
  forecast, REST and MCP (including `explain`) share the code, so they agree.
- Not changed: other readers of pending rows (the budget forecast, the dashboard and Cash Flow lists) still show the
  stale pending parcels; the settlement flow offers to cancel them (D-042).
## D-045 Group provisions: inner allowances in another currency and skipped inner occurrences (2026-12-03, #136)

Context: D-042 made a group provision leave out what provisions of single categories inside its group already count.
The deep review of #121 found two gaps: that deduction only matched inner provisions in the group's own currency, and
it still deducted an inner occurrence that was skipped or already a row.

Decision (backend only, no migration, no new setting): an inner provision in another currency is converted to the
group's currency at today's rate (the way the group's spending is) before it is taken out (group 300 EUR, inner 100
USD with 40 USD spent, 0.9 EUR per USD: 300 - 36 - 54 = 210.00 EUR). Without a rate the inner amount is not guessed:
the group is not reduced by it and the currency is reported as unconverted, as for spending. An inner occurrence that
is skipped or already a row counts nothing, so it leaves nothing out of the group. Same-currency figures are unchanged.
An inner allowance leaves out of one group provision only (the one in its own currency, else the first currency), so
two group provisions on one group in different currencies never both take it out. Known and not changed here: an
occurrence skipped before the schedule became a provision still takes its share of the month's spending from siblings
(the ledger cannot tell a skipped one from a recorded one), and the unconverted-currency note is shown by the MCP
provision preview only, not by the dashboard, forecast or calendar.

## D-048 Primary currency per workspace; a transfer keeps what was exchanged (2026-12-09, #151)

Upstream keeps one primary currency per user, so a person with a EUR workspace and a BRL workspace saw the last one
saved in both, and saving one restamped the other's rows, including both legs of cross-currency transfers (each leg
was revalued on its own, so the Cash Flow FX adjustment moved). Decision (no migration): a person's currency in a
workspace is `preferences.workspace_currency[<workspace id>]` when set, else `currency_display` (upstream's value,
unchanged, so a single-workspace user resolves as before). `User.primary_currency` reads a context variable holding
the workspace being served, bound by `current_workspace` (REST), `registry.call_tool` (MCP), the stamp functions (the
row's own workspace) and the loops of the background jobs; every other reader follows without edits. Saving a
workspace (`PATCH /workspaces/{id}`) or a currency in the profile (`PATCH /users/me` with `X-Workspace-Id`) sets only
that workspace's entry and restamps only that user's rows in that workspace; `currency_display` and the stored map
are never replaced by a client's copy (a form that never saw the map cannot erase it). `GET /users/me` overlays the
resolved currency on `currency_display`, and the workspace switch refetches it. Transfers: both legs of a
cross-currency pair carry one primary amount, the first of a typed amount, the native amount of the leg already in
the primary currency, the debit leg's market conversion, in creation, recurring generation, the restamp and the FX
healers. Missing rates in reports are #152 (D-049). Existing data is repaired only by `repair-workspace-currency`
(dry run by default, `--set <workspace>=<CUR>`, `--apply`, idempotent, scoped to the named workspaces), applied in
production only on Matheus's yes. Settings audit: forecast settings are keyed by workspace already; the credit card
accounting mode and the number format are instance-wide app settings by upstream's design and stay global; language,
date format, text size and theme are per person. No other workspace setting leaked.
## D-049 Missing exchange rate: left out of the total and named, never 1:1 (2026-12-09, #152)

Two sibling SQL helpers disagreed (`line_amount_primary` kept a missing stamp NULL and the dashboard dropped the row;
`line_primary_or_amount` counted it at its native amount, so Cash Flow and the category breakdown counted EUR 1,800.00
as BRL 1,800.00), and Python paths fell back to rate 1. Decision, one rule for every total in the primary currency:
a row counts at its stamp; a row with no stamp counts at its native amount only when it is already in the primary
currency; a foreign row with no stamp and no rate is left out and its currency is named in `unconverted_currencies`
(with `fx_fallback` true), additively, on the dashboard summary, income/expenses, cash flow and its summary, the
category breakdown, the ledger, the month flow and the `aggregate` tool. `strict` is opt-in on
`line_primary_or_amount`, so budgets and the other callers keep today's behaviour until they get an indicator (they
are listed as a follow-up). The ledger and the month flow are balance walks: they keep their balance estimate and
name the currencies that have no stored rate. `fx_rate_service` is unchanged; callers use `convert_or_none`. The
dashboard summary's `fx_fallback` is true for a missing balance rate or a left-out row, so a partial total never reads
as complete. The dashboard's spending-by-category and monthly-trend lists are plain arrays with no place for a flag:
they stay as they were and are a follow-up. One notice component, with the existing words, in English and pt-BR.

## D-047 Readability: a text size setting, sign colours and action colours (2026-12-03, #146)

Context: on large screens most text was 12 px and 376 places used 9 to 11 px, which a bigger root size cannot scale;
amounts were red or green in a few places only; only the main button carried colour.

Decision: a per-user Text size preference (Normal 100%, Large 112.5%, Larger 125%, default Large) saved in the
existing `preferences` as `text_size` and applied as the root font size; the Large default is also in `index.css` so
the login page matches. Every fixed 9 to 11 px size moves to rem and 12 px (0.75rem) is the smallest, by the
re-runnable `fork/tools/px-to-rem.py`. Amounts use one helper, `amountClass` (positive green, negative red, zero
neutral; `owed` flips it for card debt), over the tokens `--amount-positive` and `--amount-negative`, which are the
theme's chart income and expense colours shifted for contrast, so every theme works in light and dark. Where a
column is not signed (budget spending, report columns not marked signed) nothing is coloured: a figure that is
always positive is not "good news". Add income is green and Add expense red in the create menu and the dialog's type
tabs; other outline buttons colour their icon with the primary colour. No stored data or backend change.

## D-046 Big screens: a per-page full-width toggle and direct resizing (2026-12-03, #145)

Every page sat in one 1280 px box, a third of a 1920 screen was empty and the Transactions table was cut. Decision
(frontend only, no migration, no backend change): the box width is a per-page, per-user choice kept in
`user.preferences.page_width` ({ page: boolean }), toggled by an icon button in the top bar (hidden on phones, where
nothing changes). Full width by default on Dashboard, Transactions, Reports, Budgets and the account detail page;
boxed (today's layout) everywhere else. Full width removes only the max width, never the padding. Sizes are
adjusted the direct way, with no layout engine: the Transactions columns keep their drag resize, the context panel
gets a drag handle (240 to 640 px, remembered in this browser like the column widths, reset by double click) and
starts at 384 px from 1700 px windows (288 before), the Account column starts at the longest account name (a width
the user dragged wins) and the dashboard widgets keep their resize. Text size and colour are lane #146.
Default Transactions column widths (before a user drags any) went from 105/320/180/160/160 (date, description,
category, account, amount) to 105/200/140/fitted/140 so the Amount column fits at 1440 wide with the panel open; a
long description shortens with an ellipsis there, and every saved width still wins.

## D-050 MCP tool text states facts; the in-app agent's wording rules live in its own prompt (2026-12-09, #158)

ChatGPT warned about "potentially unsafe instructions within MCP tool content" and intermittently blocked calls to
`propose_create_payee` and `propose_update_transaction`. Every one of the 52 `propose_*` descriptions opened with
upstream's `_PROPOSAL_PREFACE`: "The user MUST confirm", "Never set apply=true on the first call", "Describe results
as ... NEVER as 'I created'". That is the Securo agent's behaviour guidance, written into metadata every client
reads. Decision: (1) one convention for all 91 tools: what the tool does, reads, changes, how it is authorized;
declarative, no wording or behaviour rules for the reader (`docs/fork/guides/mcp-tool-text.md`); (2) one shared
preface that states the server behaviour as it is (preview by default, nothing written; apply for an external token with write access, with any apply-only arguments); (3) the guidance for Securo's
own agent (a preview is not a completed change, the UI renders the diff card, never pass `apply`) moves to
`_RUNTIME_GUARDRAIL`; (4) every tool gets a `title`; `destructiveHint: false` is a reviewed list
(`ADDITIVE_PROPOSALS`: eleven proposals whose apply only inserts; `propose_create_transaction` is not one, because its save can pair the new row with an existing one as a transfer leg) and every other proposal keeps the spec default;
proposals omit `idempotentHint` until #159 (D-051), whose replay makes it true; every read tool is `readOnlyHint: true`, checked by a test that runs each one and fails on any write statement. Known limit (deep review): a read that converts currencies can fill the shared `fx_rates` cache and call the rate provider (`sync_rates`); that is a cache, not ledger data, and is left as is (D-036 covers only the ledger and the transfer preview).
Not changed: names, parameters and schemas, `error` strings, the combined preview/apply
design. Consequence: a test scans every description and parameter description for the banned patterns, so a new tool
follows the convention. Not claimed: that ChatGPT is fixed; that needs Matheus's own check with the checklist in the
guide.

## D-051 MCP apply: server-checked proposals (2026-12-09, #159)

An external client could execute any proposal with `apply=true` on its first call, with any arguments, as often as it
was repeated; only the tool description said otherwise. Decision: the guarantee moves to the server, in one fork
module (`app/fork/mcp_proposals.py`) that `mcp_server/registry.call_tool` runs for every `is_proposal` tool, so no
tool changes. A preview hands out a `proposal_id` (Redis, 24 h, bound to tool, workspace, user, an arguments hash and
a fingerprint of the preview); an apply needs it, reruns the preview without writes and compares, claims the id with
`SET NX`, applies and stores the result, so a retry replays it. Without an id the apply is refused with the preview
and a new id (one extra call for an old client). Every proposal result gets `status` and, when rejected,
`error_code`; existing keys and `error` texts are untouched. Kept: combined preview and apply tools (names and
schemas stay), preview tools `readOnlyHint` false, the internal runtime unchanged. Costs: an apply is two handler
runs (the preview rerun, then the write), and a store outage stops applies (previews still work). A tool result's own
`status` key (one tool) moves to `record_status`. Detail and error codes: `docs/fork/guides/mcp-apply.md`.

## D-052 Eight backend CI shards, folded after every release (2026-12-09, #162)

Backend CI took 11 to 12 minutes per PR, almost all of it the test run, and the four shards drifted apart after
every round that added tests (6 to 11 minutes on PR 156), because new tests have no recorded duration. Decision
(Matheus, 2026-12-09): eight shards instead of four, with the durations folded from a current CI run, and the
coordinator folds the release PR's durations into `backend/.test_durations` with every release record. Public
repository, so the extra runners cost nothing. Upstream's `ci.yml` and `merge_test_durations.py` carry the change
as a three-value hook (shard count, splits, coverage combine).
Follow-up (#166): the apply protocol's refusal texts state facts in the same convention as the descriptions
(D-050); `test_mcp_tool_text.py` scans them too.

Follow-up (same day): eight shards brought the slowest from 11.2 to 9.5 min, not lower, because CI gives a whole
file to one worker (`--dist loadfile`) and five fork sweep files took 3 to 7.4 min each. Each sweep is now a
`sweep(part, parts)` factory in its file, with `*_part<n>.py` files running the other slices of the components
(same 749 tests, no file over about 2 min). A new sweep that grows past 2 min gets a part file the same way.

## D-053 Upstream's refund rule, and detected recurring items paused until reviewed (2026-12-28, #172)

Upstream v0.28.0 counts a credit by its category (ADR 0086, `categories.is_income`), links refunds to purchases
(ADR 0033) and creates recurring schedules it detects as active (ADR 0077). Matheus's decisions:

- **Refund rule: upstream's.** A credit in an income category, or in none, is income; in any other category it is
  money back and lowers that category's spending, below zero when it exceeds the period's spending. A debit is
  always spending. This replaces the per-category sign netting (Q9, Q21) in the category breakdown and the ledger's
  totals, and the breakdown now adds up to the dashboard card. Rows excluded from the reports stay excluded.
- **Linked refunds count once, in the purchase's month**, in every fork view without an account filter; balances keep
  the real dates, also in the dashboard's balance chart (upstream moves the refund to the purchase's day there; the
  fork asks for its `netting=false`). The ledger and the month results show the money moved outside that month under
  "other". Provisions and the spending estimate read the same links. With an account filter both rows count whole, as
  on upstream's dashboard.
- **The inferred income categories are reviewed before deploying.** Upstream's migrations mark them from names,
  groups and history, so a category holding only refunds can be marked as income. The mark is a checkbox on the
  category; the review lists the marks and the past months they move.
- **Detected schedules start paused** (`app/fork/detected_recurring.py`), in every workspace: they are in no projection
  and take no bank charge until resumed, and then start from today. The predictive forecast,
  which reads patterns from the transactions themselves, leaves out one whose detected schedule is paused, ended or
  deleted (Matheus, 2026-12-29): its charges then count in an estimate read from history, while a fixed estimate stays
  the amount the user set, so there they leave the forecast; a running one counts once, by its
  schedule. The notice about new detected items says they are paused. Parcels of an installment purchase and patterns
  the user stopped projecting (#121) are never proposed. Deleting one permanently dismisses its pattern.
- **Installments a card's provider balance already holds** move the balance on the purchase day (upstream #2280) and are
  an expense of their own month. The month results show the difference under "Other movements", not as an exchange
  rate; the ledger shows it on its "Exchange-rate and bank adjustment" lines.
- **No automatic grouping** of several payments into one schedule: payments that happen to add up to its amount are not
  evidence that they pay it.
