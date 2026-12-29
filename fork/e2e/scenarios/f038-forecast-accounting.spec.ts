// #38 (F1, F2): with every account, the Budgets page shows a category's spending net of refunds, as the budget
// comparison projects it; MCP's budget comparison gives the same figures and its remaining is the budget less that
// projection. The donut on the dashboard is unchanged (gross spending). Synthetic data only; its own category,
// named after this month, so the spec relies on no other spec and can run again on the same stack.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Comparison = { category_id: string; category_name: string; budget_amount: string | null; actual_amount: string; projected_amount: string }
type McpItem = { category_name: string; budget_amount: number | null; actual_amount: number; projected_amount: number; percentage_used: number | null; remaining: number | null }
type Slice = { category_id: string | null; projected_total: number }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const cents = (value: string | number) => Math.round(Number(value) * 100)
const digits = (text: string | null) => (text ?? '').replace(/\D/g, '')

test('#38 Budgets page and MCP spending net of refunds', async ({ page }) => {
  test.setTimeout(120_000)
  const token = await restToken()
  const today = new Date()
  const month = `${iso(today).slice(0, 7)}-01`
  const DINING = `Synthetic F-038 Dining ${month.slice(0, 7)}`

  // Setup, once per month: a budget of 200.00, a 100.00 dinner and a 30.00 refund of it, both posted today.
  const accounts = await rest<{ id: string; name: string; currency: string }[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  let categories = await rest<{ id: string; name: string }[]>(token, 'GET', '/api/categories')
  if (!categories.some((c) => c.name === DINING)) {
    await rest(token, 'POST', '/api/categories', { name: DINING, icon: 'utensils', color: '#F59E0B' })
    categories = await rest(token, 'GET', '/api/categories')
    const dining = categories.find((c) => c.name === DINING)!.id
    await rest(token, 'POST', '/api/budgets', { category_id: dining, amount: '200.00', month })
    for (const [description, amount, type] of [['Synthetic F-038 dinner', '100.00', 'debit'], ['Synthetic F-038 refund', '30.00', 'credit']]) {
      await rest(token, 'POST', '/api/transactions', {
        account_id: checking.id, description, amount, date: iso(today), type, category_id: dining,
        currency: checking.currency, status: 'posted',
      })
    }
  }
  const dining = categories.find((c) => c.name === DINING)!.id

  // 1. REST: the comparison projects 70.00 (100.00 less the 30.00 refund); and so does the donut (upstream nets refunds since v0.28.0, D-053).
  const comparison = await rest<Comparison[]>(token, 'GET', `/api/budgets/comparison?month=${month}`)
  saveEvidence('f038-comparison.rest.json', comparison)
  const row = comparison.find((c) => c.category_id === dining)!
  expect([cents(row.budget_amount!), cents(row.actual_amount), cents(row.projected_amount)]).toEqual([20000, 7000, 7000])
  const donut = await rest<Slice[]>(token, 'GET', `/api/dashboard/spending-by-category?month=${month}`)
  expect(cents(donut.find((s) => s.category_id === dining)!.projected_total)).toBe(7000)

  // 2. MCP: the same figures, percentage used 35, remaining 130.00 (the budget less the projection).
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_budget_vs_actual', { month })) as { items: McpItem[] }
  saveEvidence('f038-comparison.mcp.json', viaMcp)
  const item = viaMcp.items.find((i) => i.category_name === DINING)!
  expect([item.budget_amount, item.actual_amount, item.projected_amount, item.percentage_used, item.remaining])
    .toEqual([200, 70, 70, 35, 130])

  // 3. Screen: the Budgets page, every account, shows 70.00 spent for the category, not the gross 100.00.
  await loginInBrowser(page)
  // /budgets also loads six earlier months for its history bars: wait for this month's.
  const loaded = page.waitForResponse((r) => r.url().includes(`/api/budgets/comparison?month=${month}`) && r.ok())
  await page.goto('/budgets')
  await loaded
  const card = page.getByText(DINING, { exact: true }).first()
    .locator('xpath=ancestor::*[.//span[contains(@class,"tabular-nums")]][1]')
  await expect(card).toBeVisible()
  const figuresOf = async () => (await card.locator('span.tabular-nums').allTextContents()).map(digits)
  await expect.poll(figuresOf).toContain('7000')
  const figures = await figuresOf()
  expect(figures).not.toContain('10000')
  await screenshot(page, 'f038-budgets.screen')
})
