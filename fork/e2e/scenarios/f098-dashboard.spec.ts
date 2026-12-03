// #98: the dashboard control center. Scenario A next month: checking 1,000.00; salary 2,500.00 pending on the 5th;
// installment 600.00 pending on the 10th; household rule 400.00 on the 15th; transfer rule 200.00 to savings on
// the 20th; subscription rule 50.00 on the 25th. Checking alone ends the month at 2,250.00 (payables 1,250.00,
// receivables 2,500.00); with savings it is 2,450.00 and the transfer is internal. Screen, REST and MCP; desktop
// and phone. Synthetic data only; its own accounts and view selections, removed at the end.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot, stack } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Figure = { confirmed: number; projected: number }
type Balances = { totals: { confirmed: number; projected: number; available: Figure; reserved: Figure } }
type Upcoming = { payables: { total: number; count: number }; receivables: { total: number }; internal_transfers: number; net: number }
type Flow = { opening: number; closing: number; projected: { income: number; expenses: number; transfers_out: number } }
type Recurring = { id: string }
type ScopeItem = { id: string; scope: { mode: string; account_ids?: string[] } }
type Layouts = { dashboard?: { id: string; span?: number }[] | null; account_scopes?: ScopeItem[] }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const VIEWS = ['dashboard:account-balances', 'dashboard:cash-flow', 'dashboard:payables', 'dashboard:receivables', 'dashboard:results']

async function settle(page: Page) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(800)
}

test('#98 control center: balances, bills, cash flow and results agree on screen, REST and MCP', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const now = await rest<{ today: string }>(token, 'GET', '/api/dashboard/upcoming?limit=1')
  const [y, m] = now.today.split('-').map(Number)
  const on = (day: number) => new Date(y, m, day) // next month
  const month = `${y + (m === 12 ? 1 : 0)}-${String((m % 12) + 1).padStart(2, '0')}`
  const CHECKING = `Synthetic F-098 Checking ${now.today}`
  const SAVINGS = `Synthetic F-098 Savings ${now.today}`
  const saved = await rest<Layouts>(token, 'GET', '/api/ui/layouts')
  const savedScopes: ScopeItem[] = saved.account_scopes ?? []
  const savedDashboard = saved.dashboard ?? null

  const made: { accounts: string[]; rules: string[] } = { accounts: [], rules: [] }
  const account = async (name: string, balance: string) => {
    const created = await rest<Account>(token, 'POST', '/api/accounts', { name, type: name.includes('Savings') ? 'savings' : 'checking', balance, currency: 'USD' })
    made.accounts.push(created.id)
    return created
  }
  try {
    const checking = await account(CHECKING, '1000.00')
    const savings = await account(SAVINGS, '0.00')
    const row = (description: string, amount: string, type: string, day: number) => rest(token, 'POST', '/api/transactions', {
      account_id: checking.id, description, amount, date: iso(on(day)), type, currency: 'USD', status: 'pending',
    })
    await row('Synthetic F-098 salary', '2500.00', 'credit', 5)
    await row('Synthetic F-098 installment', '600.00', 'debit', 10)
    const rule = async (description: string, amount: string, day: number, extra: Record<string, unknown> = {}) => {
      const created = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
        account_id: checking.id, description, amount, currency: 'USD', type: 'debit', frequency: 'monthly',
        start_date: iso(on(day)), end_date: iso(on(day)), day_of_month: day, auto_generate: false, ...extra,
      })
      made.rules.push(created.id)
    }
    await rule('Synthetic F-098 household', '400.00', 15)
    await rule('Synthetic F-098 savings transfer', '200.00', 20, { destination_account_id: savings.id, category_id: null })
    await rule('Synthetic F-098 subscription', '50.00', 25)

    // 1. REST and MCP: checking alone, then checking and savings.
    const q = (path: string, ids: string[]) => `${path}?month=${month}-01&${ids.map((id) => `account_ids=${id}`).join('&')}`
    const mcp = await mcpClient(token)
    for (const [label, ids, projected, payables, internal] of [
      ['checking', [checking.id], 2250, 1250, 0],
      ['checking+savings', [checking.id, savings.id], 2450, 1050, 200],
    ] as const) {
      const balances = await rest<Balances>(token, 'GET', q('/api/dashboard/account-balances', [...ids]))
      const upcoming = await rest<Upcoming>(token, 'GET', q('/api/dashboard/upcoming', [...ids]))
      const flow = await rest<Flow>(token, 'GET', q('/api/dashboard/month-flow', [...ids]))
      const viaMcp = {
        balances: await mcp.call('get_account_balances', { month: `${month}-01`, account_ids: [...ids] }),
        upcoming: await mcp.call('get_upcoming', { month: `${month}-01`, account_ids: [...ids] }),
      }
      saveEvidence(`98-${label}.rest.json`, { balances, upcoming, flow })
      saveEvidence(`98-${label}.mcp.json`, viaMcp)
      expect(balances.totals.confirmed, label).toBe(1000)
      expect(balances.totals.projected, label).toBe(projected)
      expect(upcoming.payables.total, label).toBe(payables)
      expect(upcoming.receivables.total, label).toBe(2500)
      expect(upcoming.internal_transfers, label).toBe(internal)
      expect(balances.totals.confirmed + upcoming.net, label).toBe(projected)
      expect(flow.closing, label).toBe(projected)
      expect(viaMcp.balances.totals.projected, label).toBe(projected)
      expect(viaMcp.upcoming.payables.total, label).toBe(payables)
    }

    // The card agrees with the per-account total for the same scope.
    const card = await rest<{ projected_balance_primary: number }>(token, 'GET', q('/api/dashboard/summary', [checking.id]))
    expect(Number(card.projected_balance_primary)).toBe(2250)

    // 2. Screen: every control-center widget on checking alone, next month, on Securo's default arrangement.
    await fetch(`${stack.backend}/api/ui/layouts/dashboard`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
    await rest(token, 'PUT', '/api/ui/layouts/account_scopes', {
      items: [
        ...savedScopes.filter((item) => !VIEWS.includes(item.id)),
        ...VIEWS.map((id) => ({ id, scope: { mode: 'custom', account_ids: [checking.id] } })),
      ],
    })
    await loginInBrowser(page)
    await page.goto(`/?month=${month}`)
    const balancesCard = page.getByTestId('fork-account-balances')
    await expect(balancesCard.getByTestId('fork-account-balances-totals')).toContainText('$2,250.00')
    await expect(page.getByTestId('fork-payables-total')).toHaveText('$1,250.00')
    await expect(page.getByTestId('fork-receivables-total')).toHaveText('$2,500.00')
    await expect(page.getByTestId('fork-results-closing')).toContainText('$2,250.00')
    await expect(page.getByTestId('fork-payables')).toContainText('to ' + SAVINGS)
    await settle(page)
    await screenshot(page, '98-1-desktop', true)

    // A row that is a transaction opens the existing edit dialog.
    await page.getByTestId('fork-payables').getByText('Synthetic F-098 installment').click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await screenshot(page, '98-2-desktop')
    await page.keyboard.press('Escape')

    // The cash flow tooltip lists the day's movements.
    const chart = page.getByTestId('fork-cash-flow').locator('.recharts-surface')
    const box = (await chart.boundingBox())!
    await page.mouse.move(box.x + box.width * (5 / 31), box.y + box.height / 2)
    await screenshot(page, '98-3-desktop')

    // "This month" brings the dashboard back to the current month.
    await page.getByRole('button', { name: 'This month' }).click()
    await expect(page.getByRole('button', { name: 'This month' })).toHaveCount(0)

    // 3. Phone.
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(`/?month=${month}`)
    await expect(page.getByTestId('fork-payables-total')).toHaveText('$1,250.00')
    // The header fits: on a phone "This month" sits in the month picker, not beside it.
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await screenshot(page, '98-4-phone')
    await page.getByRole('button', { name: /\d{4}/ }).first().click()
    await expect(page.getByRole('button', { name: 'This month' })).toBeVisible()
    await screenshot(page, '98-5-phone')
    await page.keyboard.press('Escape')
    await page.getByTestId('fork-account-balances').scrollIntoViewIfNeeded()
    await settle(page)
    await screenshot(page, '98-6-phone')
    await page.getByTestId('fork-cash-flow').scrollIntoViewIfNeeded()
    await screenshot(page, '98-7-phone')
    await page.getByTestId('fork-results').scrollIntoViewIfNeeded()
    await screenshot(page, '98-8-phone')
  } finally {
    if (savedDashboard) await rest(token, 'PUT', '/api/ui/layouts/dashboard', { items: savedDashboard })
    // The view selections as they were: an empty surface is deleted, as the app does.
    if (savedScopes.length > 0) await rest(token, 'PUT', '/api/ui/layouts/account_scopes', { items: savedScopes })
    else await fetch(`${stack.backend}/api/ui/layouts/account_scopes`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
    for (const id of made.rules) {
      await fetch(`${stack.backend}/api/recurring-transactions/${id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
    }
    for (const id of made.accounts) {
      await fetch(`${stack.backend}/api/accounts/${id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
    }
  }
})
