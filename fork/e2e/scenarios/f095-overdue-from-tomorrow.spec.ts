// #95 (Q52, D-034): a recurring occurrence dated today or earlier that is not a row counts once, from tomorrow, in
// every projection, with its due date shown; Skip takes it out. Calendar, Cash Flow, dashboard card, predictive,
// REST, MCP and screen at 1440 and 390 wide. Synthetic data only, on an account of its own named per run, so other
// specs' data never moves its numbers (the predictive forecast is a workspace figure: only its own events are read).
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot, stack } from '../lib/stack'

type Breakdown = { key: string; value: number }
type Report = {
  summary: { breakdowns: Breakdown[] }
  trend: { date: string; value: number }[]
  meta: { forecast_start: string; end_date: string; currency: string; overdue_occurrences: { count: number } | null }
}
type Account = { id: string; name: string; currency: string }
type Recurring = { id: string }
type CalendarItem = { description: string; source: string | null; status?: string | null; recurring_id?: string | null }
type Calendar = { days: { date: string; ending_balance: number; projected_expense: number; items: CalendarItem[] }[] }
type Summary = { projected_balance_primary: number }
type Forecast = { daily_trajectory: { date: string; events: string[]; event_sources?: string[] }[] }
type Overdue = { recurring_id: string; nominal_date: string }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const cents = (value: number | string) => Math.round(Number(value) * 100)
const figures = (r: Report) => Object.fromEntries(r.summary.breakdowns.map((b) => [b.key, cents(b.value)]))
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n)
const monthStart = (d: Date) => iso(new Date(d.getFullYear(), d.getMonth(), 1))
const monthEnd = (d: Date) => iso(new Date(d.getFullYear(), d.getMonth() + 1, 0))

async function settle(page: Page) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500) // chart animation
}

test('#95 overdue occurrence counts from tomorrow everywhere; Skip takes it out', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  // The app's today (workspace timezone), not the runner's clock.
  const probe = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=1&interval=monthly')
  const [y, m, d] = probe.meta.forecast_start.split('-').map(Number)
  const today = new Date(y, m - 1, d)
  const tomorrow = addDays(today, 1)
  // About ten days ago, on a day every month has, so the monthly dates need no clamping.
  let due = addDays(today, -10)
  while (due.getDate() > 28) due = addDays(due, -1)
  const RUN = `${probe.meta.forecast_start} ${Date.now()}`
  const ACCOUNT = `Synthetic F-095 Checking ${RUN}`
  const RENT = `Synthetic F-095 rent ${RUN}`

  // Setup: 1,000.00 opening; rent 120.00 monthly on the due day, automatic generation off, never recorded.
  const account = await rest<Account>(token, 'POST', '/api/accounts', {
    name: ACCOUNT, type: 'checking', balance: '1000.00', balance_date: iso(addDays(due, -5)), currency: 'USD',
  })
  const rent = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    account_id: account.id, description: RENT, amount: '120.00', currency: account.currency, type: 'debit',
    frequency: 'monthly', start_date: iso(due), day_of_month: due.getDate(), auto_generate: false,
  })
  const q = `&account_ids=${account.id}`

  // The Cash Flow horizon (months=1) ends at the end of next month; count the rent's later dates inside it.
  const horizonEnd = new Date(today.getFullYear(), today.getMonth() + 2, 0)
  const later: Date[] = []
  for (let k = 1; k <= 3; k++) {
    const next = new Date(due.getFullYear(), due.getMonth() + k, due.getDate())
    if (next > today && next <= horizonEnd) later.push(next)
  }

  // 1. The overdue list has it; the calendar lists it on its due date, marked overdue, and moves tomorrow.
  const overdue = await rest<Overdue[]>(token, 'GET', '/api/recurring-transactions/overdue')
  expect(overdue.filter((o) => o.recurring_id === rent.id).map((o) => o.nominal_date)).toEqual([iso(due)])
  const calendar = async (on: Date) =>
    rest<Calendar>(token, 'GET', `/api/transactions/calendar?month=${monthStart(on)}${q}`)
  const dayOf = (c: Calendar, on: Date) => c.days.find((x) => x.date === iso(on))!
  const dueMonth = await calendar(due)
  const tomorrowMonth = await calendar(tomorrow)
  saveEvidence('f095-calendar.rest.json', { dueMonth, tomorrowMonth })
  const dueDay = dayOf(dueMonth, due)
  expect(dueDay.items.filter((i) => i.description === RENT).map((i) => i.status)).toEqual(['overdue'])
  expect(cents(dueDay.ending_balance)).toBe(100000)
  expect(cents(dayOf(await calendar(today), today).ending_balance)).toBe(100000)
  expect(cents(dayOf(tomorrowMonth, tomorrow).ending_balance)).toBe(88000)

  // 2. Cash Flow (this account): the line drops by 120.00 tomorrow; the parts add up with Overdue Scheduled Expenses.
  const report = await rest<Report>(token, 'GET', `/api/reports/cash-flow?months=1&interval=daily${q}`)
  saveEvidence('f095-cash-flow.rest.json', report)
  const f = figures(report)
  expect(f).toEqual({
    startingBalance: 100000, projectedIncome: 0, projectedExpenses: 12000 * later.length,
    overdueScheduledExpenses: 12000, endingBalance: 100000 - 12000 * (1 + later.length),
  })
  const point = (on: Date) => cents(report.trend.find((p) => p.date === iso(on))!.value)
  expect([point(today), point(tomorrow)]).toEqual([100000, 88000])
  expect(report.meta.overdue_occurrences!.count).toBe(1)

  // 3. Dashboard card (this account): this month's projected balance holds it once.
  const thisMonthLater = later.filter((x) => x.getMonth() === today.getMonth()).length
  const summary = await rest<Summary>(token, 'GET', `/api/dashboard/summary?month=${monthStart(today)}${q}`)
  expect(cents(summary.projected_balance_primary)).toBe(100000 - 12000 * (1 + thisMonthLater))

  // 4. Predictive (workspace): the rent counts tomorrow, named with its due date, source overdue_schedule.
  const forecast = await rest<Forecast>(
    token, 'GET', '/api/forecast/cashflow?horizon_days=45&include_discretionary=false&explain=true',
  )
  const rentEvents = forecast.daily_trajectory.flatMap((p) =>
    p.events.map((e, i) => ({ date: p.date, event: e, source: p.event_sources?.[i] })).filter((x) => x.event.includes(RENT)))
  saveEvidence('f095-predictive.rest.json', rentEvents)
  expect(rentEvents[0]).toEqual({
    date: iso(tomorrow), event: `-120.00 ${RENT} (overdue since ${iso(due)})`, source: 'overdue_schedule',
  })
  expect(rentEvents.slice(1).every((x) => x.source === 'schedule' && x.date > iso(tomorrow))).toBe(true)

  // 5. MCP answers what REST answers (all accounts: get_cash_flow has no account filter).
  const all = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=1&interval=monthly')
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_cash_flow', { months: 1, interval: 'monthly' })) as Report
  saveEvidence('f095-all.mcp.json', viaMcp)
  expect(viaMcp.summary).toEqual(all.summary)
  expect(figures(all).overdueScheduledExpenses).toBeGreaterThanOrEqual(12000)
  const mcpForecast = (await mcp.call('get_cashflow_forecast', {
    horizon_days: 45, include_discretionary: false, explain: true,
  })) as Forecast
  expect(mcpForecast.daily_trajectory).toEqual(forecast.daily_trajectory)

  // 6. Screens, desktop then phone: the calendar's day panel on the due date, and the Cash Flow summary.
  await loginInBrowser(page)
  for (const [width, height, label] of [[1440, 900, 'desktop'], [390, 844, 'phone']] as const) {
    await page.setViewportSize({ width, height })
    await page.goto(
      `/transactions?view=calendar&account_id=${account.id}&from=${monthStart(due)}&to=${monthEnd(due)}&day=${iso(due)}`,
    )
    await expect(page.getByText(`${RENT} (overdue since`).filter({ visible: true }).first()).toBeVisible()
    await settle(page)
    await screenshot(page, `95-1-calendar-${label}`)

    await page.goto('/reports')
    const shown = page.waitForResponse((r) => r.url().includes('/api/reports/cash-flow') && r.ok())
    await page.getByRole('button', { name: 'Cash Flow' }).first().click()
    const onScreen = (await (await shown).json()) as Report
    expect(figures(onScreen).overdueScheduledExpenses).toBeGreaterThanOrEqual(12000)
    await expect(page.getByText('Overdue Scheduled Expenses', { exact: true }).filter({ visible: true }).first()).toBeVisible()
    await settle(page)
    await screenshot(page, `95-2-cash-flow-${label}`)
  }

  // 7. Skip takes it out of every view: back to 1,000.00 tomorrow, no overdue figure for this account.
  const skip = await fetch(`${stack.backend}/api/recurring-transactions/${rent.id}/occurrences/${iso(due)}/skip`, {
    method: 'POST', headers: { Authorization: `Bearer ${token}` },
  })
  expect(skip.status).toBe(204)
  const skipped = await rest<Report>(token, 'GET', `/api/reports/cash-flow?months=1&interval=daily${q}`)
  saveEvidence('f095-cash-flow-skipped.rest.json', skipped)
  expect(figures(skipped).overdueScheduledExpenses).toBeUndefined()
  expect(cents(skipped.trend.find((p) => p.date === iso(tomorrow))!.value)).toBe(100000)
  expect(cents(dayOf(await calendar(tomorrow), tomorrow).ending_balance)).toBe(100000)
  expect(dayOf(await calendar(due), due).items.filter((i) => i.description === RENT)).toEqual([])
})
