// #23: the Occurrences dialog of a series changed from a date lists every part in date order, with a line where the
// values change; Undo skip on the earlier part's occurrence works from it. The row menu has no Price history item;
// upstream's History button still opens it. REST and MCP list the same parts.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture, stack } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Recurring = { id: string; description: string }
type Occurrence = { recurring_id: string; nominal_date: string; amount: string; state: string }

const RENT = 'Synthetic Rent 23'

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function monthDay(offset: number, day: number): string {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() + offset, day))
}

async function screenshot(page: Page, name: string) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name)
}

test('Split series occurrences: every part, the change line, undo skip on the earlier part', async ({ page }) => {
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const rent = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    description: RENT, amount: '1500.00', currency: checking.currency, type: 'debit', frequency: 'monthly',
    day_of_month: 10, start_date: monthDay(1, 10), account_id: checking.id, auto_generate: false,
  })
  // The issue: the first rent skipped by mistake, then the amount changed from the second one on.
  const skip = await fetch(`${stack.backend}/api/recurring-transactions/${rent.id}/occurrences/${monthDay(1, 10)}/skip`, {
    method: 'POST', headers: { Authorization: `Bearer ${token}` },
  })
  expect(skip.status).toBe(204)
  const split = await rest<{ schedule: Recurring }>(token, 'POST', `/api/recurring-transactions/${rent.id}/change-from`, {
    from_date: monthDay(2, 10), changes: { amount: '1600.00' }, preview: false,
  })
  const current = split.schedule

  const listed = await rest<Occurrence[]>(token, 'GET', `/api/recurring-transactions/${current.id}/occurrences`)
  expect(listed.slice(0, 3).map((o) => [o.recurring_id, o.nominal_date, o.state, o.amount])).toEqual([
    [rent.id, monthDay(1, 10), 'skipped', '1500.00'],
    [current.id, monthDay(2, 10), 'scheduled', '1600.00'],
    [current.id, monthDay(3, 10), 'scheduled', '1600.00'],
  ])
  const mcp = await mcpClient(token)
  const mcpListed = (await mcp.call('list_recurring_occurrences', { recurring_id: current.id })) as {
    parts: { id: string }[]; items: { recurring_id: string; nominal_date: string; state: string }[]
  }
  expect(mcpListed.parts.map((p) => p.id)).toEqual([rent.id, current.id])
  expect(mcpListed.items[0]).toMatchObject({ recurring_id: rent.id, nominal_date: monthDay(1, 10), state: 'skipped' })

  // Screen: the row menu, then the dialog with the change line.
  await loginInBrowser(page)
  await page.goto('/recurring')
  await page.getByRole('button', { name: `Actions for ${RENT}` }).click()
  const items = page.getByRole('menuitem')
  await expect(items.first()).toBeVisible()
  expect(await items.allTextContents()).toEqual(['Edit', 'Duplicate', 'Occurrences', 'Pause', 'End series...', 'Delete'])
  await screenshot(page, 'f023.screen.row-menu')
  await page.getByRole('menuitem', { name: 'Occurrences', exact: true }).click()
  const dialog = page.getByTestId('occurrences-dialog')
  const rows = dialog.getByTestId('occurrence-row')
  await expect(rows.first()).toContainText('Skipped')
  const change = dialog.getByTestId('occurrence-part-change')
  await expect(change).toHaveCount(1)
  await expect(change).toContainText(/^Changed from .*: .*1,600\.00 monthly$/)
  await screenshot(page, 'f023.screen.occurrences-split')

  await rows.first().getByRole('button', { name: 'Undo skip' }).click()
  await expect(rows.first()).toContainText('Scheduled')
  await screenshot(page, 'f023.screen.occurrences-undone')
  const after = await rest<Occurrence[]>(token, 'GET', `/api/recurring-transactions/${current.id}/occurrences`)
  expect(after[0]).toMatchObject({ recurring_id: rent.id, nominal_date: monthDay(1, 10), state: 'scheduled' })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)

  // Upstream's History button still opens the price history.
  await page.locator('tr', { hasText: RENT }).getByRole('button', { name: 'View price history' }).click()
  await expect(page.getByRole('dialog')).toContainText('Price history')
  await screenshot(page, 'f023.screen.history-button')
  saveEvidence('f023.rest-mcp.json', { listed, mcpListed, after })
})
