// #70: pause, resume and end act on the whole series changed from a date. Pause from the row menu stops every part
// (nothing projected before or after the change date), MCP resume lists the parts and brings both back, and End
// before the change date keeps one occurrence and cancels the later values; the row then reads as the running part
// and Pause still stops it. Dates are futures only: any day works.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Recurring = { id: string; description: string; end_date: string | null; is_active: boolean }
type Projected = { recurring_id: string | null; date: string; amount: number }
type SeriesPart = { id: string; is_active: boolean; becomes_active: boolean }

const RENT = 'Synthetic Rent 70'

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

async function rowMenu(page: Page, item: string) {
  await page.getByRole('button', { name: `Actions for ${RENT}` }).first().click()
  await page.getByRole('menuitem', { name: item, exact: true }).click()
}

test('Split series: pause, resume and end act on every part', async ({ page }) => {
  const token = await restToken()
  const checking = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === 'Synthetic Checking')!
  const all = async () => (await rest<Recurring[]>(token, 'GET', '/api/recurring-transactions?status=all'))
  expect((await all()).some((r) => r.description === RENT), 'run on a freshly seeded stack').toBe(false)

  // Rent 1,500.00 on the 1st from next month; 1,600.00 from the third month on.
  const earlier = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    description: RENT, amount: '1500.00', currency: checking.currency, type: 'debit', frequency: 'monthly',
    day_of_month: 1, start_date: monthDay(1, 1), account_id: checking.id, auto_generate: false,
  })
  const later = (await rest<{ schedule: Recurring }>(token, 'POST', `/api/recurring-transactions/${earlier.id}/change-from`, {
    from_date: monthDay(3, 1), changes: { amount: '1600.00' }, preview: false,
  })).schedule
  const ids = [earlier.id, later.id]
  const projected = async () =>
    (await rest<Projected[]>(token, 'GET', `/api/dashboard/projected-transactions?from=${monthDay(1, 1)}&to=${monthDay(5, 0)}`))
      .filter((p) => p.recurring_id !== null && ids.includes(p.recurring_id))
      .map((p) => [p.date, p.amount])
      .sort(([a], [b]) => String(a).localeCompare(String(b)))  // the API lists in rule order, not by date
  const activity = async () => {
    const rows = await all()
    return ids.map((id) => rows.find((r) => r.id === id)!).map((r) => [r.is_active, r.end_date])
  }
  const running = [[monthDay(1, 1), 1500], [monthDay(2, 1), 1500], [monthDay(3, 1), 1600], [monthDay(4, 1), 1600]]
  expect(await projected()).toEqual(running)

  // Screen: Pause from the row menu pauses both parts; nothing is projected before or after the change date.
  await loginInBrowser(page)
  await page.goto('/recurring')
  await rowMenu(page, 'Pause')
  await expect(page.getByText('Paused', { exact: true }).first()).toBeVisible()
  await expect.poll(activity).toEqual([[false, monthDay(3, 0)], [false, null]])
  expect(await projected()).toEqual([])
  await page.getByTestId('recurring-tab-inactive').click()
  await expect(page.getByRole('row').filter({ hasText: RENT })).toHaveCount(1)
  await screenshot(page, 'f070.list.paused')

  // MCP: the resume preview lists both parts and writes nothing; apply resumes both.
  const mcp = await mcpClient(token)
  const preview = (await mcp.call('propose_update_recurring_transaction', { recurring_id: later.id, is_active: true })) as {
    series_parts: SeriesPart[]
  }
  expect(preview.series_parts.map((p) => [p.id, p.is_active, p.becomes_active])).toEqual([
    [later.id, false, true], [earlier.id, false, true],
  ])
  expect(await projected()).toEqual([])
  const resumed = (await mcp.call('propose_update_recurring_transaction', { recurring_id: later.id, is_active: true, apply: true })) as {
    applied?: boolean
  }
  expect(resumed.applied).toBe(true)
  expect(await projected()).toEqual(running)

  // MCP: End on the series' first occurrence, before the change date; the preview names the cancelled part.
  const endArgs = { recurring_id: later.id, last_date: monthDay(1, 1) }
  const endPreview = (await mcp.call('propose_end_recurring', endArgs)) as {
    series_parts: { id: string; new_end_date: string; cancelled: boolean }[]
  }
  expect(endPreview.series_parts.map((p) => [p.id, p.new_end_date, p.cancelled])).toEqual([
    [earlier.id, monthDay(1, 1), false], [later.id, monthDay(1, 1), true],
  ])
  expect(((await mcp.call('propose_end_recurring', { ...endArgs, apply: true })) as { applied?: boolean }).applied).toBe(true)
  expect(await activity()).toEqual([[true, monthDay(1, 1)], [false, monthDay(1, 1)]])
  expect(await projected()).toEqual([[monthDay(1, 1), 1500]])

  // Screen: the row reads as the part that still runs (Active, its date and amount), and Pause stops it.
  await page.reload()
  await page.getByTestId('recurring-tab-active').click()
  const row = page.getByRole('row').filter({ hasText: RENT })
  await expect(row).toHaveCount(1)
  await expect(row).toContainText(/1[.,]500[.,]00/)
  await screenshot(page, 'f070.list.ended-before-change')
  await rowMenu(page, 'Pause')
  await expect.poll(activity).toEqual([[false, monthDay(1, 1)], [false, monthDay(1, 1)]])
  expect(await projected()).toEqual([])
  saveEvidence('f070.rest-mcp.json', { preview, resumed, endPreview, ended: await activity() })
})
