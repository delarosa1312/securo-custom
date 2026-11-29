// #20: one exchange-rate rule in every projection, on the seeded stack with a second currency whose rate moves
// after the items were saved. REST, MCP and the screen. Synthetic data only (docs/fork/PROJECTIONS.md, D-019).
import { execFileSync } from 'node:child_process'

import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Point = { date: string; value: number; breakdowns: Record<string, number> }
type Report = { trend: Point[] }
type Summary = { projected_balance_primary: number | null; projected_expenses_primary: number; monthly_expenses_primary: number }
type History = { current: { balance: number | null }[] }
type Calendar = { days: { date: string; ending_balance: number; items: { description: string; amount_primary: number }[] }[] }
type Rates = { date: string; primary_currency: string; rates: { currency: string; rate: number }[] }

const cents = (value: number | string | null | undefined) => Math.round(Number(value) * 100)
const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n)
const monthEnd = (d: Date, ahead = 0) => new Date(d.getFullYear(), d.getMonth() + ahead + 1, 0)
const monthStart = (d: Date) => iso(new Date(d.getFullYear(), d.getMonth(), 1))

/** Stored rates on the throwaway stack's database (no REST route writes them; the values are synthetic). */
function sql(statement: string) {
  const db = execFileSync('docker', [
    'ps', '-q', '--filter', 'label=com.docker.compose.project=securo-custom-e2e',
    '--filter', 'label=com.docker.compose.service=db',
  ]).toString().trim()
  if (!db) throw new Error('the E2E stack database is not running')
  execFileSync('docker', ['exec', db, 'sh', '-c', `psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "${statement}"`])
}

async function settle(page: Page) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500)
}

test('#20 one exchange-rate rule: every view agrees after the euro moves, the rule is on screen', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const today = new Date()
  const opened = addDays(today, -40)

  // 1 EUR = 1.25 USD when everything is saved; 2.00 USD from today, after it is saved.
  sql(`DELETE FROM fx_rates WHERE base_currency = 'USD' AND quote_currency = 'EUR'`)
  for (const day of [opened, today]) {
    sql(`INSERT INTO fx_rates (id, base_currency, quote_currency, date, rate, source, created_at) VALUES (gen_random_uuid(), 'USD', 'EUR', '${iso(day)}', 0.80, 'e2e', now())`)
  }
  // Rerunnable on one seeded stack: the euro account and its items are made once.
  const pendingDay = addDays(today, 5)
  const before = await rest<{ id: string; name: string }[]>(token, 'GET', '/api/accounts')
  let euro = before.find((a) => a.name === 'Synthetic Euro')
  if (!euro) {
    euro = await rest<{ id: string; name: string }>(token, 'POST', '/api/accounts', {
      name: 'Synthetic Euro', type: 'checking', balance: '100.00', balance_date: iso(opened), currency: 'EUR',
    })
    await rest(token, 'POST', '/api/transactions', {
      account_id: euro.id, description: 'Synthetic Euro hotel', amount: '10.00', currency: 'EUR', type: 'debit',
      date: iso(pendingDay), status: 'pending',
    })
    const ruleDay = addDays(today, 7)
    await rest(token, 'POST', '/api/recurring-transactions', {
      description: 'Synthetic Euro rent', amount: '20.00', currency: 'EUR', type: 'debit', frequency: 'monthly',
      day_of_month: ruleDay.getDate(), start_date: iso(ruleDay), account_id: euro.id, auto_generate: false,
    })
  }
  sql(`UPDATE fx_rates SET rate = 0.50 WHERE base_currency = 'USD' AND quote_currency = 'EUR' AND date = '${iso(today)}'`)

  const rates = await rest<Rates>(token, 'GET', '/api/fx-rates/projection-rates')
  saveEvidence('f020-rates.rest.json', rates)
  expect(rates.rates).toEqual([{ currency: 'EUR', rate: 2 }])

  // 1. REST: the same day gives the same balance in every view, all accounts and the euro account only.
  for (const [scope, q] of Object.entries({ all: '', euro: `&account_ids=${euro.id}` })) {
    const end0 = monthEnd(today)
    const end1 = monthEnd(today, 1)
    const cashFlow = await rest<Report>(token, 'GET', `/api/reports/cash-flow?months=2&interval=daily${q}`)
    const summary = await rest<Summary>(token, 'GET', `/api/dashboard/summary?month=${monthStart(today)}${q}`)
    const cal0 = await rest<Calendar>(token, 'GET', `/api/transactions/calendar?month=${monthStart(end0)}${q}`)
    const cal1 = await rest<Calendar>(token, 'GET', `/api/transactions/calendar?month=${monthStart(end1)}${q}`)
    const chart1 = await rest<History>(token, 'GET', `/api/dashboard/balance-history?month=${monthStart(end1)}${q}`)
    const point = (d: Date) => cashFlow.trend.find((p) => p.date === iso(d))
    const day = (c: Calendar, d: Date) => c.days.find((x) => x.date === iso(d))?.ending_balance
    const thisMonthEnd = {
      card: cents(summary.projected_balance_primary), cashFlow: cents(point(end0)?.value), calendar: cents(day(cal0, end0)),
    }
    const nextMonthEnd = {
      cashFlow: cents(point(end1)?.value), calendar: cents(day(cal1, end1)), chart: cents(chart1.current[end1.getDate() - 1].balance),
    }
    saveEvidence(`f020-${scope}.rest.json`, { thisMonthEnd, nextMonthEnd })
    saveEvidence(`f020-${scope}-cash-flow.rest.json`, cashFlow)
    expect(new Set(Object.values(thisMonthEnd)).size, JSON.stringify(thisMonthEnd)).toBe(1)
    expect(new Set(Object.values(nextMonthEnd)).size, JSON.stringify(nextMonthEnd)).toBe(1)

    // The 100 EUR held since the day it opened: 125 USD yesterday, 200 USD today, the move shown as its own row.
    const yesterday = point(addDays(today, -1))!
    const now = point(today)!
    expect(now.breakdowns.fx_change).toBe(75)
    if (scope === 'euro') {
      expect(cents(yesterday.value)).toBe(12500)
      expect(cents(now.value)).toBe(20000)
      // Future euro items at today's rate, not the 1.25 they were saved at.
      expect(point(pendingDay)!.breakdowns.outflow).toBe(20)
      expect(cal0.days.concat(cal1.days).flatMap((d) => d.items)
        .filter((i) => i.description === 'Synthetic Euro rent').map((i) => i.amount_primary)).toContain(40)
    }
  }

  // A view without the euro account has no rule to show.
  const accounts = await rest<{ id: string; name: string }[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const checkingOnly = await rest<Rates>(token, 'GET', `/api/fx-rates/projection-rates?account_ids=${checking.id}`)
  expect(checkingOnly.rates).toEqual([])
  const checkingFlow = await rest<Report>(token, 'GET', `/api/reports/cash-flow?months=1&interval=daily&account_ids=${checking.id}`)
  expect(checkingFlow.trend.some((p) => 'fx_change' in p.breakdowns)).toBe(false)

  // 2. MCP: the same Cash Flow; the account list converts the euro account at today's rate.
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_cash_flow', { months: 2, interval: 'daily' })) as Report
  const viaRest = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=2&interval=daily')
  expect(viaMcp.trend).toEqual(viaRest.trend)
  const listed = (await mcp.call('list_accounts')) as { items: { name: string; balance_primary: number | null }[] }
  saveEvidence('f020-accounts.mcp.json', listed)
  expect(listed.items.find((a) => a.name === 'Synthetic Euro')?.balance_primary).toBe(200)

  // 3. The screen: the line under the Cash Flow chart and the calendar, the net worth tooltip, the tooltip row.
  const ruleText = "EUR after today at today's rate: 1 EUR = $2.00"
  await loginInBrowser(page)
  await page.goto('/reports')
  await page.getByRole('button', { name: 'Cash Flow' }).first().click()
  await settle(page)
  const line = page.getByTestId('fx-rule-line')
  await expect(line).toContainText(ruleText)
  await expect(line).toContainText("Past balances use each day's rate.")
  await screenshot(page, 'f020-1-cash-flow-line')

  // This month's point holds today's move: 100 EUR from 1.25 to 2.00 USD.
  const todayLabel = page.locator('svg text', { hasText: 'Today' }).first()
  const todayMark = await todayLabel.boundingBox({ timeout: 10_000 })
  const plot = await page.locator('svg', { has: page.locator('text', { hasText: 'Today' }) }).first().boundingBox({ timeout: 10_000 })
  await page.mouse.move(todayMark!.x + todayMark!.width + 3, plot!.y + plot!.height / 2)
  const row = page.getByTestId('fx-change-row')
  await expect(row).toContainText('Exchange-rate change')
  await expect(row).toContainText('75.00')
  await screenshot(page, 'f020-2-cash-flow-tooltip')

  await page.goto('/?view=calendar')
  await settle(page)
  const calendarLine = page.getByTestId('fx-rule-line').filter({ hasText: ruleText })
  await calendarLine.scrollIntoViewIfNeeded()
  await expect(calendarLine).toBeVisible()
  await screenshot(page, 'f020-3-calendar-line')

  await page.evaluate(() => window.scrollTo(0, 0))
  await page.locator('p', { hasText: 'Net Worth' }).getByRole('button').first().hover()
  await expect(page.locator('[data-slot="tooltip-content"], [role="tooltip"]').getByTestId('fx-rule-line').first())
    .toContainText(ruleText)
  await screenshot(page, 'f020-4-net-worth-tooltip')
})
