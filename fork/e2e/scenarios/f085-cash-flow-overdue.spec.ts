// #85: the Cash Flow summary adds up when a pending row is overdue ("Overdue Pending Expenses" card), the
// response carries ISO dates and the overdue schedule occurrences, counted from tomorrow since #95 ("Overdue
// Scheduled Expenses"). Screen, REST and MCP. Synthetic data only; its own account, so other specs' data does not move its numbers.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Breakdown = { key: string; value: number }
type Report = {
  summary: { breakdowns: Breakdown[] }
  trend: { date: string }[]
  meta: {
    start_date: string; forecast_start: string; end_date: string; currency: string
    overdue_occurrences: { count: number; outflow: string; inflow: string; transfer: string; oldest_date: string } | null
  }
}
type Account = { id: string; name: string; currency: string }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const cents = (value: number | string) => Math.round(Number(value) * 100)
const figures = (r: Report) => Object.fromEntries(r.summary.breakdowns.map((b) => [b.key, cents(b.value)]))
const addsUp = (f: Record<string, number>) =>
  f.startingBalance + f.projectedIncome - f.projectedExpenses + (f.overdueIncome ?? 0) - (f.overdueExpenses ?? 0)
  + (f.overdueScheduledIncome ?? 0) - (f.overdueScheduledExpenses ?? 0)

test('#85 Cash Flow: overdue pending figure, explicit dates, overdue occurrences', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  // The app's today (workspace timezone), not the runner's clock.
  const probe = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=1&interval=monthly')
  const [y, m, d] = probe.meta.forecast_start.split('-').map(Number)
  const today = new Date(y, m - 1, d)
  // One account per day, so a stack kept from an earlier day never mixes dates.
  const ACCOUNT = `Synthetic F-085 Checking ${probe.meta.forecast_start}`
  const daysAgo = (n: number) => new Date(today.getFullYear(), today.getMonth(), today.getDate() - n)
  const nextMonth = (day: number) => new Date(today.getFullYear(), today.getMonth() + 1, day)

  // Setup, idempotent: 1,000.00 opening, income rule 2,000.00 next month on the 5th, pending 500.00 next month
  // on the 10th, pending 30.00 dated ten days ago, and a 120.00 rule due four days ago that is not a row.
  let account = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === ACCOUNT)
  if (!account) {
    account = await rest<Account>(token, 'POST', '/api/accounts', {
      name: ACCOUNT, type: 'checking', balance: '1000.00', currency: 'USD',
    })
    const row = (description: string, amount: string, date: Date) => rest(token, 'POST', '/api/transactions', {
      account_id: account!.id, description, amount, date: iso(date), type: 'debit', currency: account!.currency,
      status: 'pending',
    })
    await row('Synthetic F-085 overdue bill', '30.00', daysAgo(10))
    await row('Synthetic F-085 future bill', '500.00', nextMonth(10))
    const rule = (description: string, amount: string, type: string, start: Date) =>
      rest(token, 'POST', '/api/recurring-transactions', {
        account_id: account!.id, description, amount, currency: account!.currency, type, frequency: 'monthly',
        start_date: iso(start), end_date: iso(start), day_of_month: start.getDate(), auto_generate: false,
      })
    await rule('Synthetic F-085 salary', '2000.00', 'credit', nextMonth(5))
    await rule('Synthetic F-085 rent', '120.00', 'debit', daysAgo(4))
  }

  // 1. REST, this account only, every interval: the parts add up; the dates and the overdue occurrence are there.
  const end = new Date(today.getFullYear(), today.getMonth() + 2, 0)
  for (const interval of ['daily', 'weekly', 'monthly']) {
    const query = `/api/reports/cash-flow?months=1&interval=${interval}&account_ids=${account.id}`
    const viaRest = await rest<Report>(token, 'GET', query)
    saveEvidence(`f085-${interval}.rest.json`, viaRest)
    expect(addsUp(figures(viaRest)), interval).toBe(figures(viaRest).endingBalance)
    expect(figures(viaRest), interval).toEqual({
      startingBalance: 100000, projectedIncome: 200000, projectedExpenses: 50000, overdueExpenses: 3000,
      overdueScheduledExpenses: 12000, endingBalance: 235000,
    })
    expect(viaRest.summary.breakdowns.map((b) => b.key)).toEqual([
      'startingBalance', 'projectedIncome', 'projectedExpenses', 'overdueExpenses', 'overdueScheduledExpenses',
      'endingBalance',
    ])
    expect([viaRest.meta.start_date, viaRest.meta.forecast_start, viaRest.meta.end_date]).toEqual([
      iso(new Date(today.getFullYear(), today.getMonth() - 1, 1)), iso(today), iso(end),
    ])
    expect(viaRest.meta.overdue_occurrences).toEqual({
      count: 1, outflow: '120.00', inflow: '0', transfer: '0', oldest_date: iso(daysAgo(4)), unconverted_currencies: [],
    })
  }

  // 2. MCP (all accounts: it has no account filter) answers what REST answers. Other specs' transfers and
  // splits may break the identity there by design, so only the overdue figure and occurrence are checked.
  const all = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=1&interval=monthly')
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_cash_flow', { months: 1, interval: 'monthly' })) as Report
  saveEvidence('f085-all.rest.json', all)
  saveEvidence('f085-all.mcp.json', viaMcp)
  expect(viaMcp.summary).toEqual(all.summary)
  expect(viaMcp.meta).toEqual(all.meta)
  expect(figures(all).overdueExpenses).toBeGreaterThanOrEqual(3000)
  expect(all.meta.overdue_occurrences!.count).toBeGreaterThanOrEqual(1)

  // 3. The screen shows the card with the figure the screen's own request returned.
  await loginInBrowser(page)
  await page.goto('/reports')
  const screenResponse = page.waitForResponse((r) => r.url().includes('/api/reports/cash-flow') && r.ok())
  await page.getByRole('button', { name: 'Cash Flow' }).first().click()
  const viaScreen = (await (await screenResponse).json()) as Report
  saveEvidence('f085-screen.json', viaScreen)
  const overdue = viaScreen.summary.breakdowns.find((b) => b.key === 'overdueExpenses')!
  expect(cents(overdue.value)).toBeGreaterThanOrEqual(3000)
  const card = page.getByText('Overdue Pending Expenses', { exact: true }).first()
  await expect(card).toBeVisible()
  const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: viaScreen.meta.currency }).format(overdue.value)
  await expect(card.locator('xpath=../..')).toContainText(money)
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500)
  await screenshot(page, 'f085-1-summary-cards')
})
