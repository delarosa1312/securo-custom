# How Securo estimates ordinary spending

Two places in Securo guess the spending nobody scheduled: groceries, fuel, a dinner out. This guide says how
each one does it today (upstream's calculation, still the default), what the fork lets you change (issue #9,
F-003), and how to read the result. All numbers are synthetic.

## Where an estimate is used

| Where | What turns it on | Upstream's calculation (method "Securo default") |
| --- | --- | --- |
| Cash Flow report | "Include estimate" on the Cash Flow tab; `GET /api/reports/cash-flow?baseline=true`; MCP `get_cash_flow` with `baseline` | The average per day of all posted income and all posted spending over the history, up to 12 months (less when the workspace is younger). It **replaces** the recurring rules: future days get that average income and that average spending instead of the schedules. |
| Predictive forecast | `include_discretionary_burn` (on by default) on MCP `get_cashflow_forecast` and `GET /api/forecast/cashflow` | Posted spending of the last 90 days divided by 90, every day of the horizon, **on top** of the schedules. It leaves out rows of active recurring rules, merchants the recurring detector schedules, unlinked payments of a manual rule, and accounts switched off for "Available balance". |

The dashboard's "typical spending" band is a different thing (a median of past months' changes, for the chart's
shading) and is not touched.

The weak spot in both: one wedding catering of 5,200 in August raises the Cash Flow's daily average for a year
and the predictive burn for 90 days, as if it happened every month.

## What you can change

Settings are per workspace: Cash Flow, gear beside "Include estimate"; `GET` and `PUT /api/forecast/settings`;
MCP `get_forecast_settings` and `propose_update_forecast_settings`. Nothing here changes a transaction, its
category, a schedule, a budget or any report of the past.

### Method

| Method | Monthly amount |
| --- | --- |
| Securo default | upstream's calculation above, unchanged (the default) |
| Mean | the average of the monthly totals in the period |
| Median | the middle monthly total (the average of the two middle ones for an even count) |
| Trimmed mean | the average without the highest and the lowest 20% of months (one month each way out of 6) |
| Fixed amount | an amount you type, per month, in a currency you pick |
| Budgets only | no estimate from history: the remaining budgets are the spending (as "Include budgets", F-002) |

With any method other than Securo default, "Include estimate" follows the layer rule instead of replacing the
schedules:

1. **Scheduled** spending (pending rows, installments, recurring occurrences) counts as it does without the
   estimate.
2. **Budgets**: with "Include budgets" on, or with "Budgets only", each budgeted category's remaining budget counts.
3. **Estimate**: the method's amount, added as spending only, for what the first two do not cover.

So, with a method chosen, the two Cash Flow options can be on together. Income is never estimated: only scheduled
income counts.

### Period

The last N complete months, 1 to 24, 6 by default. The current month is never part of the history (it is not
over). A workspace with less history uses the months it has, from its first spending.

### What is left out of the history

Each line of spending in a past month is counted once, in the first of these that fits:

| Left out because | Why |
| --- | --- |
| It belongs to a schedule: a row of an active recurring rule or of an earlier part of one (a rule changed "from a date" keeps its old rows), a payment typed by hand with the name and (within a small margin) the amount of an active rule, or a parcel of an installment series that still has parcels to come | the schedule already projects it, so counting its history too would count it twice |
| You marked the transaction "Leave out of forecasts" | an exceptional expense: a wedding, a renovation, a reimbursed purchase |
| Its category is in the excluded categories | a kind of spending that does not repeat (for example "Travel") |
| Its category has a budget, and budgets are in the view | the budget layer covers it |

Transfers, rows excluded from reports and ignored categories never count, as in every report. The predictive
forecast also keeps its own exclusions (merchants the detector schedules, accounts switched off).

A rule that was deleted and replaced by a new one is not an earlier part: its old rows are left out only when
their name and amount match the new rule. Otherwise mark them or exclude their category.

Marking a transaction: the transaction dialog's "Leave out of forecasts" box (saved when the dialog's save is
sent, after the installment question when there is one); `PUT` and `DELETE
/api/forecast/exclusions/transactions/{id}`; MCP `propose_exclude_transaction_from_forecast`. The mark also
applies to the Securo default method, which then averages without that row: the Cash Flow and predictive
responses then carry `discretionary_estimate`, and only while a marked row or an excluded category falls in the
period that method reads.

### Refunds

A refund (a credit in a spending category) nets against spending of the same category in the same month. A
category's month never goes below zero, and a credit with no category nets against nothing. Example: Living 1,200
spent and a 300 return in Living in June: June counts 900. A 300 return in a month with no Living spending counts
0, not minus 300.

### The current month

The estimate is a monthly amount. For the current month, what you have already spent in the counted categories
comes off it, and the rest is spread from tomorrow to the month's end:

    rest of this month = monthly amount - spent so far this month - already in the projection, never below zero

"Already in the projection" is spending of the counted kind that the Cash Flow shows on its own date: a pending
row, a row dated after today, or a credit card purchase billed in a later month (accrual mode). It comes off the
month it falls in, so the same purchase is not counted once as itself and again as estimate. Example: Living 900
spent and a pending Living row of 200 on 18 November: the rest of November is 1,225 - 900 - 200 = 125.

The amount covers every category that is not excluded, not one envelope. Any one-off row in those categories uses
it up: with a fixed 300, 120 of Leisure spent and a 300 tax payment pending on 28 November, the rest of November is
0, not 180. Recurring rules, and parcels of an installment series that still has parcels to come as rows, never use it up
(they are schedules); other parcels (a bank's, a series recognized from an import, a finished one) do. To keep the estimate to
the spending it should cover, exclude the other categories in Estimate settings (for `fixed` that only sets what
uses it up, since history is not read) or mark a row "Leave out of forecasts". Example: fixed 300, Taxes excluded,
120 of Leisure spent, 300 of tax due: 180 plus the 300 payment are projected. A recurring "provision" rule for the
same spending counts on top of the estimate: pause it once a method covers that spending.

A row already in the projection in another currency comes off at today's rate, as the Cash Flow shows it (there, a row in
a currency other than its account's, or one with no rate known today, keeps the conversion saved with it). A row you
split with others counts at your share, as on the Budgets page: your half of a 100 dinner is 50, both in the history
and in what comes off a month as already in the projection, while the balance still moves by the whole 100 your
account pays. A bill a schedule projects is still recognised by its whole amount when you split it.

Later months get the whole amount, less what is already in the projection for them, spread evenly over their days (to the cent: the first days take the extra cent).
A horizon that ends inside a month gets that month's share for its days.

## Worked example

Today is 20 November. Living spending per month: May 1,180, June 1,240, July 1,210, August 1,200, September
1,150, October 1,300. On 14 August: a wedding catering of 5,200 in "Events". Rent 1,500 from a recurring rule.
November so far: Living 900.

| Month | Spending | Rent (scheduled) | Catering | Counted |
| --- | --- | --- | --- | --- |
| May to July, September, October | Living + rent | 1,500 left out | | Living only |
| August | 1,200 + 1,500 + 5,200 | 1,500 left out | 5,200 counted | 6,400 |

| Method | Monthly amount | Rest of November (10 days) | December |
| --- | --- | --- | --- |
| Mean | (1,180 + 1,240 + 1,210 + 6,400 + 1,150 + 1,300) / 6 = 2,080.00 | 1,180.00, 118.00 a day | 2,080.00 |
| Median | the two middle months (1,210 + 1,240) / 2 = 1,225.00 | 325.00, 32.50 a day | 1,225.00 |
| Trimmed mean | without 1,150 and 6,400: 1,232.50 | 332.50, 33.25 a day | 1,232.50 |
| Mean, catering marked | 7,280 / 6 = 1,213.33 | 313.33, 31.33 or 31.34 a day | 1,213.33 |
| Median, catering marked | (1,200 + 1,210) / 2 = 1,205.00 | 305.00, 30.50 a day | 1,205.00 |

Rent keeps counting 1,500 on the 5th of each month from its rule, once.

## Reading the result

With "Include estimate" on, a panel under the Cash Flow chart shows the method, the period, the monthly amount and
a table of the history months (spending, scheduled, left out, refunds, counted), with the largest expenses of the
period and a link to the settings. The settings dialog previews every change before it is saved: method, period,
amount, categories and the marks in its list of largest expenses.

With an account filter, the history methods read only those accounts. A fixed amount cannot be split between
accounts, so under a filter it is shown in the panel ("placement": "apart") and not subtracted from the chart.

The same data: `GET /api/forecast/discretionary-estimate` (`view=cash_flow` or `predictive`; `method`,
`lookback_months`, `fixed_amount`, `fixed_currency`, `excluded_category_ids` (or `no_excluded_categories`),
`leave_out` and `put_back` preview other settings without saving) and MCP
`get_discretionary_estimate`. The Cash Flow and predictive responses carry it as `discretionary_estimate` only
when the fork changed the number; otherwise they are upstream's responses unchanged.
