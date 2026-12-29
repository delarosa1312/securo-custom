# Projections: what each view counts (F-006, issue #8)

Securo shows a projected balance in several places. Since F-006 they agree wherever they describe the same thing:
the same accounts, the same day and the same currency give the same balance to the cent. This file is the written
comparison: what every view counts, the differences kept on purpose and why, and the tests that hold it.

## The views

| View | Screen / API | Accounts | Currency | Days |
| --- | --- | --- | --- | --- |
| Dashboard card ("projected balance") | Dashboard; `GET /api/dashboard/summary` | every open account, or the collection's | user's primary | through the end of the month |
| Dashboard chart | Dashboard; `GET /api/dashboard/balance-history` | open accounts except loans, or the collection's | user's primary | one month a day per point; the current month stops at today |
| Cash Flow report | Reports; `GET /api/reports/cash-flow`; MCP `get_cash_flow` | every open account, or the filter's | user's primary | past months walked back from today, future months walked forward |
| Calendar | Transactions calendar; `GET /api/transactions/calendar` | every open account, or the filter's | user's primary | the month's grid |
| Ledger (#97) | Transactions, "Ledger" view; `GET /api/transactions/ledger`; MCP `get_ledger` | every open account, or the selection's | user's primary | any range up to 731 days |
| Predictive forecast | MCP `get_cashflow_forecast` only (no screen) | included checking, savings and wallet accounts, plus open cards | workspace currency | today plus the horizon |
| Budgets | Budgets page (with an account collection its spending is the dashboard's spending by category); `GET /api/budgets/comparison`, `/forecast`; MCP `get_budget_vs_actual` | every account | user's primary | per month |
| Upcoming | Dashboard widget; `GET /api/dashboard/projected-transactions` | every open account | item's own, plus primary | from the workspace's today for 30 days, `to` inclusive |

## What every balance view counts the same way

Each line holds for the card, the chart, the Cash Flow report, the calendar and the predictive forecast, except
where "Kept differences" below says otherwise.

| Component | Counted |
| --- | --- |
| Posted rows | on their date, at the full amount, including transfer legs and rows excluded from P&L (they move a balance even when they stay out of income and expense bars) |
| Pending rows and future-dated posted rows (installments, rows generated ahead) | on their own date, even when a bill date or a reporting date lists them later; one dated today or earlier is not in the balance yet and counts tomorrow, the first projected day |
| An installment purchase paid off (#27) | the payment is a posted row on the day paid, at the amount paid (a discount is simply a smaller row); the parcels removed count nowhere. On a card it joins the bill open on that day, so in accrual mode it is due with that bill, even when the bill holding the earlier parcels has closed and is not due yet |
| Recurring occurrences | on their date while the rule is active, from the day after today. One dated today or earlier that is not a row yet (overdue: F-005's list, `recurring_lifecycle.overdue`) counts too (#95, Q52, superseding Q12) where the shared gate `projection_consistency.overdue_counts` lets it through (not on a bank-connected account, whose overdue pending rows also count nowhere, #39; not on a rule with no account or with an account of another workspace): it moves a balance tomorrow, the first projected day, like an overdue pending row, and counts in month totals and budgets in its due month, like a pending row dated that day; Record, Skip and Link take it out. An occurrence that already exists as a row counts once, as that row. F-005: a skipped occurrence never counts; one edited on its own counts as its row (its amount, its date); a series changed from a date on counts each part on its own dates; a deleted series counts nowhere |
| Provisions (#99, D-038) | never overdue and never a row: each occurrence counts what its month has left (`max(amount - the month's posted and pending spending in its category, 0)`, refunds net, shared once among the category's provisions), on its own day after today, or tomorrow for this month's occurrence dated today or earlier (while the month has a day left); a month that has ended counts nothing. Month totals and budgets count it on that day. One module computes it (`app/fork/provisions.py`: `load` once per view, `dated` per rule); `overdue_counts` answers False for it |
| Rules treated as transfers ("Investments", one account only) | move the balance on their date; never in income and expense bars |
| Rules on a closed account, rules in an ignored category, ignored rows | never |
| Open invoices (claims) | on the due date, all accounts only (a claim has no account until it is paid); the calendar lists each one as "Invoice <number> (expected)" (Q13; "Invoice (expected)" for an agreement period not invoiced yet) |
| Connected accounts | the provider's balance is taken as it is; a pending row dated today or earlier never counts, whether the provider's own (its figure may already hold it) or a placeholder or transfer leg generated from a schedule (#39: by then the bank's own row for it is usually in the figure, often beside it, since a bank row with another amount or wording is not matched to it); later pending rows count on their date. Trade-off: a charge the bank has not made yet by its date is not projected; the placeholder stays a pending row in Transactions for the user to delete. Budgets still count the placeholder as the month's scheduled spending, so the bank's row is not counted twice there either |
| Foreign currency | into the viewer's currency by one rule (#20, D-019, "Exchange rates" below): a day before today at that day's rate, today and every later day at today's rate |

Shared code: `dashboard_service._get_recurring_projections` (with `on_open_account`; overdue occurrences through
`projection_consistency.overdue_occurrences`, each one asking `overdue_counts`, which the calendar, the predictive
forecast and the overdue figures ask too),
`_materialized_recurring_occurrences`, `_get_forecast_transactions`, and the fork helpers in
`backend/app/fork/projection_consistency.py` (chart and calendar) and `backend/app/fork/predictive_scheduled.py`
(predictive).

## Exchange rates (#20, D-019)

One rule in every view (card, chart and its comparison month, Cash Flow, calendar, budgets, predictive forecast,
spending by category, monthly trend, the income and expenses report's forecast part, Upcoming), so a workspace with
accounts in several currencies gets the same balance for the same day everywhere:

| Item | Converted |
| --- | --- |
| A posted row | with the conversion saved with it (never rewritten to make views agree) |
| A posted row saved without a conversion (no rate then) | in the balances, the calendar and the Cash Flow, at its own date's stored rate (before: today's); see Known limits for the monthly totals |
| A balance on a day before today | each currency held that day at that day's stored rate (the last one on or before it) |
| Today's balance, and every item after today: pending rows, future-dated rows, overdue pending rows, recurring occurrences, each leg of a transfer, open invoices, and in accrual mode a card purchase billed after today (the chart and the Cash Flow) | at today's rate, from the item's own amount (a balance moves by its account's amount); a transfer between accounts in different currencies moves the total by the difference of its two amounts |
| A row after today in a currency with no rate for today (no provider configured, or a currency it lacks) | with the conversion saved with it, as upstream, never 1:1 in its place; a recurring occurrence reads as upstream (see Missing exchange rate). The line below leaves that currency out |
| Remaining budget (F-002), spending estimate (F-003) | already in the primary currency |

On screen, only when an account in another currency is in view: a line under the Cash Flow chart and the
calendar, and in the net worth tooltip on the dashboard, "USD after today at today's rate: 1 USD = R$ 6,00
(20 Nov). Past balances use each day's rate." (`GET /api/fx-rates/projection-rates`); the Cash Flow tooltip adds
"Exchange-rate change" on a day the rate moved (the `fx_change` breakdown: what the money held the day before
gained or lost, the part of the line's move no flow explains). A view with no foreign currency is unchanged,
byte for byte (the card, chart, Cash Flow, calendar, budgets, spending, trend and income and expenses report are
compared in a test).

The account page converts its opening balance (the balance the day before the window, for a calendar-month
window) at that day's rate; the assistant's `list_accounts` fills `balance_primary` as the accounts list does,
in every workspace (upstream left it empty, also with one currency).

Code: `backend/app/fork/fx_projection.py` (rates by day, the walk) and `fx_projection_hooks.py` (where the views
call it). Past days are rebuilt per currency through each view's own helpers, so each view keeps its own dates.

## Kept differences

Each one answers a different question than the other views, so making it equal would make it wrong.

- **Predictive forecast: money to pay bills.** Only accounts switched on for "Available balance" (F-001) plus card
  spending when it happens after today; no card debt already owed (a card row dated today or earlier, pending or
  posted); card refunds and card bill payments do not count, as rows or as recurring schedules (paying the bill
  would count the spending a second time, so a scheduled payment from checking to a card leaves the forecast
  unchanged); no investment or loan
  accounts and no claims, and detected patterns only from the accounts it follows; the workspace currency (it is
  a workspace figure, read over MCP); no account filter; a detected pattern counts unless a scheduled row of the
  same merchant stands for it within half a period (a one-off purchase at the same merchant can stand for it); the
  optional discretionary burn is on top (with an F-003 method chosen, that method's estimate instead of the 90-day
  burn). A transfer from an included account into a switched-off one counts as
  money leaving, whether a recurring transfer or a pending or future-dated one (Q7); a posted one is history and
  counts nothing; a standalone one between two included accounts whose legs cancel on the same day counts nothing,
  gross flows included (#84). A row it cannot convert is left out and reported, never counted 1:1. The MCP tool's description
  says so.
- **Predictive forecast: explicit commitments and inferences (#84, D-029).** A pattern detected from the parcels
  of one installment purchase (parcel fields, or a marker #28 has not recognized yet; every sampled row a parcel of
  it, in sequence) projects only the parcels left (count less the latest number dated today or earlier, pending
  ones included) and stops: a paid purchase projects nothing, a pending parcel counts once, as its row, and a bank
  purchase whose later parcels are not rows yet keeps one a month until its last. A 1/1 charge is not a parcel.
  The detector and the burn are upstream's. Detected patterns stay in by default
  (upstream); `include_detected=false` (REST query, MCP property) leaves them out and keeps rules, recurring
  transfers, pending and future-dated rows and parcel rows (a bank purchase's parcels not reported yet are
  `detected_installment`, so they leave too); their history still stays out of the burn. `explain=true`
  adds `event_sources` beside each day's `events` (schedule, transfer_schedule, installment, pending_row,
  overdue_row, overdue_schedule, future_row, detected, detected_late, detected_installment), `commitments.by_source`
  totals (the burn as `estimate`) and `commitments.overdue`: recurring occurrences dated today or earlier that are
  not rows, on the accounts it follows (the Cash Flow's helper, #85), counted tomorrow as `overdue_schedule` (#95).
  Horizon up to 730 days (24 months). Without the new parameters the response has upstream's fields; its numbers differ from upstream's only where
  an installment pattern is capped or a same-day transfer pair is netted.
- **Spending estimate history: closed accounts.** The predictive forecast's estimate reads history from every
  account not switched off, closed ones included; the Cash Flow's reads open accounts only. A closed account with
  spending in the lookback window gives the predictive estimate a higher figure than the Cash Flow's (example: 300
  of Leisure a month on checking and 600 more in October on a since-closed account, mean over six months: 400
  predictive, 300 Cash Flow). Neither is wrong: the predictive estimate follows upstream's burn, which reads all history.
- **Bill dates, Cash Flow report.** The Cash Flow report is a bill-date cash view: a row with a bill date leaves
  the balance on that date (every card purchase in accrual mode; a manual bill date in either mode), while the
  card, chart, calendar and predictive move it on its own date. Rows outside P&L (card payments, transfers) move
  on their own date in both modes.
- **Accrual mode, dashboard chart.** Since upstream `v0.23.0` (#1930) the chart follows the credit-card
  accounting mode: in accrual a row moves on its reporting date (a manual reporting date first, then a bill date,
  then its card's due date), and so does a schedule's card purchase (on the due date of the bill it falls on);
  transfers, rules treated as transfers, recurring transfers (F-004) and card bill payments stay on their own date.
  The card, calendar and predictive keep the row's own date. Cash mode, the default, is unchanged: the chart agrees
  with the card. Kept from upstream rather than overridden (D-018, Q31). Known limit: a schedule's card *debit* in a
  category treated as transfers (an investment paid by card) stays on its own date while it is scheduled, where
  upstream moves its row to the due date, so in accrual the chart moves it when the row is written.
- **Dashboard chart.** The current month stops at today; the card carries the rest of the month. The month's
  first point starts from the balance before the month, so an account's opening-balance row (source
  `opening_balance`) shows in the level, never as a day's movement. Loans stay out.
- **Budgets** count spending, not balances: posted and scheduled spending per category, scheduled refunds and
  credits netting against it (Q9), and a category's net spending never below zero.
- **Upcoming** lists recurring occurrences only (not pending rows or installments), from tomorrow. An occurrence
  dated today or earlier that is not a row is in the overdue list instead (F-005), also when a whole month is
  asked for; every balance still counts it tomorrow (#95).
- **Overdue occurrences on a card, predictive forecast.** Card spending dated today or earlier is debt already
  owed, not money due, so an overdue card occurrence stays out of the predictive forecast, as a card row dated
  today or earlier does. The other views count it tomorrow.
- **Calendar date basis.** With the "reporting" basis the calendar lists a row on its reporting date; its balance
  still moves on the row's own date, as in the other views.
- **Group splits.** Balance views move by the full amount of a row; P&L views (bars, budgets) use the user's share.
- **Missing exchange rate.** Into the viewer's currency, the card, chart, Cash Flow, calendar and budgets convert
  at 1:1 and the card flags it (`fx_fallback`); the predictive forecast leaves the row out and lists the currency.
  With no rate for today, a pending or future row keeps the conversion saved with it (#20); a recurring
  occurrence shows the schedule's saved one in the calendar and 1:1 elsewhere, as upstream.
  A row in another currency than its account's, with no stored account amount, moves its account by 0 in the
  card, chart and calendar; the Cash Flow converts it.
- **Budget limits** in another currency convert at the month's rate (the month's first day, or today for a later
  month), as upstream does: a limit is a plan for that month, not money held.

## Known limits

- **An overdue occurrence paid by a row the schedule does not know** (#95). It counts tomorrow until it is linked
  to that row or skipped (overdue list: `GET /api/recurring-transactions/overdue`, MCP `list_overdue_occurrences`),
  so a bill paid by a hand-typed row counts twice until then. This was Q12's reason to count it nowhere; Q52
  chose not to let an unpaid obligation vanish instead. The overdue list, the calendar ("overdue since"), the Cash
  Flow's Overdue Scheduled figures and the predictive events show each one with its due date, so it is found.
- **Many missed occurrences.** A schedule paused by neglect (automatic generation off, never recorded) counts
  every occurrence from its pointer; the overdue list shows at most 60 per schedule.

- **Connected accounts, past days.** A provider's balance may or may not already hold its own pending rows, and
  each view guesses that differently for days before today. Compared from tomorrow on.
- **Accrual, recurring card purchases.** The Cash Flow report places a recurring card purchase on its purchase
  date, not on the bill's due date, in accrual mode.
- **A row saved ahead keeps its saved conversion once its date arrives.** Until its date it reads at today's
  rate; from then on, the conversion saved when it was created (nothing changes a record automatically). Editing
  its currency saves a new one (upstream #1844).
- **A saved conversion that differs from its day's rate** (typed by hand, ADR 0031, or saved ahead): the Cash Flow
  bar shows the saved figure and the line moves by the day's rate; the gap is not in "Exchange-rate change".
  A future row with a typed conversion reads at today's rate until its date.
- **A row in another currency than its account's** (a USD purchase on a BRL card): every view moves the balance
  by its account amount, as saved; the bars and listed items show its own amount at today's rate after today. In
  a third currency (USD on a EUR account) the Cash Flow moves the balance by the saved conversion, not the account
  amount at today's rate. The line names account currencies only, so no line explains such a row.
- **Monthly totals and a row saved without a conversion:** the card's income and expenses, spending by category,
  budget actuals, the monthly trend and the income and expenses report read it as upstream does (its own amount,
  unconverted: 2 USD as R$ 2), while the balances, calendar and Cash Flow read it at its own date's rate.
- **Cash Flow past days, accrual mode:** a split card row with a part treated as a transfer moves whole on its
  bill date in the rebuilt past (the report's bars still split it).
- **Account page:** monthly and projected income and expenses convert at today's rate (upstream); only the
  opening balance of a calendar-month window reads at its own day's rate (by bill, today's).
- **Chart baseline band** (several comparison months): a shape of past months' daily moves, converted at today's
  rate.
- **Past rates are stored rates only** (no provider call per day); a day before the first stored rate uses the
  first one, as `_resolve_rate` does. The card for a past month converts through upstream's lookup, which may
  fetch the provider's exact rate for a day with none stored, so it can differ from the chart on such a day. A
  past day with no rate at all reads 1:1 without a flag, as upstream's chart.
- **Cost:** the rebuild reads each view's balance helpers once per currency in view (with three currencies the
  calendar runs about twice upstream's queries), never once per day.
- **Rules without an account** (legacy) count everywhere except the calendar, which lists only rules with an
  account.
- **Baseline mode** (`baseline=true` on the Cash Flow report) with the Securo default method replaces recurring
  rules with a daily mean, so rules treated as transfers do not move it. With an F-003 method chosen it keeps the
  rules and adds the estimate as spending, so every scheduled move counts as above
  (`test_discretionary_estimate_reconciliation.py`).

## Budget explanation in the Cash Flow (F-002, #34)

With "Include budgets", the Cash Flow explains each month and budgeted category as budget, posted, scheduled
payments, recurring, refunds posted (only in a month that has some), remaining and in forecast (screen, `GET
/api/reports/cash-flow?budget_forecast=true` field `budget_forecast`, MCP `get_cash_flow`). The three parts add up
to `scheduled` to the cent, which REST and MCP still return; no total changes.

- **Scheduled payments:** pending and future-dated rows of the category in the month, installments included. A
  scheduled refund nets inside it.
- **Recurring:** the month's recurring occurrences, and a pending or future-dated row a rule already generated
  (source `recurring`), since it is that rule's occurrence (Q2). A recurring refund nets inside it.
- **Refunds posted:** posted refunds above the month's spending (posted shows 0 and the refund shows here).
  Example: Restaurants posted net -30 after a refund, plus a recurring 60: posted 0, recurring 60, refunds posted
  -30, scheduled 30.
- **A month that nets below zero** is floored at zero by the budget. The difference comes off the parts holding
  scheduled credits first (scheduled payments, then recurring), then off refunds posted, so a scheduled refund
  nets only down to zero: posted 50 and a pending refund of 80 read as scheduled payments -50, not -80.
- **Known limit:** an exact group split with a negative share (one member owes more than the whole row) makes
  the budget's posted figure and the posted net it projects from differ without any refund; that difference
  shows under refunds posted, and can then be positive.
- A difference under a cent is rounding and goes to the larger part.
- **Not in any part:** card bill and loan payments, which are transfers that budgets never count.

The parts are recorded as `budget_service.get_budget_vs_actual` adds each amount to the month's projection (fork
code `app/fork/budget_parts.py`), so they follow its conversion, splits and group shares exactly. Example: Food
budget 600 in December, a pending one-off order of 40, a weekly box of 25 from the 7th: scheduled payments 40,
recurring 100, remaining 460.

## Cash Flow summary (#85, D-030)

The summary figures add up to the Ending Balance:

    Starting Balance + Projected Income - Projected Expenses + Overdue Pending Income - Overdue Pending Expenses
        + Overdue Scheduled Income - Overdue Scheduled Expenses = Ending Balance

- **Starting Balance** is the current posted balance ("Saldo Atual"), as upstream.
- **Projected Income and Expenses** are the bars after today, as upstream: future-dated only.
- **Overdue Pending Income / Expenses** (`overdueIncome`, `overdueExpenses`, shown only when not zero) are the
  pending rows dated today or earlier that the projection counts from today (they are not in the posted balance
  yet), less the share a bar after today already shows (a row reported after today is in Projected Expenses for
  the user's share). Connected accounts' pending rows are left out, as everywhere (their provider balance may hold
  them). Upstream counted them in the Ending Balance and in no figure. Example: checking 1,000.00, income rule
  2,000.00 on 12-05, pending 500.00 on 12-10, pending 30.00 dated 11-10, today 11-20: 1,000 + 2,000 - 500 - 30 =
  2,470.00. A pending transfer dated in the past is in both figures (with all accounts, 300.00 in each). The
  Composition donut splits each figure by the rows' categories.
- **Overdue Scheduled Income / Expenses** (`overdueScheduledIncome`, `overdueScheduledExpenses`, #95, shown only
  when not zero) are the recurring occurrences dated today or earlier that are not rows yet, which the projection
  counts from today's seed (in baseline mode too: money already owed, like the Overdue Pending rows), each part and each transfer leg on the accounts in view, at the report's rate. The
  Composition donut splits them by category. The issue's example: checking 1,000.00, rent 120.00 monthly on the
  10th with automatic generation off, 11-10 not recorded, today 11-20: 1,000 - 120 (Projected Expenses, 12-10) -
  120 (Overdue Scheduled Expenses) = 760.00; the line is 880.00 on 11-21.
- **With "Include budgets"** (all accounts) Budgeted Spending is one more figure in the sum; in a filtered view
  the budget is shown apart and moves no balance.
- **Where it cannot add up, by design:** a split row's bar after today counts the user's share while the balance
  moves by the whole row; future transfers, transfer-like rules, transfer schedules and rows kept out of P&L move
  the balance with no figure; some rows reported on the other side of today from their own date (a posted row dated
  before today with a later reporting date is in Projected Expenses although Starting Balance holds it; a future
  row reported after the horizon is in no figure); a future row in another currency than its account's moves the
  balance by its saved conversion while its bar uses today's rate (#20; in accrual mode also a posted foreign card
  purchase billed after today).
- **Lowest balance** (`meta.lowest_balance`) counts the overdue rows from today, so it can be below today's point
  on the chart, which is the current balance.

`meta` also carries (REST and MCP `get_cash_flow`):

- `start_date`, `forecast_start`, `end_date` (ISO): the chart's first day, the day the projection starts from
  (flows after it are projected) and its last day. `months` means one past month of actuals, the current month,
  then `months` whole calendar months: `months=1` on 2026-11-20 is 2026-10-01 to 2026-12-31.
- `overdue_occurrences`: the schedule occurrences dated today or earlier that are not rows (counted from tomorrow,
  #95; the list to record, skip or link), for the accounts in view: `count`, `outflow`, `inflow`, `transfer` (a transfer schedule with both
  accounts in view), `oldest_date`, and `unconverted_currencies` (no rate today: counted, amount left out). Null
  when there are none. The occurrences the figures count, all of them (the overdue list shows up to 60 per
  schedule, and also those on connected accounts, for the user to act on). Code: `app/fork/overdue_occurrences.py`
  over `recurring_lifecycle.overdue(limit=None)` and `overdue_counts`.

Code: `app/fork/cash_flow_summary.py`, schemas in `cash_flow_summary_schemas.py`.

## Projected seed (#95)

`projection_consistency.projected_seed(session, workspace_id, start, account_ids, primary_currency, end=...)` is the
calendar's starting point for any view that walks a projected balance by day (the ledger #97, the dashboard #98):
`balance` is the projected balance at the end of the day before `start` (current balance with pending rows, rows
between today and `start`, overdue pending rows and overdue occurrences when tomorrow is before `start`, recurring
occurrences carried, open claims with all accounts); with `end`, the moves in `[start, end)` other than posted
rows: `row_moves`, `recurring_items` and `recurring_moves`, `claims`. Days before today in several currencies are
rebuilt by the caller (`fx_projection_hooks.calendar_past`), as the calendar does. `test_projected_seed.py` holds
seed(day after) = calendar(day) for every harness component.

## Dashboard control center (#98, D-037)

Four reads for any account selection and month, REST under `/api/dashboard` and MCP with the same figures:

- **Account balances** (`account-balances`, `get_account_balances`): confirmed (at the card's cutoff) and projected
  (month end) per account, and totals by group (available, reserved, other). With no account filter the asset
  values join both totals as their own figure (`assets`), as on the card. Totals equal the dashboard card.
- **Bills to pay and receive** (`upcoming`, `get_upcoming`): each item with its date, bucket (overdue, today,
  tomorrow, next 7 days, later) and whether it counts. For the current month:

      confirmed + receivables - payables + exchange rate adjustment = projected

  with overdue occurrences counted where the shared gate counts them (#95: listed either way, `counts` false
  on a bank-connected account).
  A transfer leg is internal only when its other leg is listed too (a leg whose other leg has posted is in or
  out); two internal legs in different currencies leave their rate difference in the exchange rate adjustment.
  Known limit: a split recurring template with a part in an ignored category is listed whole.
- **Month flow** (`month-flow`, `get_month_flow`): the calendar's daily balance on movement dates, and

      opening + income - expenses + transfers in - transfers out + other movements
          + exchange rate adjustment = closing

  Other movements are rows kept out of P&L and opening balances. A transfer between two selected accounts is
  internal: listed, in neither figure, even when its legs post on different days of the month (a leg whose other
  leg falls in another month is in or out). A split row's transfer-like part is a transfer in or out. An overdue
  pending row moves the balance tomorrow, so it is an income or expense of the day after today, not of its own
  date, and so is an overdue occurrence the shared gate counts (#95; one it does not count is in no figure); a connected account's past placeholder moves nothing and is in no figure.
- **Income and expenses by category** (`categories`, `get_category_breakdown`): a category's credits net against its
  debits. Uncategorized money in and out are not netted. Known limit: rows shared with a group count whole here,
  where Spending by category counts the user's share.

The **Exchange Rate Adjustment** is the gap between a foreign row's saved conversion and its amount at today's rate
(#20). The Cash Flow summary shows it too (`fxAdjustment`, only when not zero). Code: `app/fork/account_projection.py`,
`upcoming_items.py`, `month_flow.py`, `category_breakdown.py`; tests `test_dashboard_views.py` (Scenario A) and
`test_dashboard_reconciliation.py` (every harness component, all accounts and checking, cash and accrual).

## Transactions ledger (#97, D-036)

The ledger is the calendar as a list: opening balance, every row of the range in order, the balance after each
row, and a summary that adds up. Its day-end balances are the calendar's (`projection_consistency.projected_seed`
plus the posted rows), so for the same accounts and month the last balance of each day equals the calendar's for
that day (`test_ledger.py` checks every day).

    Net = Income - Expenses + Transfers in - Transfers out + Internal + Other + Adjustment
    Opening + Net = Closing = the last row's running balance

- **Opening**: the projected balance at the end of the day before the range (the seed). Confirmed column: posted
  rows dated today or earlier only, through today or the range's end.
- **Income and Expenses** follow the refund rule (D-053): a credit in a category marked as income, or in none, is
  income; in any other category it lowers the expenses, below zero when it exceeds them. A debit is always expense.
  A split row counts each part in its category. With every account selected, a refund linked to its purchase counts
  in the purchase's period only; what its money moves outside that period shows under Other.
- **Transfers**: a leg whose other account is also selected is internal (net zero, shown only when not zero);
  otherwise in or out. Rules treated as transfers count as transfers. **Other**: rows kept out of P&L and opening
  balance rows, and split lines in an ignored category (the row moves the balance; the line is no spending).
- **Rows dated today or earlier that are not in the balance yet** (overdue pending rows, and occurrences that are
  not rows, Q52) sit on tomorrow, where they move the balance, and show their due date; when tomorrow is outside
  the range they are listed on their due date and move nothing in it ("counts from" names the day).
- **Adjustment rows**: where the rows do not add up to the calendar's day-end balance (a past day revalued at its
  own exchange rate, #20), an explicit row carries the difference, so nothing is hidden. With one currency there is
  none.
- **Filters and pages** never change a balance: each row keeps the running balance of the full selection, and the
  summary covers every row of the range.

Kept differences:

- **Per-account balances** in the summary leave out open invoices (a claim has no account until paid) and
  adjustment rows; the invoices show as their own line, with all accounts only.
- Viewing writes nothing: no generation and no rate fetch. It converts with stored rates only (`stored_rates_only`), so on a day no view or sync has stored today's rate yet it uses the closest stored one, where the calendar may fetch today's first.

Code: `app/fork/ledger.py` (rows and truth), `app/fork/ledger_calc.py` (walk, figures, filters, pages),
`app/fork/ledger_schemas.py`, `app/fork/api/ledger.py`, `mcp_server/tools/fork_ledger.py`.


## Tests

- `backend/tests/fork/test_projection_reconciliation.py`: one synthetic base plus one component at a time; every
  view read at the same seven dates, all accounts and checking only, cash and accrual mode (F-005 adds skipped,
  edited, split and deleted series; #27 adds a payoff with a discount and one on a card whose bill has closed; #95
  adds overdue occurrences skipped, recorded, linked, two months behind and in an ignored category).
  `test_provisions.py` (#99): every view at the same dates for a provision with spending, overspent, a refund,
  pending spending and switched off; its rows, the Upcoming list, the calendar items and the predictive events.
  `test_overdue_from_tomorrow.py` (#95): the issue's example in the card, its month totals, the calendar's items
  and balances (also a past month's grid), Record and Skip, the predictive events, sources and a card occurrence. `MOVES` lists what each
  component should do; `LEFT_OUT` and `CASH_FLOW_BILL_DATE` list the kept differences above. `_projection_data.py` builds the components,
  `_projection_views.py` reads the views. `test_cash_flow_summary_adds_up` checks the Cash Flow summary identity (#85) for every
  component except `SUMMARY_LEFT_OUT` (future transfers, transfer schedules, transfer-like rules, a reporting date
  after the horizon), daily, weekly and monthly, both scopes in cash mode and all accounts in accrual mode; `test_cash_flow_summary.py` covers the
  figures, dates, overdue occurrences and REST and MCP.
- Exchange rates (#20): `test_fx_reconciliation.py` (three currencies with moving rates, a cross-currency transfer
  and pending transfer, a future installment, an unstamped row: every view gives the same balance at the seven
  dates in both modes and scopes; items, bars, budgets and the `fx_change` breakdown; the account page and the
  assistant; the rates route; a single-currency workspace answers byte for byte as without the rule; no rate for
  today keeps the saved conversions; an accrual card purchase billed after today at today's rate),
  `test_fx_past_days.py` (the per-currency rebuild forced on every harness component gives the harness's
  balances), `test_fx_projection_calc.py`, the harness component `foreign_rate_moved`, and
  `frontend/src/fork/fx-projection/fx-rule.test.tsx` (the line in English and pt-BR).
- `test_discretionary_estimate_reconciliation.py`: the same harness with an F-003 method chosen (fixed, median):
  views without the estimate unchanged; with it, the Cash Flow and predictive move by exactly the estimate their
  explanation reports.
- `test_bank_synced.py` (#39): a synthetic Pluggy bank through the real provider parser and sync (no live
  provider): connected balances, pending rows, a schedule and a recurring transfer beside the bank's rows, synced
  parcels, a later sync and an idempotent one, a switched-off account, the calendar's past days, a card schedule in
  accrual mode, a stale pending read, a pending row the bank re-dates, a Mercado Pago parcel posting; the gaps found
  (B1 to B3) are fixed, each with its case.
- `test_predictive_scheduled.py` (detected pattern against a pending row, switched-off account, overdue rows, card
  spending, refunds and bill payments, detector scope), `test_projection_rate_lookups.py`,
  `test_projection_reconciliation_postgres.py` (the harness on PostgreSQL),
  `test_budget_forecast_report.py` (scheduled and recurring refunds, occurrences dated today or earlier),
  `test_budget_forecast_parts.py` (the explanation's parts, #34),
  `test_calendar_invoice_items.py` (invoice rows), `test_net_worth_order.py`,
  `frontend/src/fork/projection-consistency/upcoming-widget.test.tsx` (workspace date),
  `calendar-item-description.test.ts` (invoice row in English and pt-BR).
- `test_forecast_accounting.py` (#38): one workspace with a split purchase, a shared expense, reimbursements into the
  same and another category, refunds in the same and a later month, an over-budget category, a card purchase billed
  next month, a transfer, a category group, a recurring payment and one USD row, checked in cash and accrual mode
  against figures worked out by hand (the budget explanation, balances, the comparison API, the dashboard, MCP and
  the estimate with budgets). Built through the REST API (`_accounting_data.py`).
- `test_estimate_shares.py` (#38): the estimate's split rows at the user's share (a rule's split bill still
  recognised whole, another member's shared expense, a share of nothing, a settlement credit) and its rows ahead at
  today's rate only in their account's currency, worked out by hand.
- `test_projection_table.py` prints the full view-by-date table when `FORK_F006_TABLE` is set (diagnostic only).
