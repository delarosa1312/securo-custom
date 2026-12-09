// #152: foreign income with no stored exchange rate. Dashboard, category breakdown, income/expenses and Cash Flow
// give the same total and name the currency, over REST, MCP and the screen. Synthetic data only (D-049).
import { execFileSync } from 'node:child_process'

import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Summary = { monthly_income_primary: number; unconverted_currencies: string[]; fx_fallback: boolean }
type Breakdown = { income_total: { confirmed: number }; unconverted_currencies: string[]; fx_fallback: boolean }
type Report = { trend: { date: string; breakdowns: Record<string, number> }[]; meta: { unconverted_currencies: string[]; fx_fallback: boolean } }

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/** Stored rates live on the throwaway stack's database (no REST route writes them; the values are synthetic). */
function sql(statement: string) {
  const db = execFileSync('docker', [
    'ps', '-q', '--filter', 'label=com.docker.compose.project=securo-custom-e2e',
    '--filter', 'label=com.docker.compose.service=db',
  ]).toString().trim()
  if (!db) throw new Error('the E2E stack database is not running')
  execFileSync('docker', ['exec', db, 'sh', '-c', `psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "${statement}"`])
}

test('#152 foreign income with no rate is left out of every total and named the same way', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const today = new Date()
  const month = `${iso(today).slice(0, 7)}-01`

  sql(`DELETE FROM fx_rates WHERE quote_currency = 'EUR' OR base_currency = 'EUR'`)
  const accounts = await rest<{ id: string; name: string }[]>(token, 'GET', '/api/accounts')
  let euro = accounts.find((a) => a.name === 'Synthetic Euro Income')
  if (!euro) {
    euro = await rest<{ id: string; name: string }>(token, 'POST', '/api/accounts', {
      name: 'Synthetic Euro Income', type: 'checking', balance: '0.00', balance_date: iso(new Date(today.getFullYear(), 0, 1)), currency: 'EUR',
    })
    await rest(token, 'POST', '/api/transactions', {
      account_id: euro.id, description: 'Synthetic Euro invoice', amount: '1800.00', currency: 'EUR', type: 'credit',
      date: iso(today), status: 'posted',
    })
  }

  const summary = await rest<Summary>(token, 'GET', `/api/dashboard/summary?month=${month}`)
  const breakdown = await rest<Breakdown>(token, 'GET', `/api/dashboard/categories?month=${month}`)
  const income = await rest<Report>(token, 'GET', '/api/reports/income-expenses?months=1&interval=monthly')
  const cashFlow = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=1&interval=monthly')
  saveEvidence('f152.rest.json', { summary, breakdown, income, cashFlow })

  // One total, and the euro in none of them: the euro row is named, not counted as dollars.
  // months=1 reaches back into last month: this month's point is the total the cards show.
  const incomeTotal = income.trend.find((p) => p.date === month.slice(0, 7))?.breakdowns.income
  expect(summary.unconverted_currencies).toEqual(['EUR'])
  expect(breakdown.unconverted_currencies).toEqual(['EUR'])
  expect(income.meta.unconverted_currencies).toEqual(['EUR'])
  expect(cashFlow.meta.unconverted_currencies).toEqual(['EUR'])
  expect(breakdown.fx_fallback).toBe(true)
  expect(summary.fx_fallback).toBe(true)
  expect(income.meta.fx_fallback).toBe(true)
  expect(cashFlow.meta.fx_fallback).toBe(true)
  expect(Math.round(summary.monthly_income_primary * 100)).toBe(Math.round((incomeTotal ?? NaN) * 100))
  expect(Math.round(breakdown.income_total.confirmed * 100)).toBe(Math.round((incomeTotal ?? NaN) * 100))

  // MCP answers the same.
  const mcp = await mcpClient(token)
  const mcpSummary = (await mcp.call('get_dashboard_snapshot', { month })) as Summary
  const mcpBreakdown = (await mcp.call('get_category_breakdown', { month })) as Breakdown
  const mcpIncome = (await mcp.call('get_income_expenses', { months: 1, interval: 'monthly' })) as Report
  const mcpCashFlow = (await mcp.call('get_cash_flow', { months: 1, interval: 'monthly' })) as Report
  saveEvidence('f152.mcp.json', { mcpSummary, mcpBreakdown, mcpIncome, mcpCashFlow })
  expect(mcpSummary.monthly_income_primary).toBe(summary.monthly_income_primary)
  expect(mcpSummary.unconverted_currencies).toEqual(['EUR'])
  expect(mcpBreakdown.income_total.confirmed).toBe(breakdown.income_total.confirmed)
  expect(mcpBreakdown.unconverted_currencies).toEqual(['EUR'])
  expect(mcpIncome.meta.unconverted_currencies).toEqual(['EUR'])
  expect(mcpCashFlow.meta.unconverted_currencies).toEqual(['EUR'])

  // The screen: the Dashboard income card and the Reports page show the same notice.
  await loginInBrowser(page)
  await page.goto('/')
  await expect(page.getByTestId('fork-summary-unconverted')).toContainText('EUR')
  await page.waitForLoadState('networkidle')
  await screenshot(page, 'f152-dashboard.screen')
  await page.goto('/reports')
  await page.getByRole('tab', { name: 'Cash Flow' }).or(page.getByRole('button', { name: 'Cash Flow' })).first().click()
  await expect(page.getByTestId('fork-report-unconverted')).toContainText('EUR')
  await page.waitForLoadState('networkidle')
  await screenshot(page, 'f152-cash-flow.screen')
})
