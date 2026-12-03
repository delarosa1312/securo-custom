# Upstream synchronization

Upstream: `securo-finance/securo`, AGPL-3.0, releases every few days (eight between 2026-10-21 and 2026-11-24).
Our base: `v0.23.0` (`2d13bc5f`), synced from `v0.22.0` on 2026-11-29 (#25, record below). The fork must stay cheap to upgrade, so the patch inventory below is the
budget: every row is something to carry through each sync until its removal condition is met.

## Branches

| Branch | Role | Rules |
| --- | --- | --- |
| `upstream-main` | pristine mirror of upstream `main` | fast-forward only, never a fork commit |
| `main` | our integration branch, on a stable upstream tag plus our patches | never rebased or force-pushed; merges only |
| `<type>/<issue>-<slug>` | issue-linked feature branches from `main` | one issue, one pull request |
| `sync/<tag>` | one upstream release merged into a copy of `main` | created per sync, deleted after merge |

## Sync procedure, per upstream stable release

`fork/tools/sync_upstream.py` does steps 1 to 3 and the checks of 5, and writes the report for 4 and 7 (D-014).
The daily workflow runs it; by hand, `python3 fork/tools/sync_upstream.py` reports and `--apply` writes. Rehearsed
in a scratch clone on 2026-11-26 (#3): a base of `v0.21.0` plus our patches synced to `v0.22.0`, a deliberate
conflict, its resolution by hand, and today's state.

1. Base and target: the base is the newest stable tag (`vX.Y.Z`, no suffix) already in `origin/main`; the target is
   the newest published upstream release after it (drafts and prereleases skipped). No newer release: report and
   change nothing, even when upstream `main` has moved (it holds unreleased work, often migrations).
2. Mirror: `git fetch upstream --tags`, then fast-forward `upstream-main` to `upstream/main` with a plain push
   (only when `origin/upstream-main` is an ancestor; a plain push refuses anything else), and push the target's
   own tag (`refs/tags/<tag>`, upstream's tag object; the release build requires the base tag on the fork). A tag
   of that name already on the fork with another object is left alone and reported. Done only when a release is
   synced.
3. Trial merge: `sync/<tag>` from `origin/main`, `git merge --no-ff <tag>` (the tag, never upstream `main`). The tool
   merges in a temporary detached worktree, so no local branch moves. When `sync/<tag>` already exists it builds on
   it and merges the newer `main` in, so the branch only moves forward.
4. Conflicts: the tool resolves none and pushes nothing (its merges run with `rerere` off, so a recorded resolution
   is never replayed); it opens an issue, or writes into the tag's open pull request, listing each file as fork hook
   (patch inventory row), migration, changed by the fork but not inventoried, or upstream only. Resolve only the
   mechanical ones by hand (`python3 fork/tools/sync_upstream.py --tag <tag> --keep-worktree` leaves the conflicted
   merge in a worktree) and push the result to `sync/<tag>`. The next run opens the pull request and lists every
   file where the branch differs from the tool's own merge as "changed by hand", for review. A conflict in money
   logic or in a migration stops the sync and becomes a question for Matheus, with both sides shown.
5. Overlap review: the report lists every upstream file changed in the range that `main` also changed since the
   base tag (from git, so it cannot miss a hook), with its patch inventory row, or "not in the patch inventory"
   when the inventory has drifted. Read the release notes and the diff of each. Where upstream now does what a patch
   does, retire the patch (remove the hook and the fork code, keep the data path described in its removal
   condition). The report also lists upstream workflow files the range adds or changes: once merged they run in the
   fork (a new one is enabled), so read each and disable any that does not apply (table below).
6. Migration graph: both chain checks (`fork/tools/check.sh migrations`), then on a scratch PostgreSQL: `alembic
   upgrade heads` with `main` on an empty database, then `upgrade heads` with the merge on that same database (the
   deploy path), `alembic heads` and `current`. After a sync that brings upstream migrations there are exactly two
   heads, upstream's number and our `f...` (rehearsal: `131` and `f001`). The workflow runs this on a PostgreSQL
   service; by hand pass `--alembic-db postgresql+asyncpg://...` of a throwaway, empty database.
7. `fork/tools/check.sh`, the full backend and frontend suites through `fork/tools/test.sh`, then the E2E scenarios
   of every active patch. Compare failures with upstream's own CI for that tag before calling one ours. A pull
   request opened with the workflow's default token starts no workflow run, so the tool dispatches `ci.yml` on the
   sync branch. When the release changed `docker-compose.prod.yml`, `check.sh` reports `Coolify files rendered`
   as stale: run `python3 fork/deploy/render.py` on the sync branch and read the diff of `fork/deploy/coolify/*.yml`.
   A new upstream service on the backend image goes into `fork/deploy/production.override.yml` (every
   backend-image service runs the custom tag) and gets limits in `staging.override.yml`; render again and commit
   the result to `sync/<tag>` (`DEPLOY.md`, Deploy files).
8. Pull request `sync/<tag>` to `main` (the tool opens it): security callout first, release notes summary (sections
   with item counts and the "Before you update" section of every release in the range), overlaps, new upstream
   migrations, upstream workflow files changed, migration results, files changed by hand. The tool owns only the block between its markers and
   rewrites it when something changed; add the conflicts resolved, patches retired, and the test and E2E results
   below it, where they are kept. A failed migration check puts `[checks failed]` in the title and fails the run.
   Never merge a failing sync.
9. After merge: tag `v<tag>-custom.<n>`, build images, staging first, production only with Matheus's yes.

One open proposal at a time, marked `upstream-sync` and by a hidden `fork-sync` marker in its body:
- one per tag: the tag's pull request when it has one (a later conflict or refused push is written into it, with
  `[conflicts]` or `[run locally]` in the title), else its issue. A pull request someone opens from `sync/<tag>` is
  adopted: the tool adds its block above that text.
- a newer tag replaces older proposals, pull requests and issues alike: the tool marks each `kind=superseded` and
  closes it with a link (branches stay; deleting is Matheus's call). One a person reopens stays open, for example
  an older security release to merge before a conflicting newer one.
- a proposal for a tag that a person closed is not opened again: the run reports it and waits for a newer
  release (reopen it to resume). Closing the tag's issue once its pull request is open does not count.
- once a tag reaches `main` (the sync pull request merged), the next run closes any proposal still open for that
  tag or an older one.
- only proposals by Matheus or the workflow, from branches of this repository, count; anything else is ignored.

Security releases are synchronized first, ahead of feature work. The signal is a published upstream advisory whose
patched version is inside the sync range, or release notes naming a vulnerability, a CVE or GHSA id, XSS, CSRF or
SSRF. Advisories come first because notes may say nothing: `v0.19.0` fixed GHSA-jxf3-r7wj-8frj (high, stored XSS)
and its notes do not mention it. The proposal gets the `security` label, `[security]` in its title and the callout
at the top.

Automation: `.github/workflows/fork-upstream-sync.yml` runs the tool daily (07:17 UTC) and on manual dispatch
(inputs: a tag, dry run). It contains no merge, tag, release or deploy step, and runs in two jobs so that the
release's own code never runs next to a write token. `check` has a read-only token, no persisted credentials and
the PostgreSQL service: it trial-merges and runs the chain checks and alembic (`--checks-only`), and hands
`checks.json` on. `propose` has the write permissions and runs only git and `gh` from `main`'s copy of the tool: it
redoes the merge, refuses unless the tree equals the one `check` tested, then pushes and proposes
(`--apply --checks-from`). The tool also keeps tokens out of the environment of every command that runs upstream
code, and its pushes carry no tag (`--no-follow-tags`) except the one push of the synced release's own tag.

Which token the write job uses (the first that is set up; "Sync access and repository rules" below):

- **The sync app** (decided 2026-11-29, #41): a GitHub App of Matheus's, installed on this repository only, with
  read and write on Contents, Pull requests, Issues and Workflows and nothing else. The job asks GitHub for a token
  that lasts one hour and is limited to those four permissions (`actions/create-github-app-token`, pinned by
  commit). It pushes upstream workflow files, opens the pull request itself, and CI starts on it. The app's pull
  requests and issues count as the tool's own (`trusted_authors`, from the app's name the job passes on).
- **`FORK_SYNC_TOKEN`**, the fallback: a fine-grained personal access token with the same four permissions. It
  works the same, but acts as Matheus and lasts until it expires.
- **The default token**: GitHub refuses its push of a file under `.github/workflows/` (upstream changed them in
  three of the four releases before `v0.22.0`), so the job opens an issue asking for a local run
  (`python3 fork/tools/sync_upstream.py --tag <tag> --apply`, with a `gh` login that has the `workflow` scope). It
  cannot open pull requests here either, so a clean sync pushes `sync/<tag>` and opens an issue with the link that
  opens the pull request in one click; the next run adopts that pull request, fills in its description and closes
  the issue. It dispatches `ci.yml` on the sync branch and links that run, because a pull request opened by the
  default token starts no workflow run.

Every key and token lives in the `fork-sync` environment, limited to `main`, never as a repository secret: once a
sync branch is pushed, the release's own workflows run on it in the fork, and a repository secret would reach
them. An environment secret reaches only the sync's write job, which runs `main`'s copy of the tool.

Quoted upstream text in a proposal has `@user`, `#123`, `owner/repo#123`, `GH-123` and issue or pull request URLs
put in code (code spans stay as they are), so it pings nobody, links none of our issues and creates no
cross-reference on upstream. Tool output is quoted in fenced blocks. The tool refuses to run against
`securo-finance/securo`. Nothing is ever written to upstream.

### Sync access and repository rules (Matheus's clicks, decided 2026-11-29, #41)

Nothing here is pasted into a chat or committed; the private key goes straight from the downloaded file into the
environment secret. Each part works on its own; without Part 1 the sync keeps the default token's issues.

**Part 1: the sync app.**

1. github.com, your picture, Settings, Developer settings, GitHub Apps, New GitHub App.
2. GitHub App name: a name of your choice that GitHub accepts (it must be unique on GitHub, for example
   `securo-custom-sync-` and a word of yours). Homepage URL: `https://github.com/delarosa1312/securo-custom`.
3. Webhook: untick Active.
4. Permissions, Repository permissions, set to Read and write: Contents, Issues, Pull requests, Workflows.
   Metadata turns Read-only by itself. Leave every other repository, organization and account permission at No
   access. Subscribe to events: none.
5. Where can this GitHub App be installed: Only on this account. Create GitHub App.
6. On the app's page, General: note the Client ID (it is not a secret).
7. Same page, Private keys, Generate a private key: the browser downloads a `.pem` file.
8. Left menu, Install App, Install next to `delarosa1312`, Only select repositories, `securo-custom`, Install.
9. The repository: Settings, Environments, `fork-sync`. Deployment branches and tags must say Selected branches and
   tags with `main` only (already so).
10. Environment secrets, Add environment secret: name `FORK_SYNC_APP_KEY`; value the whole `.pem` file opened in a
    text editor, from `-----BEGIN` to the last `-----` line. Add secret.
11. Environment variables, Add environment variable: name `FORK_SYNC_APP_CLIENT_ID`, value the Client ID. Add
    variable.
12. Delete the `.pem` file from the computer (empty the trash too). GitHub keeps no copy; a lost key is replaced by
    generating a new one.
13. Check, once this change (#41) and the `v0.23.0` sync are merged: the repository's Actions, Fork upstream
    sync, Run workflow, tick "Report only", Run; it ends green. Then once more without "Report only": the step
    "Token from the sync app" runs (not skipped) and the run finds nothing to sync.

Rotation: an app key does not expire. Generate a new key once a year (step 7), put it in `FORK_SYNC_APP_KEY` (step
10, Update), then delete the old key on the app's page. A key that may have leaked: delete it on the app's page
first, which stops it at once. To stop the app entirely: uninstall it (Settings, Applications) or delete the secret;
the workflow then falls back to the default token.

Fallback, only if the app is not wanted: a fine-grained token instead of steps 1 to 12. github.com, your picture,
Settings, Developer settings, Personal access tokens, Fine-grained tokens, Generate new token; Resource owner
`delarosa1312`; Expiration 90 days (GitHub mails before; an expired token fails the job at checkout); Only select
repositories, `securo-custom`; Repository permissions Read and write: Contents, Issues, Pull requests, Workflows;
nothing else. Store it in `fork-sync` as the environment secret `FORK_SYNC_TOKEN`. It acts as Matheus: his pull
requests, which he cannot approve himself.

**Part 2: ruleset for `main`.** Today `main` is unprotected: any token with `contents: write` can push or
force-push it. With the ruleset, `main` changes only by merging a pull request whose CI passed, with a merge
commit (`gh pr merge <n> --merge -R delarosa1312/securo-custom` or the Merge button, as in `PROCESS.md` step 9).

1. The repository: Settings, Rules, Rulesets, New ruleset, New branch ruleset.
2. Ruleset name `main`; Enforcement status Active; Bypass list: leave empty.
3. Target branches: Add target, Include default branch.
4. Branch rules: keep "Restrict deletions" and "Block force pushes" ticked.
5. Tick "Require a pull request before merging": Required approvals 0 (Matheus is the only maintainer and cannot
   approve his own pull request); Allowed merge methods: Merge only (untick Squash and Rebase).
6. Tick "Require status checks to pass": leave "Require branches to be up to date before merging" unticked; Add
   checks, typing each name and picking the one from GitHub Actions: `Backend Tests`, `Frontend Checks`,
   `Migration Chain`, `Doc Paths`, `Installer Script`, `Helm Checks`. Each runs on every pull request to `main`
   (`Backend Tests` stands for the lint and test shards).
7. Leave every other rule unticked (no linear history: our merges are merge commits). Create.

**Part 3: ruleset for `upstream-main`.** The sync only fast-forwards it; nothing may rewrite or delete it.

1. New ruleset, New branch ruleset; name `upstream-main`; Active; Bypass list empty.
2. Target branches: Add target, Include by pattern, `upstream-main`.
3. Keep "Restrict deletions" and "Block force pushes" ticked, nothing else. Create.

**Part 4: ruleset for release tags.** Coolify deploys released tags, so a released tag never moves or disappears.

1. New ruleset, New tag ruleset; name `release tags`; Active; Bypass list empty.
2. Target tags: Add target, Include by pattern, `v*-custom.*`.
3. Tick "Restrict updates", "Restrict deletions" and "Block force pushes"; leave "Restrict creations" unticked, so
   the coordinator still pushes a new tag. Create. Upstream's own tags (`v0.23.0`), which the sync pushes, do not
   match the pattern.

A wrong tag then stays; the next release takes the next number. Removing one means setting this ruleset to Disabled
for that moment, on purpose.

Settings that stay as they are: Settings, Actions, General, Workflow permissions: "Read repository contents and
packages permissions", and "Allow GitHub Actions to create and approve pull requests" off (on, it would let every
workflow's default token open and approve pull requests; the app makes it unnecessary).

## Sync records

### v0.22.0 to v0.23.0 (#25, 2026-11-29, D-018)

Upstream `v0.23.0` (`2d13bc5f`, 78 commits): goal history, portfolio performance, in-app notifications, password
recovery by email, a transfer scan on the Rules page, row-level security in PostgreSQL (opt-in, not ready), and a
speed pass over reports, imports and the database. No advisory or security note in the range. "Before you update":
admins can no longer set a password (`/api/users/{id}` gone, use `/api/admin/users/{id}`), PostgreSQL runs with JIT
off (`DB_JIT`), `plan_cache_mode=force_custom_plan` (`DB_FORCE_CUSTOM_PLANS`), pool size settings and a 503 when the
pool runs out, the manual exchange-rate refresh is an admin action, deleting a user keeps the data of workspaces
they do not own. New migrations `132` to `135` (notifications, admin access log, `asset_values.gross_amount` with a
backfill, `asset_transactions.price` precision): none touches a table or column of ours. Workflow changed:
`fast-lane.yml` (stays disabled, the table below). `docker-compose*.yml`: new environment lines and the `jit`
command on `db`, no new service; Coolify files rendered again.

The merge (`sync/v0.23.0`) conflicted in 7 files, 10 places. Each was resolved keeping both sides' intent:

| File | Upstream changed | Fork hook | Resolution |
| --- | --- | --- | --- |
| `transaction_calendar_service._count_occurrences_before` | one pass: the occurrence helper now stops at the range, not at 201 (#1904) | F-006 skip set | upstream's single pass, counting only occurrences outside the skip set |
| `transaction_service.update_transaction` | currency of every scoped row checked before any write (#1850) | F-007 `sibling_update` | the fork's per-parcel update, then upstream's check on it (a paid-ahead parcel carries no currency) |
| `report_service.get_cash_flow_report` pending loop | rows converted into the viewer's currency (`_row_primary`, #1849) | F-006 full amount in the walk | the full amount through `_row_primary`; the bars keep the P&L share |
| `recurring_transaction_service.create_recurring_transaction` | category must be the workspace's (#1890) | F-004 `check_create` | upstream's check first, then ours |
| `recurring_match_service` (3 places) | queries moved into `_placeholders_query` and a per-import pool (`load_incoming_pool`, #1920) | F-004 transfer exclusion | upstream's code; the exclusion in the three queries it now has, so imports exclude transfer schedules too (new test) |
| `dashboard_service.get_balance_history` (2 places) | accrual mode in Balance Evolution (#1930), one rate book per call (#1894) | F-006 connected placeholder rule, `scheduled_balance_moves` | upstream's accrual condition plus our placeholder rule; our scheduled moves (their rate book and accounting mode: below) |
| `tests/api_contract/cases.py` | notification path values | F-005 `nominal_date` | both |

After the merge, in their own commits on `sync/v0.23.0`:

- `update_recurring_transaction` refuses a deleted schedule again after upstream's new row lock (#1873), so an
  edit that waited on a delete cannot land on it (in the merge commit).
- Another workspace's category (#1890): F-005's change from a date refuses one, as upstream's create and update
  now do; a row F-005 writes from a legacy schedule that still carries one (recorded ahead, or rewritten by a change
  from a date) is uncategorized, as upstream's generation writes it; the successor keeps the stored category, as
  upstream's edit does. Generation checks again a category the F-004 lock re-read after upstream's lookup.
- F-003's history reads another member's rows in the viewer's currency (#1849), as upstream's estimate now does.
- Record one occurrence (F-005) bounds its amount as upstream's schema bounds a schedule's (#1873).
- F-006's scheduled moves in the chart read upstream's rate book (#1894), one lookup per currency like the rows.
- Accrual mode, dashboard chart: upstream made Balance Evolution a reporting-date view (#1930), against F-006's
  "every balance view but Cash Flow on the row's own date". Kept upstream's (option A, Matheus's
  choice, Q31, D-018); a schedule's card purchase follows the same rule in the chart. `PROJECTIONS.md` and the
  harness say so; one commit, so option B (a hook keeping the chart on cash dates) stays a revert plus a hook.
- Two new upstream tests (`test_report_income_expenses_reads.py`) count past occurrences of a rule; Q12 counts
  occurrences only after today, so they pin today before their window, as five older ones do.
- New fork tests: the import pool excludes transfer schedules; change from a date and recorded rows with a foreign
  category; the category recheck; another member's rows in the estimate; the Record bound; a card rule in the
  projection harness.
- `fork/release/test.sh` reads upstream's migration head instead of assuming `131`.

Fork patches upstream made redundant:

- F-004's transfer amount check (`_check_amount`, "A transfer's amount must be greater than zero"): upstream's
  schema now bounds every schedule's amount (#1873, 422 "amount must be greater than zero") before our check
  runs, on REST, MCP and the fork's own create paths. Retired. A transfer's `destination_amount` keeps its own
  `gt=0` and has no upper bound yet (follow-up issue).
- None other. #1930 closes upstream #1379 (accrual in Balance Evolution) on our watch list, but none of F-006's
  hooks did that; #1905 (income-expenses forecast read once per window) is speed only.

Upstream changes our features now live with: row-level security (#1881, off by default) covers every table with a
`workspace_id`, our `recurring_occurrences` and `forecast_*` tables included (`covered_tables`; the fork models are
imported). No fork test runs with it on, so turning it on is untested in the fork.
The "bill not generated" notification (#1880) also covers transfer schedules whose generation waits (a closed
account), which is what it should say.

Migration matrix on a throwaway PostgreSQL with synthetic rows (`alembic upgrade heads` with the merge; per-table
fingerprints of stock and fork rows before and after): empty database; stock `v0.22.0` (`131`); stock `v0.23.0`
(`135`); `v0.22.0-custom.3` (`131` + `f003`); `v0.22.0-custom.4` (`131` + `f004`): each ends at `135` + `f004` with
every row unchanged. `alembic downgrade fork@f003` and `upgrade heads` again: `135` + `f003`, then `135` + `f004`,
stock and `f003` rows unchanged (the `f004` tables are dropped by its downgrade, as designed).

## Migrations

Upstream keeps one numbered line in `backend/alembic/versions/` (ADR 0010; `135` at our base `v0.23.0`; the fork
root `f000` still sits on `131`). A numbered file of ours would collide with the next upstream release and force us to rewrite
applied migrations. So ours live in `backend/alembic/fork_versions/` as a second Alembic branch (label `fork`,
ids `f001`, `f002`, ...), each depending only on the upstream revision it needs. The migrate job runs
`alembic upgrade heads`. Rules:

- Never edit an applied migration, ours or upstream's. A fix is a new one.
- A fork migration only adds: new tables, nullable or defaulted columns, indexes. It never rewrites upstream data.
- Each has a tested `downgrade()`, so the previous custom image can run after a rollback (see `DEPLOY.md`).
- When upstream ships the same column or table, the retiring migration moves the data and drops ours.

## GitHub workflows in the fork (checked 2026-11-26)

| Workflow | State | Why |
| --- | --- | --- |
| `ci.yml` (CI) | active | backend shards, frontend, checks on pull requests to `main` and pushes to `main` |
| `approve-fork-runs`, `fast-lane`, `label-guard`, `pr-labels`, `stale-queue`, `downloads-badge` | disabled in the Actions settings (`gh workflow disable`) | upstream maintainer automation; files stay identical to upstream |
| `prepare-release`, `release` (Build and Push Docker Images) | disabled | upstream release and image publishing; ours is `fork-release.yml` |
| `fork-release.yml` (Fork release, ours) | runs on `v*-custom.*` tags; manual run = dry run | calls `fork/release/build.sh` and `record.py` (`DEPLOY.md`) |
| `fork-upstream-sync.yml` (Fork upstream sync) | fork workflow, active once Actions are enabled | daily upstream release check and sync proposal (#3, D-014) |

Repository variables `APPROVE_FORK_RUNS`, `FAST_LANE`, `STALE_QUEUE` are `off`. The repository is a GitHub fork, and
GitHub does not run any workflow in a fork until the owner enables them once: Actions tab, button "I understand my
workflows, go ahead and enable them". Before that click the fork had zero workflow runs (not even for the push that
merged pull request #11 into `main`).

## Contributing back

Generic fixes and features are prepared as upstream-shaped branches (no fork paths, numbered migration, all 20
locale files, an ADR where upstream would want one) and listed here. Nothing is opened on upstream without
Matheus's yes.

| Candidate | Why upstream might want it | State |
| --- | --- | --- |
| Duplicate recurring generation under concurrent workers | data integrity bug at `v0.22.0`: no lock or unique key on (schedule, date) | found 2026-11-26, fixed in the fork by F-004 (D-011, #6), not reported |
| In-app Apply of `propose_create_recurring_transaction` drops `weekend_adjustment` | preview and result differ | found 2026-11-26, not reported |
| Dashboard Income and Expenses drill-downs list projected rows of transfer-like categories | the panel disagrees with the card, which leaves them out | found 2026-11-26 (#6 review), not reported; the fork leaves out only F-004 legs |
| Per-account "include in available balance" | upstream issue #871 item 3 asks for it | F-001 |
| Remaining budget in the cash-flow projection | upstream issue #1103 asks for it | F-002 |
| Recurring transfers | upstream issue #500 | F-004 |
| Projection views disagree on the same day (F-006 fixes in `report_service`, `dashboard_service`, `transaction_calendar_service`, `cashflow_forecast_service`) | Cash Flow walk misses transfer legs and rows excluded from P&L; chart misses occurrences between today and a future month and transfer-like rules; calendar counts a materialized occurrence twice and overdue pending rows on past days, and with the reporting date basis drops rows billed after the visible month; rules on closed accounts project; predictive ignores pending and future rows | F-006, #8 |
| Scheduled refunds net against budget spending | a pending or recurring refund already nets once posted; before that the budget looks spent; projected spending floors once, so a refund larger than posted spending moves nothing when it posts | F-006 (Q9), #8 |
| Recurring occurrences dated today or earlier count before they are rows (superseded by #95, Q52: they count again, in balances from tomorrow) | a rule with automatic generation off counts its missed occurrences in month totals, budgets and the calendar (the predictive counts today's), so one paid by a hand-typed row counts twice; the card and Cash Flow already skip them | F-006 (Q12), #8 |
| Upcoming widget asks with the browser's date | wrong window near midnight in another time zone | F-006, #8 |
| Net-worth report lists accounts and assets in database order | the list reorders after an edit | F-006, #8 |
| Installment series count and total after a delete; "This and future" reprices a parcel already paid | the tooltip says "10 charges totaling 1430" for six parcels summing 860 | F-007 (Q25, Q26), #10 |
| Projection views convert foreign money at different dates (#20 fixes in `dashboard_service`, `report_service`, `transaction_calendar_service`, `budget_service`, `cashflow_forecast_service`) | future rows keep the conversion saved when they were created, past days convert at today's rate, the calendar shows a transfer schedule's stamp on both legs, an unconverted posted row reads at today's rate; with USD from 5 to 6 the card, Cash Flow and calendar differ by up to 20 on a 10 USD rule and row | D-019, #20 |
| Installment delete scope only on the Transactions page | the account page and dashboard delete one parcel with no prompt | F-007, #10 |

## Upstream work to watch

| Upstream | What | Overlaps |
| --- | --- | --- |
| PR #1375 (open) | account flag excluding mirror accounts from totals | F-001 |
| Issue #1103, PR #1737 (open) | budget linked to projected balance; expected income | F-002 |
| Issue #500 | recurring transfers | F-004 |
| Issue #587, PR #1242, PR #1284 | occurrence to transaction, business-day schedules, recurring matching | F-005 |
| Issues #530, #1343 | calendar projections, forecast performance (#1379 closed and PR #1905 merged in `v0.23.0`, see the v0.23.0 record) | F-006 |
| Issue #633 | scoped delete for synced installments | F-007 |

## Patch inventory

One row per downstream change. Add the row in the pull request that adds the change.

| Patch | Issue / PR | Upstream files touched (hook) | Depends on | Why we carry it | Remove when |
| --- | --- | --- | --- | --- | --- |
| Fork knowledge base and tools | #1 | none (`CLAUDE.md`, `docs/fork/`, `fork/` are new) | none | project process | never (fork-only) |
| Fork migration line (D-003) | #1 | `backend/alembic.ini` (one `version_locations` line); `docker-compose.yml`, `docker-compose.prod.yml` (`migrate`: `upgrade heads`); `backend/tests/test_schema_matches_migrations_postgres.py`, `backend/tests/test_agent_tool_name_lengths_postgres.py` (`upgrade heads`) | none | our migrations never collide with upstream's numbered line | we carry no fork migration, or upstream supports a second line |
| Fork locale bundles (D-004) | #1 | `frontend/src/lib/i18n.ts` (two imports, the `fork` key in the `en` and `pt-BR` resources) | none | fork strings outside upstream's 20 locale files | we carry no fork strings |
| Backend, test and frontend skeleton, local stack, E2E | #1 | none (`backend/app/fork/`, `backend/tests/fork/`, `backend/alembic/fork_versions/`, `frontend/src/fork/`, `fork/stack/`, `fork/e2e/` are new) | none | where features land, how they are exercised | never (fork-only) |
| Budget-aware Cash Flow mode | #5 | `backend/app/services/report_service.py` (`get_cash_flow_report`: `budget_forecast` argument, one block before the day walk, one at the return); `backend/app/api/reports.py` (`/cash-flow`: `budget_forecast` query, `months` up to 24 only with it, response model `CashFlowBudgetResponse \| ReportResponse`, `guard_cash_flow_request`); `backend/mcp_server/tools/reports.py` (`get_cash_flow`: one parameter); `frontend/src/pages/reports.tsx` (toggle, 24M range, query, bar series, tooltip, panel) | `budget_service.get_budget_vs_actual` semantics | upstream projections have no budget layer (upstream issue #1103) | upstream counts remaining budgets in the cash-flow projection |
| F-001 available balance setting (backend) | #4 | `models/account.py` (column line), `schemas/account.py` (field on `AccountRead`, `AccountUpdate`), `services/account_service.py` (key in `serialize_account`, connected-account allow-list, `check_available_setting` call in `update_account`), `services/cashflow_forecast_service.py` (switched-off accounts left out of the starting balance, manual rules and burn, and passed to the detector), `services/recurring_detector_service.py` (optional `exclude_account_ids` argument and one skip in the clustering loop), `app/main.py` (router include before `accounts_router`), `mcp_server/tools/accounts.py` (field in `list_accounts`), `mcp_server/tools/__init__.py` (import), `tests/api_contract/baseline.json` (one route); migration `f001` | `f000` | upstream has no way to keep reserved money out of "available" (upstream issue #871 item 3) | upstream ships an equivalent account flag: migrate `include_in_available` into it, drop `f001`'s column, remove the hooks |
| F-001 available balance setting (frontend) | #4 | `pages/dashboard.tsx` (cash accounts memo split so the predicate filters only the available list; the net-worth cash fallback sums the unfiltered list), `components/dashboard-widgets.tsx` (predicate in the existing type filter), `pages/accounts.tsx` (switch in `AccountDialog`, marker in the two row subtitles), `components/agents/proposal-card.tsx` and `lib/agent-proposals.ts` (one kind), `types/index.ts` (optional field) | backend row | same | same |
| F-004 recurring transfers and idempotent generation (backend) | #6 | (its amount check retired at `v0.23.0`: upstream's schema refuses first) `models/recurring_transaction.py` (`destination_account_id`, `destination_amount` columns; `account` relationship names its foreign key), `models/__init__.py` (fork model import), `schemas/recurring_transaction.py` (the two fields on Create, Update, Read; `destination_amount` on Create and Update typed `DestinationAmount` from `app/fork/recurring_amounts.py`, upstream's `amount` bounds (#43), one import), `services/recurring_transaction_service.py` (`create_recurring_transaction` and `update_recurring_transaction`: `check_create` (after upstream's category check) / `check_update` calls and the two fields; `get_month_summary`: transfer schedules counted apart; `generate_pending`: schedules in id order, `lock_schedule`, `recheck_category` after it, the `occurrence` hook, `record` in the two write branches), `services/dashboard_service.py` (`_get_recurring_projections`, `get_projected_transactions`: account filter `touches_accounts`, `expand_legs`, transfer flag), `services/transaction_calendar_service.py` (`_project_recurring_items`: the same three), `services/cashflow_forecast_service.py` (manual recurring loop: `predictive_view`), `services/recurring_match_service.py` (transfer schedules excluded in `_placeholders_query`, which both `find_placeholder_for_incoming` passes and the import pool read, in `load_incoming_pool`'s bills and in `find_bill_for_incoming`'s query), `services/reconciliation_service.py` (`_suggest_recurring`: transfer schedules excluded), `services/account_service.py` (`delete_account`: schedules whose destination it is), `app/main.py` (router include before `recurring_router`), `mcp_server/tools/__init__.py` (import), `mcp_server/tools/lifecycle.py` (`list_recurring_transactions`: two fields), `tests/api_contract/baseline.json` (two routes); migration `f002` | `f001` | upstream has no transfer schedule (upstream issue #500) and can generate an occurrence twice (D-011) | upstream ships recurring transfers and idempotent generation: map `destination_account_id` into theirs, drop `f002`, remove the hooks |
| F-004 recurring transfers (frontend) | #6 | `pages/recurring.tsx` (Transfer option in the type select, `TransferAccountsFields` in place of category and account when selected, currency from the source account, transfer fields in the save payload, a transfer's refusal shown in the error toast, route line and neutral amount in the list), `components/agents/proposal-card.tsx` (title, summary, apply for three kinds), `lib/agent-proposals.ts` (three kinds), `types/index.ts` (two optional fields), `components/transaction-drill-down.tsx` (projected transfer legs left out, like the posted rows), list keys with the account in `pages/dashboard.tsx`, `components/dashboard-widgets.tsx` (Upcoming) and `components/transaction-calendar-view.tsx` (both legs share schedule and date) | backend row | same | same |
| Release images and Coolify deploy files | #2 | none (`.github/workflows/fork-release.yml`, `fork/release/`, `fork/deploy/` are new); `fork/deploy/coolify/*.yml` are rendered from `docker-compose.prod.yml` | `docker-compose.prod.yml` service names and the `migrate` command | our images and rehearsed rollback (D-013) | never (fork-only); re-render after each sync (`check.sh` fails until then) |
| Update banner reads this fork's releases | #2 | `frontend/src/hooks/use-latest-release.ts` (the URL and the query key come from `frontend/src/fork/release/release-source.ts`: one import, two uses) | fork releases published as non-prereleases (`fork-release.yml`) | upstream's releases do not run on our schema, and semver sorts `v0.22.0-custom.1` below `v0.22.0`, so upstream's banner would always offer them | never while we ship our own images |
| F-006 projection consistency | #8 | `services/report_service.py` (`get_cash_flow_report`: posted query selects a P&L flag and keeps non-P&L rows for the balance walk, pending loop at full amount, transfer-like rules in the walk; `_net_worth_at` and `_get_report_assets` ordering), `services/dashboard_service.py` (`_get_recurring_projections`: `on_open_account`, occurrences dated today or earlier skipped (Q12); `get_projected_transactions`: `on_open_account`; `get_balance_history`: `scheduled_balance_moves` for the gap before a future month and inside the month, with the chart's rate book and accounting mode, connected placeholder skip), `services/transaction_calendar_service.py` (`get_transaction_calendar`: forecast rows move the balance on their own date through `calendar_row_moves`, claims through `calendar_claim_moves`, listed as invoice items; `_project_recurring_items`, `_count_occurrences_before` (upstream's single pass since `v0.23.0`): materialized occurrences and occurrences dated today or earlier skipped), `schemas/transaction_calendar.py` (`invoice_id`, `invoice_number`), `services/invoice_forecast_service.py` (`Claim.invoice_id`), `services/cashflow_forecast_service.py` (`generate_cashflow_forecast`: covered accounts, scheduled rows, materialized skip, manual rules from tomorrow, detected occurrences yield to rows, detector limited to covered accounts), `services/budget_service.py` (`get_budget_vs_actual`: scheduled credits net; projection from the unfloored posted net), `frontend/src/components/dashboard-widgets.tsx` (`UpcomingWidget`: workspace date), `frontend/src/components/transaction-calendar-view.tsx` and `frontend/src/types/index.ts` (invoice row label), `mcp_server/tools/forecast.py` (`get_cashflow_forecast` description: what it covers); fork code in `app/fork/projection_consistency.py`, `app/fork/predictive_scheduled.py` | F-001 (`counts_as_available`), #5 (budget forecast) | the views must agree on the same day (D-012) | upstream fixes the same differences: drop each hook whose harness case passes without it |
| Split-series parts never overlap | #58 | `app/services/recurring_transaction_service.py` (`update_recurring_transaction`: an edit that would run two parts of a split series at once is refused under upstream's row lock), `app/api/recurring_transactions.py` (PATCH: that refusal answers 422), `mcp_server/tools/proposals.py` (`propose_update_recurring_transaction` and `propose_cancel_recurring_transaction` deactivate: the same refusal in the preview), `frontend/src/pages/recurring.tsx` (`updateMutation` error: a 422's sentence for plain schedules too, through `refusedEditMessage`); fork code in `app/fork/recurring_part_guard.py`, `frontend/src/fork/recurring-lifecycle/refused-edit.ts` | F-005 (`predecessor_id`, change from a date) | upstream has no split series: its edit could reopen the earlier part and project the overlap twice | upstream ships split series: drop the guard and its four hooks |
| Whole-series pause, resume and end | #70 | `app/services/recurring_transaction_service.py` (`update_recurring_transaction`: right after the #58 guard, under upstream's row lock, the other parts of a split series follow the current part's pause or resume in the same commit), `mcp_server/tools/proposals.py` (`propose_update_recurring_transaction` and `propose_cancel_recurring_transaction` deactivate: `series_parts` in the preview; one import); fork code in `app/fork/recurring_series_activity.py`, `app/fork/recurring_series.py` (`end_series`, `ends_on`), `mcp_server/tools/fork_recurring_transfers.py`, `mcp_server/tools/fork_recurring_lifecycle.py` (`propose_end_recurring`), `frontend/src/fork/recurring-lifecycle/` (End dialog from the series' first start, the list row read as the series in `tabs.ts`) | #58 guard, F-005 (`predecessor_id`) | upstream has no split series: pausing its current part left the earlier part generating and projecting (D-033) | upstream ships split series: drop the hook, the import and the preview lines |
| F-006 projection consistency | #8 | `services/report_service.py` (`get_cash_flow_report`: posted query selects a P&L flag and keeps non-P&L rows for the balance walk, pending loop at full amount, transfer-like rules in the walk; `_net_worth_at` and `_get_report_assets` ordering), `services/dashboard_service.py` (`_get_recurring_projections`: `on_open_account`, occurrences dated today or earlier skipped (Q12); `get_projected_transactions`: `on_open_account`; `get_balance_history`: `scheduled_balance_moves` for the gap before a future month and inside the month, with the chart's rate book and accounting mode), `services/transaction_calendar_service.py` (`get_transaction_calendar`: forecast rows move the balance on their own date through `calendar_row_moves`, claims through `calendar_claim_moves`, listed as invoice items; `_project_recurring_items`, `_count_occurrences_before` (upstream's single pass since `v0.23.0`): materialized occurrences and occurrences dated today or earlier skipped), `schemas/transaction_calendar.py` (`invoice_id`, `invoice_number`), `services/invoice_forecast_service.py` (`Claim.invoice_id`), `services/cashflow_forecast_service.py` (`generate_cashflow_forecast`: covered accounts, scheduled rows, materialized skip, manual rules from tomorrow, detected occurrences yield to rows, detector limited to covered accounts), `services/budget_service.py` (`get_budget_vs_actual`: scheduled credits net; projection from the unfloored posted net), `frontend/src/components/dashboard-widgets.tsx` (`UpcomingWidget`: workspace date), `frontend/src/components/transaction-calendar-view.tsx` and `frontend/src/types/index.ts` (invoice row label), `mcp_server/tools/forecast.py` (`get_cashflow_forecast` description: what it covers); fork code in `app/fork/projection_consistency.py`, `app/fork/predictive_scheduled.py` | F-001 (`counts_as_available`), #5 (budget forecast) | the views must agree on the same day (D-012) | upstream fixes the same differences: drop each hook whose harness case passes without it |
| F-005 recurring lifecycle (backend) | #7 | `models/recurring_transaction.py` (`predecessor_id`, `deleted_at`, `active_before_delete` columns), `schemas/recurring_transaction.py` (`predecessor_id`, `deleted_at` on `RecurringTransactionRead`), `services/recurring_transaction_service.py` (`get_recurring_transactions`: `status` argument through `with_status`; `create_recurring_transaction`: duplicate message names a deleted twin; `update_recurring_transaction`: a deleted schedule refused, before and again under upstream's row lock; `_charged_occurrences`: deleted schedules left out; `get_month_summary`: skipped occurrences left out), `api/recurring_transactions.py` (list: `status` query), `services/dashboard_service.py` (`_materialized_recurring_occurrences`: occurrences the ledger covers added; `get_projected_transactions`: occurrences dated today or earlier left out, Q12), `services/backup_service.py` (`recurring_occurrences` backed up: import, `MODEL_SPECS`, the order lists; restore: `predecessors_first` on `recurring_transactions`), `app/main.py` (router include before `recurring_router`), `mcp_server/tools/__init__.py` (import), `mcp_server/tools/lifecycle.py` (`list_recurring_transactions`: `status` parameter, two fields), `tests/api_contract/cases.py` (`nominal_date` path value), `tests/api_contract/baseline.json` (twelve routes), `tests/test_dashboard_service.py`, `tests/test_dashboard_service_coverage.py` (five tests pin today before the month, Q12), `tests/test_report_income_expenses_reads.py` (two tests pin today before their window, Q12); migration `f003` | F-004 (`f002`, the ledger) | upstream has no skip, per-occurrence edit, change from a date, overdue list or recoverable delete (D-015) | upstream ships an equivalent lifecycle: map successors, skips and deleted schedules into it, drop `f003`, remove the hooks |
| F-005 recurring lifecycle (frontend) | #7 | `pages/recurring.tsx` (status tabs and the deleted schedules beside upstream's list, overdue section, row menu in place of the edit and delete buttons (it gets every schedule, so a split series' Occurrences act on each part, #23), "since" line under a continued series, deleted date in the status cell, the from-when check before saving an edit, upstream's permanent delete dialog removed: Delete permanently is offered from Deleted), `pages/recurring-price-history.test.tsx` (the CRUD test opens the row menu), `components/dashboard-widgets.tsx` (Upcoming: the overdue line), `components/agents/proposal-card.tsx` (title, summary, apply for nine kinds), `lib/agent-proposals.ts` (nine kinds) | backend row | same | same |
| F-003 configurable spending estimate (backend) | #9 | `services/report_service.py` (`_get_baseline_projection`: `securo_exclusion_clauses` in the sum query; `get_cash_flow_report`: `CashFlowEstimate.start`, upstream's baseline only while not layered, `budget_forecast(...)` on the budget block, `add(...)` after it, `attach(...)` at the return), `services/cashflow_forecast_service.py` (`generate_cashflow_forecast`: `user_id` argument, `PredictiveEstimate.start`, upstream's burn only while not layered, `reportable(...)` for the burn's amounts, `build(...)`, `day(...)` in the day walk, `attach(...)` at the return), `api/forecast.py` (`/cashflow`: response model union, `user_id`), `api/reports.py` (`/cash-flow`: response model `CashFlowResponseModel`, awaited `guard_cash_flow_request` with the session), `app/main.py` (router include), `models/__init__.py` (fork model import), `services/backup_service.py` (three tables: import, `MODEL_SPECS`, the order lists), `mcp_server/tools/reports.py` (`get_cash_flow`: `baseline` parameter and its refusal), `mcp_server/tools/forecast.py` (`user_id`), `mcp_server/tools/__init__.py` (import), `tests/api_contract/baseline.json` (seven routes); migration `f004` | #5 (`budget_forecast_api`, budget forecast), F-006 harness | upstream's estimate is one fixed mean that an exceptional expense distorts for months and that replaces the schedules (D-016) | upstream ships configurable estimates and exclusions: map settings and marks into them, drop `f004`, remove the hooks |
| F-003 configurable spending estimate (frontend) | #9 | `pages/reports.tsx` (gear beside "Include estimate" opening `EstimateSettingsDialog`; the two Cash Flow options combine while a method is chosen (`useEstimateCombinesWithBudgets`, one effect that turns the estimate off when the method goes back to Securo default); the combined request; `EstimatePanel` under the chart), `components/transaction-dialog.tsx` (`TransactionDialog`: `useForecastExclusion`, committed in `handleSave` and `submitInstallmentEdit` right before `onSave`, passed to `TransactionForm` as `forecastExclusion`; the "Leave out of forecasts" box under "Exclude from reports") | backend row, F-002 panel and toggle | same | same |
| F-007 installment series follow their rows (backend) | #10 | `services/transaction_service.py` (import; `update_transaction`: the three places a sibling parcel's update is read go through `sibling_update`, and new category lines skip a paid-ahead parcel through `takes_new_split`; `delete_transaction`, `bulk_delete_transactions`: `series_to_resync` before the delete, `resync_after_delete` after its commit; #44: `delete_transaction` with a scope keeps only `still_to_come` rows and refuses when none is left); `tests/test_transaction_installments.py` (#44: the scoped delete tests start their series tomorrow, and "all" keeps the posted first parcel); fork code in `app/fork/installment_lifecycle.py` | none | upstream leaves a series' stored count and total stale after a delete, and "This and future" reprices a later parcel already paid (Q25, Q26, D-017) | upstream recomputes count and total on delete and keeps posted parcels out of "This and future" |
| F-007 delete scope on the account page and dashboard (frontend) | #10, #44 | `pages/account-detail.tsx`, `pages/dashboard.tsx` (delete mutation takes a scope; `onDelete` goes through `useInstallmentDelete`; `InstallmentDeleteScopeDialog` rendered; one type import each; #44: the account page's mutation takes `deletedCount` for its toast), `pages/transactions.tsx` (#44: `submitPendingSeriesDelete` goes through `useScopeDeleteConfirm`, the scope buttons wait for its preview, `ScopeDeleteConfirmDialog` rendered, the delete mutation takes `deletedCount` for its toast, two imports); fork code in `src/fork/installments/` | upstream's `transactions.installmentScope*` strings and `isManualInstallmentSeriesRow` | only the Transactions page asked which installments to delete; the other two deleted one parcel at once (Q25) | upstream asks on every page |
| #28 recognize imported installments (backend) | #28 | `services/transaction_service.py` (import; `_is_installment`: a series id stands in for the purchase date; `_resync_installment_series_total`: a recognized series returns early), `models/__init__.py` (fork model import), `services/backup_service.py` (`recognized_installment_series` backed up: import, `MODEL_SPECS`, the order lists), `app/main.py` (router include), `mcp_server/tools/__init__.py` (import), `tests/api_contract/baseline.json` (three routes); migration `f005` | F-007 (`installment_lifecycle.series_to_resync` leaves recognized series out) | imports store no installment field and nothing reads the parcel markers (D-026) | upstream recognizes installments in imports: map recognized series into it, drop `f005`, remove the hooks |
| #28 recognize imported installments (frontend) | #28 | `pages/import.tsx` (header `action`: the Recognize installments button on the transactions tab) | none | no screen lists imported installments | as the backend row |
| One exchange-rate rule in projections (backend) | #20 | `services/dashboard_service.py` (import; `get_summary`, `get_spending_by_category`, `get_monthly_trend`: forecast rows through `forecast_row` with one rate book each; `get_balance_history`: `chart_past` for the month and the comparison month), `services/transaction_calendar_service.py` (imports; `get_transaction_calendar`: `posted_item`, `forecast_item`, `calendar_past`; `_project_recurring_items`: `rule_stamp`), `services/budget_service.py` (imports; `get_budget_vs_actual`: the two forecast-row reads through `forecast_row`), `services/report_service.py` (import; `get_income_expenses_report`: forecast rows through `forecast_row`; `get_cash_flow_report`: `dated_ahead` and `posted_flow` in the posted loop, `forecast_item` in the pending loop, `cash_flow_past` after the backward walk, `add_fx_change` after the aggregation), `services/cashflow_forecast_service.py` (manual rule loop: `predictive_rules` around F-004's `predictive_view`), `api/accounts.py` (`get_account_summary`: `opening_rate`), `mcp_server/tools/accounts.py` (`list_accounts`: `fill_balances_primary`), `app/main.py` (router include), `tests/test_category_parts_structure.py` (one whole-row entry), `tests/api_contract/baseline.json` (one route); fork code in `app/fork/fx_projection.py`, `app/fork/fx_projection_hooks.py`, `app/fork/api/fx_projection.py` | F-006 harness, F-004 (`predictive_view`, legs), upstream's rate book (#1894) | the views converted foreign money at different dates, so they disagreed on the same day (D-019) | upstream converts every projection by one rule: drop each hook whose `test_fx_reconciliation.py` case passes without it |
| One exchange-rate rule in projections (frontend) | #20 | `pages/reports.tsx` (the line under the Cash Flow chart, the tooltip row), `components/transaction-calendar-view.tsx` (the line under the calendar's chart), `pages/dashboard.tsx` (the line in the net worth tooltip); fork code in `src/fork/fx-projection/` | backend row | same | same |
| MCP delete and cancel parcels | #33 | `mcp_server/tools/__init__.py` (import), `app/main.py` (router include after `transactions_router`), `mcp_server/tools/proposals.py` (`propose_create_transaction`: `allow_duplicate` parameter, a sentence in the description, repeats listed in the preview and an exact repeat refused on apply, through `app/fork/repeat_guard.py`), `tests/api_contract/baseline.json` (three routes); fork code in `app/fork/transaction_delete*.py`, `app/fork/api/transaction_delete.py`, `mcp_server/tools/fork_transaction_delete.py` | F-007 (`installment_lifecycle.series_figures`), upstream's `delete_transaction` and `bulk_delete_transactions` | upstream's MCP cannot delete a transaction or cancel the rest of an installment purchase, and records a repeated refund twice (D-020) | upstream ships deletion with a preview over REST and MCP: drop the routes and tools, remove the import and include |
| MCP delete and cancel parcels (frontend) | #33 | `components/agents/proposal-card.tsx` (title, summary, pill, the row list and apply for two kinds), `lib/agent-proposals.ts` (two kinds); fork code in `fork/transaction-delete/` | backend row | the in-app chat has no card for the two delete tools | same; drop the two kinds and the hooks |
| In-app create refuses a repeat (backend) | #53 | `app/main.py` (router include after #33's), `tests/api_contract/baseline.json` (one route); fork code in `app/fork/api/transaction_create_checked.py` | `app/fork/repeat_guard.py` (#33), upstream's `create_transaction` route handler | upstream's in-app card writes a repeated transaction twice (D-020) | upstream ships a repeat check on create: drop the route and its include, point the card back at `transactions.create` |
| In-app create refuses a repeat (frontend) | #53 | `components/agents/proposal-card.tsx` (`useRepeatGuard` in the card; Apply passes its flag; an error it catches turns the card to "Add anyway"; `RecordedList` under the summary; the button reads "Add anyway" while flagged; `create_transaction` applies through `createChecked`; three imports); fork code in `src/fork/repeat-guard/` | backend row | upstream's card neither shows nor refuses a repeat (D-020) | with the backend row: drop the hooks, `transactions.create` again |
| One installment purchase as a series (backend) | #26 | `api/transactions.py` (`list_transactions`: an `installments_of` query parameter passed to the service as `transaction_ids`; one import), `mcp_server/tools/transactions.py` (`list_transactions`: the same parameter, its schema entry, and each row's installment fields; one import), `mcp_server/tools/__init__.py` (import); fork code in `app/fork/installment_series.py`, `mcp_server/tools/fork_installments.py` | upstream's `_get_series_transactions` and `_is_installment` (series id, or the bank's fingerprint), `create_installment_series`, `update_transaction` with `apply_to`, `post_transaction_today`; F-007 `sibling_update`; #33 `repeat_guard` | nothing lists one purchase's parcels outside the current dates, and MCP sees each parcel as a plain transaction (cannot create a series, edit with a scope or post a parcel) | upstream lists a series and ships installment tools in MCP: drop the parameter, the fields and the three tools |
| One installment purchase as a series (frontend) | #26 | `pages/transactions.tsx`, `pages/account-detail.tsx`, `pages/dashboard.tsx` (two spots), `components/mobile-transaction-row.tsx` (the n/N badge span becomes `InstallmentBadge`, which opens the list and passes the page's edit opener, gated as the row is: `canWrite` on Transactions and the phone row; one import each; dashboard adds an `openParcel` helper), `components/transaction-dialog.tsx` (an optional `onOpenParcel` prop and `InstallmentSeriesLink` under the title; one import), the three pages pass `onOpenParcel` to `TransactionDialog`; fork code in `src/fork/installment-series/` | backend row; the badge's look in each page | a parcel shows only n/N, with no way to see the other parcels of its purchase (Q42) | upstream ships a series view: put the badge spans back, drop the prop and the link |
| Pay off the remaining installments (backend) | #27 | `services/transaction_service.py` (`update_transaction`: the scoped fields go through `scoped_fields`, so an amount sent back unchanged is not sent to the other parcels, Q45); `bulk_delete_transactions`: the attachment file cleanup goes through `app/fork/deferred_files.py`, which inside a payoff keeps the files for after its commit and otherwise calls upstream's cleanup; the import of `cleanup_attachment_files` there moves into that module, `tests/test_transaction_installments.py` (`test_unchanged_anchor_amount_resyncs_when_sibling_changes` expects the other parcel's own amount, Q45), `app/main.py` (router include after #33's), `mcp_server/tools/__init__.py` (import), `tests/api_contract/baseline.json` (one route), `tests/fork/_projection_data.py` and `test_projection_reconciliation.py` (two components); fork code in `app/fork/installment_payoff*.py`, `app/fork/api/installment_payoff.py`, `mcp_server/tools/fork_installment_payoff.py` | #33 and #44 (`transaction_delete` planners, `installment_lifecycle.still_to_come`), upstream's `update_transaction` and `bulk_delete_transactions` (count and total through F-007) | paying off the rest of a purchase took two manual steps in the right order (#10 finding 5) | upstream ships a payoff: drop the route, the tool and the include |
| Pay off the remaining installments (frontend) | #27 | `components/transaction-dialog.tsx` (in the edit form footer, after "Mark as paid": `PayOffInstallmentsAction` draws a `FooterIconAction` with the `HandCoins` icon on a pending parcel still to come, and closes the edit dialog after the payoff; two imports); fork code in `src/fork/installment-payoff/` | backend row; `FooterIconAction` and the form's `isPaid` and `onCancel` | a purchase paid off early has to be done by hand, editing one parcel and deleting the rest (Q43, Q44) | upstream ships a payoff: drop the action and its imports |
| Cash Flow budget explanation in parts | #34 | `backend/app/services/budget_service.py` (`get_budget_vs_actual`, current month only: `budget_parts.posted_net` after the posted net is built, one `budget_parts.add` call in the recurring occurrences loop and one in the pending or future rows loop; nothing recorded outside the budget-aware Cash Flow); fork code `app/fork/budget_parts.py`, `budget_forecast.py` (`scheduled_parts`) | #5 (budget forecast), `get_budget_vs_actual` loop structure | the explanation shows where scheduled spending comes from (F-002 criterion 5) | upstream ships the budget-aware Cash Flow with its own explanation |
| Bank-synced rows: settled figures, past placeholders | #39 | `backend/app/providers/pluggy.py` (`parse_raw_transaction`, calling the fork), `backend/app/services/connection_service.py` (import; same-id branch of the sync: `_refresh_provider_values` skipped for a stale pending re-read of a posted row, one `take_bank_date` call before `_merge_sync_metadata`, and `keep_posted_payload` around it so a stale pending read leaves the posted payload and text), `backend/app/services/dashboard_service.py` (`get_summary` projected walk and `get_balance_history` carried forecasts: the recurring placeholder exception removed; `_accrual_straddle_adjustment`: a connected placeholder left out of the pending rows moved to their bill date, and the two `get_balance_history` skips also skip it when its bill is later), `backend/app/services/report_service.py` (`get_cash_flow_report` pending loop: the same, and one line skipping a past connected placeholder before its bar, for accrual mode's later bill date), `backend/tests/test_dashboard_service_coverage.py` (`test_summary_connected_pending_split_by_who_reported_it`: the placeholder no longer moves the projection); fork code `app/fork/bank_settle.py`, `app/fork/projection_consistency.py` (`overdue_pending`, `calendar_row_moves`), `app/fork/predictive_scheduled.py` | upstream's `_refresh_provider_values` and its same-id branch, F-006 (`overdue_pending`) | a Pluggy row posted with another amount kept its pending figures and the sync rewrote the opening balance row; a past placeholder on a connected account counted beside the bank's own row (B1 to B3) | upstream reads Pluggy payloads back and takes the bank's date, and matches bank rows to placeholders: drop each hook whose `test_bank_synced.py` case passes without it |
| Budgets page and MCP budget figures net of refunds | #38 | `frontend/src/pages/budgets.tsx` (one import; the spending query replaced by `useBudgetSpending`), `frontend/src/pages/budgets.test.tsx` (spending with every account mocked through the comparison: `history`, `mockSpending`, `failSpending`, `shownMonthCalls`), `backend/mcp_server/tools/budgets.py` (`get_budget_vs_actual`: description, the REST comparison's fields with zero kept, `projected_amount`, `percentage_used`, `remaining` as the budget less the projection, floored at 0, null with no budget or a 0 budget), `backend/app/services/report_service.py` (`get_cash_flow_report`: `user_id` to `CashFlowEstimate.start`); fork code `frontend/src/fork/budget-spending/use-budget-spending.ts`, `app/fork/discretionary_estimate_service.py` (`read_history`: rows the projection holds in their account's currency at today's rate when one is known, split rows at the user's share, settlement credits left out) | #5 (comparison semantics), F-003, #20 (D-019) | upstream's Budgets page spending ignores refunds, its MCP comparison drops zero, scheduled and remaining, and the estimate read foreign and shared rows unlike the projections (Q9, Q47, Q48, D-019) | upstream's Budgets page nets refunds and its MCP tool returns the REST comparison: drop the hook and the tool lines |
| MCP clears a recurring end date | #36 | `mcp_server/tools/proposals.py` (`propose_update_recurring_transaction`: `clear_end_date` parameter and its refusal next to `end_date`, the removal in `changes`, the current `end_date` in `target`; one import); fork code in `mcp_server/tools/fork_end_date.py` (also used by F-004's `propose_update_recurring_transfer`) | none | an omitted `end_date` means unchanged, so an assistant could not make a schedule open-ended again; the flag follows upstream's `clear_fx` | upstream's tool can remove an end date: drop the parameter, the import and the `target` line |
| MCP covers pending create, one-off transfer, `auto_generate`; REST refuses an unknown frequency | #87 | `mcp_server/tools/proposals.py` (`propose_create_transaction`: `status` and `is_paid` parameters, schema entries, a description sentence, the two values in the preview and passed to `TransactionCreate`; `propose_create_recurring_transaction`: `frequency` typed `RecurringFrequency` and refused when unknown, `auto_generate` parameter, preview field and create argument; `propose_update_recurring_transaction`: `auto_generate` parameter, change, `target` field and update argument; two imports), `schemas/recurring_transaction.py` (`RecurringTransactionCreate.frequency` typed `RecurringFrequency`, as Update already is), `mcp_server/tools/__init__.py` (import); fork code in `mcp_server/tools/fork_transfers.py`, `mcp_server/tools/fork_recurring_fields.py` (also used by F-004's transfer tools) | upstream's `create_transfer` service; #33 `repeat_guard`; F-001 available balance | upstream's MCP posted a future row (a second call made it pending), had no one-off transfer and no `auto_generate`; REST create stored any frequency and ran it monthly (D-032) | upstream ships these fields and a transfer tool: drop the parameters, the tool and the import; keep the Literal if upstream has it |
| Carried upstream commit `47a00415` (upstream #2026, test dates relative to today) | #48 | `backend/tests/test_provider_plugins.py` (`_txn`: date `app_today()` minus one day instead of 2026-11-14; `app_today` import), upstream's bytes, cherry-picked with `-x` | none | two upstream tests aged out of the 14-day complete-feed window on 2026-11-28 and failed CI's "Backend Tests" on every branch; upstream fixed them after `v0.23.0` | the next sync: the release carries the same change, so the merge takes it with no conflict; delete this row then |
| Predictive forecast: installments project only the parcels left, optional detected patterns, sources, 24 months | #84 | `services/cashflow_forecast_service.py` (`generate_cashflow_forecast`: `include_detected` and `explain` arguments, each scheduled event carries its source, `ParcelsLeft.read` before the detected loop, a pattern with no parcel left skipped, its cap and `parcels.due(...)` in the day walk, detected patterns skipped when not included, `Explanation.day(...)` in the day walk, awaited `attach(...)` at the return with the covered accounts for the overdue report), `api/forecast.py` (`/cashflow`: `include_detected` and `explain` queries, response model union, horizon up to 730), `mcp_server/tools/forecast.py` (`get_cashflow_forecast`: the two properties, horizon up to 730, description note); fork code in `app/fork/predictive_commitments.py`, `app/fork/predictive_commitments_schemas.py`, `app/fork/predictive_scheduled.py` | F-006 (`predictive_scheduled`), F-003 (response attach), #28 (`installment_markers`), #85 (`overdue_occurrences`) | upstream's detector takes a finished installment purchase for a monthly bill, and the forecast cannot tell commitments from inferences (D-029) | upstream caps installment patterns and labels inferred events: drop the hooks whose tests pass without them |
| Cash Flow summary adds up; explicit dates; overdue occurrences reported | #85 | `backend/app/services/report_service.py` (`get_cash_flow_report`: `OverduePending` beside `pending_current_delta`, one `add` where a pending row joins it, `attach_cash_flow_summary` before the budget and estimate attach steps), `backend/app/api/reports.py` (`/cash-flow`: `months` description), `backend/mcp_server/tools/reports.py` (`get_cash_flow`: description and `months` description); fork code `app/fork/cash_flow_summary.py`, `cash_flow_summary_schemas.py` (`CashFlowMeta`, `CashFlowReportResponse`, now the base of the fork Cash Flow responses and the last member of `CashFlowResponseModel`), `cash_flow_texts.py`, `overdue_occurrences.py`; strings in the fork locale bundles | F-006 (pending loop), F-005 (`recurring_lifecycle.overdue`), #5 and F-003 response types | upstream counts overdue pending rows in the Ending Balance and in no summary figure, and returns no explicit dates (D-030) | upstream shows overdue pending rows in the summary and returns ISO dates: drop the hooks and keep only what it lacks |
| Overdue unrecorded occurrences count from tomorrow; shared projected seed | #95 | `services/dashboard_service.py` (`_get_recurring_projections`: the fork F-006 skip of occurrences dated today or earlier removed, back to upstream; `get_summary`: overdue occurrences added to the balance projections, one call), `services/transaction_calendar_service.py` (`get_transaction_calendar`: the seed, row moves, recurring items and claims come from `projection_consistency.projected_seed`; `_project_recurring_items`: overdue occurrences listed with `status` "overdue" and moved tomorrow or into the seed), `services/report_service.py` (`get_cash_flow_report`: one `fork_overdue.add_occurrences` line into the seed), `services/cashflow_forecast_service.py` (manual rules read from the pointer, `occurrence_day` and `rule_event` per occurrence, materialized from the same start), `frontend/src/components/transaction-calendar-view.tsx` (`calendarItemDescription` gets the locale), `backend/tests/test_transaction_calendar_service.py` (today's occurrences listed today, balance tomorrow); fork code `app/fork/projection_consistency.py`, `cash_flow_summary.py`, `predictive_scheduled.py`, `predictive_commitments.py`, `src/fork/projection-consistency/calendar-item-description.ts` | F-006 (harness, `calendar_row_moves`), F-005 (`recurring_lifecycle.overdue`, ledger), #85 (Cash Flow figures), #84 (sources) | upstream projects an occurrence dated today or earlier on its own past date in month totals and the calendar and never in the card or Cash Flow balance; Q12 then counted it nowhere (D-034) | upstream counts an overdue occurrence once, from tomorrow, in every balance: drop the hooks |
| Dashboard control center: balances per account, bills to pay and receive, month flow, results, income by category (backend) | #98 | `app/main.py` (router include after `fork_fx_projection_router`), `mcp_server/tools/__init__.py` (import), `mcp_server/tools/reports.py` (`get_dashboard_snapshot`: `account_ids` parameter, schema entry, passed to `get_summary`), `tests/api_contract/baseline.json` (four routes); fork code in `app/fork/account_projection.py`, `upcoming_items.py`, `month_flow.py`, `category_breakdown.py`, `dashboard_views_schemas.py`, `app/fork/api/dashboard_views.py`, `mcp_server/tools/fork_dashboard.py`; the Exchange Rate Adjustment figure in `app/fork/cash_flow_summary.py` (#85's hook) | `dashboard_service` (`get_summary`'s pieces), `transaction_calendar_service.get_transaction_calendar`, F-001 available balance, F-004 legs, F-005 overdue list, #20 rate rule, #85 summary | upstream projects one balance for the whole scope, lists no bills to pay or receive with totals, and its MCP snapshot takes no account list (D-037) | upstream ships per-account projections and a payables view: drop the routes, the tools and the hooks |
| Dashboard control center widgets; Period transactions follow the collection; This month (frontend) | #98 | `frontend/src/lib/library.ts` (import; `FORK_DASHBOARD_WIDGETS` spread after `overview` in `DASHBOARD_WIDGETS`, so the default arrangement starts with them), `frontend/src/pages/dashboard.tsx` (import; six `widgetContent` entries; the projected occurrences in Period transactions skip accounts outside the active collection, and `activeAccountIds` joins that memo's dependencies; `ThisMonthButton` after the next-month button from `sm` up and at the foot of the month picker on a phone), `frontend/src/pages/dashboard.test.tsx` (the default arrangement lists the five widgets; one test for the Period transactions scope); fork code in `frontend/src/fork/dashboard-views/`, strings in the fork locale bundles | the #98 backend routes, #96 account selection | upstream's dashboard has no per-account projection, bills with totals, daily month balance or month results, and its Period transactions listed every account's projected occurrences inside a collection (D-037) | upstream ships equivalent widgets: drop the spread, the entries and the button; keep the scope fix only if upstream lacks it |
| Every N periods on recurring schedules (backend) | #88 | `models/recurring_transaction.py` (`interval` column and its check), `schemas/recurring_transaction.py` (`interval` on Create, Update with null refused, Read), `services/recurring_transaction_service.py` (`_advance_date`, `_first_occurrence_on_or_after`, `get_occurrences_in_range` take `interval`; create, update pointer (a changed interval searches from the earlier of the old pointer and tomorrow, then passes handled dates), `_SCHEDULE_FIELDS`, `_charged_occurrences`, `get_month_summary`, `generate_pending` pass it), `services/dashboard_service.py`, `services/transaction_calendar_service.py` (two calls), `services/recurring_match_service.py`, `services/cashflow_forecast_service.py` (occurrences call; cadence through `fork_interval.cadence`), `mcp_server/tools/proposals.py` (create and update recurring: field, refusal, preview, payload); migration `f006`; fork code in `app/fork/recurring_interval.py` | F-004, F-005 (`recurring_series`, `recurring_lifecycle`, `recurring_generation` step with the interval) | upstream rules run every period only (D-033, #88) | upstream ships an interval: map ours into it, drop `f006`, remove the hooks |
| Every N periods on recurring schedules (frontend) | #88 | `pages/recurring.tsx` (two imports; `repeatEvery` state, `interval` in the save payload, `IntervalField` under the frequency; list and price-history labels through `frequencyText`), `types/index.ts` (`interval` on `RecurringTransaction`), `components/agents/proposal-card.tsx` (`create_recurring_transaction`: `interval` in the apply and the summary, one import); fork code in `src/fork/recurring-interval/` | backend row | the screen has no interval (D-033, #88) | with the backend row |
| Per-view account selection kept with the layouts (D-035) | #96 | `backend/app/schemas/ui_layout.py` (optional `scope` on `LayoutItem`, `Surface` takes `account_scopes`, `LayoutsRead.account_scopes` left out when nothing is saved); `frontend/src/pages/dashboard.tsx` (Balance flow and Spending by category: `useAccountScope` in their queries, drill-downs and headers, `AccountScopeEmpty` for none); `frontend/src/pages/transactions.tsx` (list view: the saved scope in place of the active Collection while the URL carries no account filter, the list shows loading until it is known, the selector and its empty note above the filters; export refused and the chat context given an empty list when no account is chosen); fork code in `app/fork/account_scope.py`, `src/fork/account-scope/` | F-001 (`countsAsAvailable` from its helpers) | upstream has one global Collection as the only account scope (S1 to S5) | upstream ships per-widget account selection: map the saved scopes into it, remove the hooks |
| Transactions ledger (backend) | #97 | `app/main.py` (router include before `transactions_router`, so `/ledger` is not read as a transaction id), `mcp_server/tools/__init__.py` (import), `tests/api_contract/baseline.json` (one route); fork code in `app/fork/ledger*.py`, `app/fork/api/ledger.py`, `mcp_server/tools/fork_ledger.py` | #95 `projection_consistency.projected_seed`, F-005 `recurring_lifecycle`, #20 `fx_projection_hooks`, upstream's `_daily_balance_deltas_by_date`, `_balance_at`, `_read_all_in_viewer_currency` | upstream has no running balance or period statement that adds up (D-036) | upstream ships a ledger with opening and running balance: drop the route, the tool and the include |
| Transactions ledger (frontend) | #97 | `components/transactions-view-switcher.tsx` (a `ledger` mode and an optional `ledgerLabel` button), `components/transactions-page-actions.tsx` (a ledger radio item), `pages/transactions.tsx` (view mode `ledger` read through `readTransactionsView` and kept in the URL, refresh invalidates the ledger query, `<LedgerView>` rendered with the page's explicit account filter, a callback that drops it after a selector change, its filters and handlers; imports); fork code in `src/fork/ledger/` | backend row; upstream's transaction dialog, F-005 dialogs, F-007 delete scope | the list shows no balance and the calendar no rows in order (D-036) | upstream ships a ledger view: drop the mode, the radio item and the render |
| Spending provisions (`is_provision`) | #99 | `models/recurring_transaction.py` (column line), `schemas/recurring_transaction.py` (field on Create, Update with a null refusal, Read), `services/recurring_transaction_service.py` (`is_provision` and `provisions.check` in create and update, one generation filter in `generate_pending`, one import), `services/recurring_match_service.py` (two bill filters), `services/reconciliation_service.py` (one bill filter), `services/notification_service.py` (one filter in the generation-failed alert), `mcp_server/tools/proposals.py` (`is_provision` parameter, schema entry, preview field, check and argument in the recurring create and update tools; imports), `frontend/src/pages/recurring.tsx` (state, payload field, switch, badge, auto-generate hidden while on, imports), `frontend/src/types/index.ts` (optional fields), `services/dashboard_service.py` (`_get_recurring_projections` and `get_projected_transactions`: the ledger read once, a provision's rows from `provisions.dated`; one import), `services/transaction_calendar_service.py` (`_project_recurring_items`: the same, with the carry before the grid; one import), `services/cashflow_forecast_service.py` (the ledger and a provision branch in the manual rules loop; one import), `schemas/dashboard.py` and `schemas/transaction_calendar.py` (`provision_used`), `frontend/src/pages/dashboard.tsx`, `pages/account-detail.tsx`, `components/transaction-drill-down.tsx` and `components/dashboard-widgets.tsx` (the projected description through `provisionDescription`, memo dependencies, imports), `services/recurring_transaction_service.py` also `provisions.check_category` in create and update, `pages/recurring.tsx` also `notSpending`; fork code `app/fork/provisions.py`, `projection_consistency.overdue_counts` (a provision is never overdue), `recurring_lifecycle.py` (overdue filter), `recurring_series.py` (carried to a new part, checked), `discretionary_estimate_service.py`, `_views.py` and `_hooks.py` (provision categories left out of a chosen method and of the predictive default burn), `mcp_server/tools/fork_recurring_fields.py`, `frontend/src/fork/recurring-provision/`, `recurring-lifecycle/edit-scope.ts` (series field); migration `f007` | `f006` (#88); F-003; F-005 | the owner's monthly allowances counted their full amount after part was spent, and the estimate counted the category again (Q53, D-038) | upstream ships per-category envelopes that projections read: convert provisions to them with a preview, drop `f007` and the hooks |

Not patched on purpose: the Helm chart (`charts/securo`) still runs `alembic upgrade head`, which fails from the
first sync that brings an upstream migration (two heads). We deploy with Compose; a Helm deploy of the fork needs
the same change in `charts/securo/templates/backend/job-migration.yaml`.
