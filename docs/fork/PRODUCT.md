# Product context

## Who and why

One household moving from Meu Dinheiro Web to self-hosted Securo for data ownership, a modern interface, read and
write MCP access and extensibility. Meu Dinheiro Web is a reference for expected financial behavior, not something
to clone. The main use is forward-looking planning, not only expense history.

Questions the product must answer:

- How much money is actually available to spend, leaving reserved funds out?
- What income, expenses and obligations fall in the coming months?
- Can a purchase be afforded without compromising later obligations?
- How do changes in salary, subscriptions, financing and living costs move future balances?
- How much can realistically be accumulated over 3, 6, 12 and 24 months?

Priorities, in order of weight: financial correctness, accurate future planning, little manual upkeep, consistent
reports, ease of use, MCP access, upstream compatibility, visual consistency.

## Financial terms

| Term | Meaning here |
| --- | --- |
| Account balance | What one account holds or owes now. Connected accounts: the provider figure. Manual: the ledger sum. |
| Total balance | All open accounts of every type (cards and loans negative), plus assets where the view says so. |
| Available balance | Money that can be spent now: open checking, savings and wallet accounts that are marked as included. Reserved accounts are left out of this figure only. |
| Reserved funds | Money set aside (an emergency fund, a savings pocket). It keeps its balance, history and net worth share. |
| Net worth | Everything owned minus everything owed. The available-balance setting never changes it. |
| Posted transaction | Money that actually moved. Part of balances and history. |
| Pending transaction | An expected payment that has not happened. Part of projections, not of the current balance. |
| Recurring schedule | A rule that produces future occurrences (salary, rent, a subscription, a transfer). |
| Installment | One payment of a purchase split in parts; stored as individual future rows. |
| Internal transfer | Money moving between the household's own accounts. Never income or expense in a consolidated view; it does move each account's balance. |
| Budget | A monthly spending target per category. Used to monitor and to forecast, not as an envelope that blocks spending. |
| Remaining budget | Budget for the month minus what is already posted and what is already projected for that category, never below zero. |
| Budget-derived forecast | The remaining budget shown as expected spending in a projection. Virtual: it never becomes a ledger row. |
| Exceptional expense | A one-off (a wedding, a renovation, a costly device, a reimbursed purchase). Stays in history, can be left out of the lifestyle baseline. |
| Discretionary baseline | The estimate of ordinary variable spending used when no budget covers it. |

The "Include in available balance" setting (F-001) is per account, on by default, and exists on checking,
savings and wallet accounts only. Switched off, the account leaves exactly these figures: the dashboard's
Available balance and its chips, the card widget's "left after paying" figure, the predictive forecast, and
`GET /api/accounts/available-balance` (MCP `get_available_balance`). In the predictive forecast everything about
the account leaves: its starting balance, its scheduled flows (manual and detected recurring) and its spending
history in the discretionary burn, so the runway counts down from available money only. Money moved between an
included account and a switched-off one counts when it is scheduled: a recurring transfer (for example "move 500
to the reserve" monthly on the current account, which leaves available on its day) or a pending or future-dated
transfer; transfers already posted (history only) are ignored, as upstream ignores internal moves (Q7). A transfer
between two included accounts whose legs cancel on the same day counts nothing, neither in the balance nor in the
forecast's inflow and outflow (#84). A regular saving into a switched-off account is
a recurring transfer (F-004) from the current account to the reserve. It stays in total
balance, net worth and its cash row, the Cash Flow report, the dashboard projection, account history and every
other report. Cards, loans and investments are never available money; closed accounts never count. Example:
current account 500, cash 100, reserve 1,000 switched off, card owing 300: available 600, after paying the card
200, total balance 1,300.

The budget-aware Cash Flow mode (F-002, "Include budgets") is off by default and changes only the Cash Flow
report (screen, `GET /api/reports/cash-flow?budget_forecast=true`, MCP `get_cash_flow`). Each budgeted category's
remaining budget is spread evenly per day (this month from tomorrow, later months over all their days) and
subtracted from the projected balance with all accounts; with an account or collection filter it is shown apart
as "Unallocated Budget". It combines with "Include estimate" only once an estimate method is chosen (F-003), and
alone offers 24 months. Example: restaurant budget 250,
posted 100, pending 40 on the 25th, today the 20th of a 30-day month: 110 more spending, 11.00 a day from the 21st.
Transition from provision schedules: `docs/fork/guides/provisions-to-budgets.md`.

Spending provisions (#99, D-038). A recurring expense switched to "Provision" is a monthly allowance for its
category: it is never written as a transaction, and each month it counts only what is left after that month's
posted and pending spending in the category (refunds net, never below zero), in every projection; a chosen
spending estimate leaves the category out. Example: Leisure 300 with 120 spent counts 180 for the rest of the
month and 300 next month; with 350 spent it counts nothing. Screen: the switch in the recurring dialog and a
"Provision" badge; REST and MCP `is_provision`.

Installment purchases (F-007) use upstream's series; what already works, what the fork changed and the workarounds
are in `docs/fork/guides/installments.md`. After any delete in a series the parcels left store the highest parcel
number left as the count and their sum as the total (10 x 150 cancelled from parcel 8: 7/7, 7 charges totaling
1050); "This and future" leaves a later parcel already posted at its amount.

A recurring transfer (F-004) is a recurring schedule with a destination account: type "Transfer" in the recurring
form, `destination_account_id` on `POST` and `PATCH /api/recurring-transactions`, MCP
`propose_create_recurring_transfer` and `propose_update_recurring_transfer` (listing and cancelling are the
ordinary recurring tools). Each occurrence becomes one transfer pair, written whole or not at all and never
twice: posted on a manual account, pending on a bank-connected one, where the bank's own row is expected. It is
never income or expense: projected income and expenses, the Cash Flow report, budgets and spending leave it out,
while balances, Upcoming, the calendar and per-account views move both accounts. In the predictive forecast only
a transfer crossing the available boundary counts: into a switched-off account it leaves available money, out of
one it arrives. Both accounts must be open and in the workspace; a closed or moved account makes the occurrence
wait. Between currencies the schedule needs the amount received each time (`destination_amount`); no rate is
applied. Editing, deactivating, end dates and deleting work as for any schedule and never change transfers
already generated; a transfer whose account was closed can still be deactivated, end-dated or deleted. Known
limits: a bank or statement row for the same move is not matched to a generated leg, so it shows beside it until
the user deletes one (once its date has passed, the generated leg of a connected account no longer moves a projection, #39); the dashboard balance chart moves with transfer schedules once F-006 (#8) lands. Example:
200 from Checking (1,000) to Savings (1,000) on the 10th of every month: on the 10th
Checking 800, Savings 1,200, total balance 2,000, monthly income and expenses unchanged.

Transfers already scheduled one by one are converted only on request, one series at a time.
`GET /api/recurring-transactions/transfer-conversions` (MCP `list_transfer_conversions`) groups future transfers
with the same accounts, amounts and description whose dates follow one frequency, and changes nothing;
`POST /api/recurring-transactions/transfer-conversions/{series_id}/apply` (MCP `propose_convert_transfer_series`)
creates the recurring transfer, ending at the series' last transfer unless `open_ended` or a later `end_date` is
given, and links those transfers to it as its occurrences. No balance or forecast moves. An unknown series id
(or another workspace's) answers 404; a series whose transfers changed since the preview answers 409: preview again.

A recurring schedule can repeat every N periods (#88, 1 to 24, default 1): "Synthetic Licence" 300.00 yearly every 2
years from 2027-03-15 falls on 2027-03-15 and 2029-03-15, in generation, every projection and the predictive
forecast, and reads "Every 2 years" in the list.

Recurring lifecycle (F-005). One occurrence can be skipped (it is never recorded and leaves every projection;
undo puts it back), recorded now as scheduled, or recorded now with its own amount or date (the series keeps its
values). A change "from a date on" ends the series the day before and continues it with the new values, so
earlier months keep the old ones; pending and later rows already recorded follow the change, posted history never
does, and the confirmation lists both before anything is written. "Correct the whole series" changes it in place,
for a mistake. Ending a series on a last date cancels every occurrence after it, the values of a later change included; pausing (deactivating) a series changed from a date pauses every part, and resuming brings back each part with occurrences left (#70). Delete
moves the whole series to Deleted, where it generates, projects and matches nothing and can be restored as it
was (occurrences that fell while it was deleted are recorded as skipped); its recorded rows stay. Delete
permanently, only from Deleted, erases it with its skips and edits and keeps its rows without the link. Overdue
occurrences (dated today or earlier, never recorded) are listed with Record, Skip and Link (to a row typed by
hand); until then every projection counts them from tomorrow (#95): the calendar lists each on its due date as
"overdue since", the Cash Flow shows them as Overdue Scheduled Income and Expenses, and the predictive forecast
names the due date. Every action works for transfer schedules, both legs together (Link excepted), and has REST
routes under `/api/recurring-transactions/{id}/` (`occurrences`, `occurrences/{date}/skip|record|link`,
`change-from`, `end`, `trash`, `restore`, `purge`; `GET /api/recurring-transactions/overdue`; `?status=` on the
list) and MCP tools (`list_recurring_occurrences`, `list_overdue_occurrences`, `propose_skip_occurrence`,
`propose_record_occurrence`, `propose_link_occurrence`, `propose_change_recurring_from`,
`propose_end_recurring`, `propose_delete_recurring`, `propose_restore_recurring`). Example: rent 1,500 on the
10th; "from 1 March, 1,550": the series ends on 28 February and a new part starts on 10 March; January and
February stay 1,500 in every report and March on projects 1,550; a March rent already recorded ahead with its
own amount keeps it.
On screen: the Recurring page has Active, Inactive and Deleted tabs (Active first; a series changed from a date
shows once, under its current part), the amber overdue section above them, and a menu on each row (Edit,
Occurrences, Pause or Resume, End series..., Delete; on a deleted one Restore and Delete permanently, for
the whole series; price history stays on upstream's History button). Occurrences of a series changed from a date
list every part in date order, with a line where the values change. Saving a changed amount, account, category or rule asks "Apply the
change from when?" with what happens to rows already recorded; End and Delete offer to delete the scheduled rows
after the date, ticked and listed. The dashboard's Upcoming widget shows one line when occurrences are overdue,
linking to the section. The assistant's lifecycle proposals apply from the chat card like the others.

Configurable spending estimate (F-003). The estimate of unscheduled spending in the Cash Flow report ("Include
estimate", `baseline=true`) and the predictive forecast's discretionary burn can use, per workspace, the mean,
median or trimmed mean of the monthly totals of the last 1 to 24 complete months (6 by default), a fixed monthly
amount, or the remaining budgets only; "Securo default" keeps upstream's calculation and is the default. With a
method chosen, "Include estimate" keeps the schedules and adds the estimate as spending on top (the layer rule
below), and can be combined with "Include budgets". The history leaves out what a schedule already projects,
transactions marked "Leave out of forecasts", excluded categories and, with budgets in the view, budgeted
categories; refunds net per category and month, never below zero; the current month gets the monthly amount
minus what was already spent. Nothing marks, moves or recategorizes a transaction, and no report of the past
changes. Settings: gear beside "Include estimate", `GET` and `PUT /api/forecast/settings`, MCP
`get_forecast_settings` and `propose_update_forecast_settings`; marks: the transaction dialog,
`/api/forecast/exclusions/transactions/{id}`, MCP `propose_exclude_transaction_from_forecast`; the explanation:
the panel under the Cash Flow chart, `GET /api/forecast/discretionary-estimate`, MCP `get_discretionary_estimate`.
Guide with worked examples: `docs/fork/guides/discretionary-estimate.md`. Example: Living around 1,200 a month
and one 5,200 catering in August: the mean says 2,080 a month, the median 1,225, the mean with the catering
marked 1,213.33.

Three layers a projection may combine, each at most once per unit of spending:

1. Scheduled: pending rows, future-dated rows, installments, recurring occurrences.
2. Budget-derived: remaining budget of budgeted categories.
3. Historical: the discretionary baseline, only for spending that layers 1 and 2 do not cover.

## Requirements

Feature specifications live in the GitHub issues. The backlog:

| Id | Feature | Priority | Phase |
| --- | --- | --- | --- |
| F-001 | Independent available-balance setting per account | High | 1 |
| F-002 | Budget-aware cash-flow forecasting | Critical | 1 |
| F-003 | Configurable discretionary spending predictions | Medium | 3 |
| F-004 | Native recurring transfers | High | 2 |
| F-005 | Recurring transaction lifecycle (one occurrence, from a date, skip, restore) | High | 2 |
| F-006 | Projection consistency across dashboard, reports, upcoming and calendar | High | 2 |
| F-007 | Installment and pending payment lifecycle (investigation first) | Medium | 3 |

Every feature: REST and MCP access, English and pt-BR, upstream defaults preserved, synthetic fixtures only.

## Existing data

Production holds migrated accounts, balances, history, categories, groups, payees, rules, pending rows,
installments, transfers and native recurring schedules. Some individual future rows legitimately remain
(installments, transfers, one-time obligations). Recurring "provision" expenses for household and leisure spending
are a workaround for the missing budget-aware forecast.

No feature removes provisions, alters records or repeats the migration by itself. Where a feature replaces a
workaround, it ships a transition guide with a preview and the user applies it.

## Non-goals

- A new finance application, a redesign, or a rewrite of the reporting engine.
- Strict envelope budgeting.
- Opaque predictions: a forecast must be explainable line by line.
- Automatic conversion or deletion of production records.
- Changes to the migration tool (`securo-migration` is a separate project).
- Personal accounts, categories or amounts hardcoded anywhere.

## Categories and tags (#122, D-043)

Merging category A into B moves A's transactions, split lines, budgets, recurring schedules, provisions, rules and
forecast exclusion to B and hides A (archived, never deleted unless asked). A provision never moves into a transfer
or ignored category. Tags are hashtags in a transaction's notes; `Tags (Meu Dinheiro): ["trip 2025"]` lines left by
the import become `#trip-2025` after a preview, with the original notes kept. REST: `/api/categories/usage-overview`,
`/merge-preview`, `/merge`, `/api/tags`, `/api/tags/migrate-imported`. MCP: `list_category_usage`,
`propose_merge_categories`, `propose_update_category`, `list_tags`, `propose_migrate_imported_tags`.
