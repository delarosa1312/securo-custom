// #88: a rule that repeats every N periods. "Synthetic Licence 88" 300.00 yearly, every 2 years, from 15 March next
// year: projected on that date and two years later only; the list reads "Every 2 years" and Edit shows the 2. MCP
// creates "Synthetic Review 88" every 3 months and lists both intervals. Rules without an interval stay every period.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Recurring = { id: string; description: string; frequency: string; interval: number; next_occurrence: string }
type Projected = { recurring_id: string | null; date: string; amount: number }

const LICENCE = 'Synthetic Licence 88'
const REVIEW = 'Synthetic Review 88'

function iso(year: number, month: number, day: number): string {
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

async function screenshot(page: Page, name: string) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name)
}

test('Every N periods: projected, listed and edited with its interval', async ({ page }) => {
  const token = await restToken()
  const checking = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === 'Synthetic Checking')!
  const all = async () => rest<Recurring[]>(token, 'GET', '/api/recurring-transactions?status=all')
  expect((await all()).some((r) => r.description === LICENCE), 'run on a freshly seeded stack').toBe(false)
  const year = new Date().getFullYear() + 1

  // REST: every 2 years from 15 March next year.
  const licence = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    description: LICENCE, amount: '300.00', currency: checking.currency, type: 'debit', frequency: 'yearly',
    interval: 2, start_date: iso(year, 3, 15), account_id: checking.id, auto_generate: false,
  })
  expect([licence.interval, licence.next_occurrence]).toEqual([2, iso(year, 3, 15)])
  const projected = (await rest<Projected[]>(
    token, 'GET', `/api/dashboard/projected-transactions?from=${iso(year, 1, 1)}&to=${iso(year + 3, 12, 31)}`,
  )).filter((p) => p.recurring_id === licence.id).map((p) => p.date)
  expect(projected).toEqual([iso(year, 3, 15), iso(year + 2, 3, 15)])

  // MCP: every 3 months, previewed then applied; the list carries both intervals.
  const mcp = await mcpClient(token)
  const args = {
    description: REVIEW, amount: 45, type: 'debit', account_id: checking.id, frequency: 'monthly', interval: 3,
    day_of_month: 10, start_date: iso(year, 1, 10),
  }
  const preview = (await mcp.call('propose_create_recurring_transaction', args)) as { proposed: { interval: number } }
  expect(preview.proposed.interval).toBe(3)
  expect(((await mcp.call('propose_create_recurring_transaction', { ...args, apply: true })) as { applied?: boolean }).applied).toBe(true)
  const listed = (await mcp.call('list_recurring_transactions', {})) as { items?: Recurring[] } | Recurring[]
  const items = Array.isArray(listed) ? listed : listed.items ?? []
  expect(items.filter((r) => [LICENCE, REVIEW].includes(r.description)).map((r) => [r.description, r.interval]).sort())
    .toEqual([[REVIEW, 3], [LICENCE, 2]].sort())

  // Screen: the list labels both, and Edit shows the licence's interval under the frequency.
  await loginInBrowser(page)
  await page.goto('/recurring')
  await expect(page.getByRole('row').filter({ hasText: LICENCE })).toContainText('Every 2 years')
  await expect(page.getByRole('row').filter({ hasText: REVIEW })).toContainText('Every 3 months')
  await screenshot(page, 'f088.list')
  await page.getByRole('button', { name: `Actions for ${LICENCE}` }).first().click()
  await page.getByRole('menuitem', { name: 'Edit', exact: true }).click()
  await expect(page.getByTestId('recurring-interval')).toHaveValue('2')
  await screenshot(page, 'f088.edit')
  saveEvidence('f088.rest-mcp.json', { licence, projected, preview, listed: items.filter((r) => [LICENCE, REVIEW].includes(r.description)) })
})
