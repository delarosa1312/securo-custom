// #34 (F-002 criterion 5): the budget explanation of the Cash Flow splits "scheduled" into scheduled payments,
// recurring and refunds posted, on the seeded stack, through REST, MCP and the screen. Synthetic data only.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Category = {
  name: string; budget: string; posted: string; scheduled: string; scheduled_payments: string; recurring: string
  refunds_posted: string; remaining: string; forecast: string
}
type Month = Omit<Category, 'name' | 'budget' | 'posted'> & { month: string; categories: Category[] }
type Report = { summary: unknown; trend: unknown[]; budget_forecast?: { total: string; months: Month[] } }

const FOOD = 'Synthetic F-034 Food'
const TAKEAWAY = 'Synthetic F-034 Takeaway'
const cents = (value: string | number) => Math.round(Number(value) * 100)
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const monthKey = (d: Date) => iso(d).slice(0, 7)

test('#34 Cash Flow budget explanation: scheduled payments, recurring and refunds posted', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const today = new Date()
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1)
  const next = (day: number) => new Date(today.getFullYear(), today.getMonth() + 1, day)
  const thisMonth = monthKey(today)
  const nextMonth = monthKey(next(1))
  // The refund case needs a recurring occurrence later this month.
  const refundCase = monthKey(tomorrow) === thisMonth

  // Setup, idempotent: a Food budget of 600 next month with a pending order of 40 and a weekly box of 25 from
  // the 7th (four occurrences); a Takeaway budget of 250 this month with a refund of 30 posted today and a 60
  // due tomorrow.
  const accounts = await rest<{ id: string; name: string; currency: string }[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  let categories = await rest<{ id: string; name: string }[]>(token, 'GET', '/api/categories')
  if (!categories.some((c) => c.name === FOOD)) {
    for (const name of [FOOD, TAKEAWAY]) {
      await rest(token, 'POST', '/api/categories', { name, icon: 'utensils', color: '#10B981' })
    }
    categories = await rest(token, 'GET', '/api/categories')
    const food = categories.find((c) => c.name === FOOD)!.id
    const takeaway = categories.find((c) => c.name === TAKEAWAY)!.id
    await rest(token, 'POST', '/api/budgets', { category_id: food, amount: '600.00', month: iso(next(1)) })
    await rest(token, 'POST', '/api/transactions', {
      account_id: checking.id, description: 'Synthetic F-034 order', amount: '40.00', date: iso(next(10)),
      type: 'debit', category_id: food, currency: checking.currency, status: 'pending',
    })
    await rest(token, 'POST', '/api/recurring-transactions', {
      account_id: checking.id, description: 'Synthetic F-034 weekly box', amount: '25.00', currency: checking.currency,
      type: 'debit', frequency: 'weekly', start_date: iso(next(7)), end_date: iso(next(28)), day_of_month: 7,
      category_id: food, auto_generate: false,
    })
    if (refundCase) {
      await rest(token, 'POST', '/api/budgets', { category_id: takeaway, amount: '250.00', month: `${thisMonth}-01` })
      await rest(token, 'POST', '/api/transactions', {
        account_id: checking.id, description: 'Synthetic F-034 refund', amount: '30.00', date: iso(today),
        type: 'credit', category_id: takeaway, currency: checking.currency, status: 'posted',
      })
      await rest(token, 'POST', '/api/recurring-transactions', {
        account_id: checking.id, description: 'Synthetic F-034 takeaway plan', amount: '60.00',
        currency: checking.currency, type: 'debit', frequency: 'monthly', start_date: iso(tomorrow),
        end_date: iso(tomorrow), day_of_month: tomorrow.getDate(), category_id: takeaway, auto_generate: false,
      })
    }
  }

  // 1. REST: the parts, and they add up to scheduled in every category and month; no total changes.
  const report = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=6&interval=monthly&budget_forecast=true')
  saveEvidence('f034-cash-flow.rest.json', report)
  const months = report.budget_forecast!.months
  const row = (month: string, name: string) => months.find((m) => m.month === month)!.categories.find((c) => c.name === name)!
  const food = row(nextMonth, FOOD)
  expect([food.budget, food.posted, food.scheduled_payments, food.recurring, food.refunds_posted, food.scheduled, food.remaining])
    .toEqual(['600.00', '0.00', '40.00', '100.00', '0.00', '140.00', '460.00'])
  if (refundCase) {
    const takeaway = row(thisMonth, TAKEAWAY)
    expect([takeaway.posted, takeaway.scheduled_payments, takeaway.recurring, takeaway.refunds_posted, takeaway.scheduled, takeaway.remaining])
      .toEqual(['0.00', '0.00', '60.00', '-30.00', '30.00', '220.00'])
  }
  for (const month of months) {
    for (const c of month.categories) {
      expect(cents(c.scheduled_payments) + cents(c.recurring) + cents(c.refunds_posted), `${month.month} ${c.name}`)
        .toBe(cents(c.scheduled))
    }
    for (const part of ['scheduled_payments', 'recurring', 'refunds_posted'] as const) {
      expect(cents(month[part]), `${month.month} ${part}`)
        .toBe(month.categories.reduce((acc, c) => acc + cents(c[part]), 0))
    }
  }

  // 2. MCP gives the same explanation and figures as REST.
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_cash_flow', { months: 6, interval: 'monthly', budget_forecast: true })) as Report
  saveEvidence('f034-cash-flow.mcp.json', viaMcp)
  expect(viaMcp.budget_forecast).toEqual(report.budget_forecast)
  expect(viaMcp.summary).toEqual(report.summary)

  // 3. The screen: "Scheduled payments" and "Recurring" in place of "Scheduled"; "Refunds posted" only in a
  // month that has one.
  await loginInBrowser(page)
  await page.goto('/reports')
  await page.getByRole('button', { name: 'Cash Flow' }).first().click()
  await page.getByRole('button', { name: 'M', exact: true }).click()
  const toggle = page.getByTestId('cash-flow-budget-toggle').getByRole('button', { name: 'Include budgets' })
  const loaded = page.waitForResponse((r) => r.url().includes('budget_forecast=true') && r.ok())
  if ((await toggle.getAttribute('aria-pressed')) !== 'true') await toggle.click()
  await loaded
  const panel = page.getByTestId('cash-flow-budget-panel')
  await expect(panel).toBeVisible()
  const label = (key: string) => new Date(`${key}-01T00:00:00`).toLocaleDateString('en-US', { month: 'long', year: 'numeric' })
  await panel.getByRole('button', { name: new RegExp(label(nextMonth), 'i') }).click()
  const tables = panel.getByRole('table')
  await expect(tables).toHaveCount(2)
  const headers = async (index: number) => (await tables.nth(index).getByRole('columnheader').allTextContents())
  const expected = (month: string) => [
    'Category', 'Budget', 'Posted', 'Scheduled payments', 'Recurring',
    ...(months.find((m) => m.month === month)!.categories.some((c) => cents(c.refunds_posted) !== 0) ? ['Refunds posted'] : []),
    'Remaining', 'In forecast',
  ]
  expect(await headers(0)).toEqual(expected(thisMonth))
  expect(await headers(1)).toEqual(expected(nextMonth))
  if (refundCase) expect(await headers(0)).toContain('Refunds posted')
  const foodRow = tables.nth(1).getByRole('row').filter({ hasText: FOOD })
  await expect(foodRow.getByRole('cell').nth(3)).toHaveText('$40.00')
  await expect(foodRow.getByRole('cell').nth(4)).toHaveText('$100.00')
  if (refundCase) {
    const refundRow = tables.nth(0).getByRole('row').filter({ hasText: TAKEAWAY })
    await expect(refundRow.getByRole('cell').nth(4)).toHaveText('$60.00')
    await expect(refundRow.getByRole('cell').nth(5)).toHaveText('-$30.00')
  }
  await panel.scrollIntoViewIfNeeded()
  await page.waitForTimeout(500)
  await screenshot(page, 'f034-1-panel-this-month')
  await tables.nth(1).scrollIntoViewIfNeeded()
  await screenshot(page, 'f034-2-panel-next-month')
})
