// #172 (D-053): a refund lowers its category's spending on every screen, and a payment detected from an import starts
// paused, moves no forecast, and counts once it is resumed. Synthetic data only.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Category = { id: string; name: string; is_income: boolean }
type Summary = { monthly_income_primary: number; monthly_expenses_primary: number }
type Line = { name: string | null; confirmed: number }
type Breakdown = { income: Line[]; expenses: Line[]; income_total: { confirmed: number }; expenses_total: { confirmed: number } }
type Schedule = { id: string; description: string; is_active: boolean; source: string; next_occurrence: string }
type Report = { summary: { breakdowns: { key: string; value: number }[] } }

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const cents = (n: number) => Math.round(n * 100)

test('#172 a refund lowers spending in the card, the breakdown and MCP, and the income mark switches it', async ({ page }) => {
  const token = await restToken()
  const NAME = 'Synthetic F-172 Travel'
  const month = `${iso(new Date()).slice(0, 7)}-01`
  const checking = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === 'Synthetic Checking')!
  const figures = async () => ({
    card: await rest<Summary>(token, 'GET', `/api/dashboard/summary?month=${month}`),
    split: await rest<Breakdown>(token, 'GET', `/api/dashboard/categories?month=${month}`),
  })
  const before = await figures()
  const category = await rest<Category>(token, 'POST', '/api/categories', { name: NAME, icon: 'circle', color: '#0EA5E9' })
  await rest(token, 'POST', '/api/transactions', {
    account_id: checking.id, category_id: category.id, description: 'Synthetic F-172 refund', amount: '123.47',
    date: iso(new Date()), type: 'credit', currency: checking.currency, status: 'posted',
  })

  const refunded = await figures()
  saveEvidence('f172-01-refund.json', { before, refunded })
  expect(cents(refunded.card.monthly_income_primary)).toBe(cents(before.card.monthly_income_primary))
  expect(cents(refunded.card.monthly_expenses_primary)).toBe(cents(before.card.monthly_expenses_primary) - 12347)
  expect(refunded.split.expenses.find((l) => l.name === NAME)?.confirmed).toBe(-123.47)
  expect(cents(refunded.split.expenses_total.confirmed)).toBe(cents(refunded.card.monthly_expenses_primary))
  expect(cents(refunded.split.income_total.confirmed)).toBe(cents(refunded.card.monthly_income_primary))
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_category_breakdown', { month })) as Breakdown
  expect(viaMcp.expenses_total.confirmed).toBe(refunded.split.expenses_total.confirmed)

  // The review: the income mark is on the category, and turning it on moves the same money to income.
  await loginInBrowser(page)
  await page.goto('/categories')
  await page.locator('div', { has: page.getByText(NAME, { exact: true }) }).filter({ has: page.getByRole('button') }).last().getByTitle('Edit').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('When on, credits in this category are income.')).toBeVisible()
  await screenshot(page, 'f172-01-income-mark')
  await rest(token, 'PATCH', `/api/categories/${category.id}`, { is_income: true })
  const marked = await figures()
  saveEvidence('f172-02-marked.json', marked)
  expect(cents(marked.card.monthly_income_primary)).toBe(cents(before.card.monthly_income_primary) + 12347)
  expect(cents(marked.card.monthly_expenses_primary)).toBe(cents(before.card.monthly_expenses_primary))
})

test('#172 a payment detected from an import starts paused and moves no forecast until resumed', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const NAME = 'Synthetic F-172 Streaming'
  const checking = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === 'Synthetic Checking')!
  const today = new Date()
  // Charged on the same day every month, the last one five days ago.
  const last = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 5)
  const day = Math.min(last.getDate(), 28)
  const back = (months: number) => iso(new Date(last.getFullYear(), last.getMonth() - months, day))
  const schedules = async () => (await rest<Schedule[]>(token, 'GET', '/api/recurring-transactions')).filter((r) => r.description.includes('F-172 Streaming'))
  const ending = async () =>
    (await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=6&interval=monthly')).summary.breakdowns
      .find((b) => b.key === 'endingBalance')!.value
  const bring = (rows: { description: string; amount: string; date: string }[], filename: string) =>
    rest(token, 'POST', '/api/transactions/import', {
      account_id: checking.id, filename, detected_format: 'csv', detect_duplicates: true,
      transactions: rows.map((r) => ({ ...r, type: 'debit', currency: checking.currency })),
    })
  const rows = [3, 2, 1, 0].map((n) => ({ description: NAME, amount: '30.00', date: back(n) }))
  // An installment purchase imported beside it must not be read as a monthly payment.
  const parcels = [3, 2, 1, 0].map((n) => ({
    description: `Synthetic F-172 Sofa PARC ${String(12 - n).padStart(2, '0')}/21`, amount: '50.00', date: back(n),
  }))
  await bring([...rows, ...parcels], 'synthetic-f172.csv')

  await expect.poll(async () => (await schedules()).length, { timeout: 60_000 }).toBe(1)
  const [found] = await schedules()
  expect(found).toMatchObject({ is_active: false, source: 'detected' })
  const all = await rest<Schedule[]>(token, 'GET', '/api/recurring-transactions')
  expect(all.filter((r) => r.description.includes('F-172 Sofa'))).toEqual([])
  const paused = await ending()

  await loginInBrowser(page)
  await page.goto('/recurring?source=detected')
  const row = page.getByRole('row').filter({ hasText: NAME })
  await expect(row).toContainText('Detected')
  await screenshot(page, 'f172-02-detected-paused')

  await rest(token, 'PATCH', `/api/recurring-transactions/${found.id}`, { is_active: true })
  const [resumed] = await schedules()
  const active = await ending()
  saveEvidence('f172-03-detected.json', { found, resumed, paused, active })
  expect(resumed.next_occurrence >= iso(today)).toBe(true)
  const lowered = Math.round((paused - active) / 30)
  expect(cents(paused - active)).toBe(lowered * 3000)
  expect([5, 6, 7]).toContain(lowered)
})
