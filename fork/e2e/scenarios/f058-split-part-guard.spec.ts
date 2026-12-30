// #58: an edit never runs two parts of a split series at once. The earlier part's end date and activity are refused
// over REST (422) and MCP (same text), the later part cannot start on or before the earlier end, other edits work,
// and the projections list each month of the series once.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot, stack } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Recurring = { id: string; description: string; amount: string; end_date: string | null; is_active: boolean; start_date: string }
type Projected = { recurring_id: string | null; date: string; amount: number }

const RENT = 'Synthetic Rent 58'
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function monthDay(offset: number, day: number): string {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() + offset, day))
}
function shown(isoDate: string): string {
  const [y, m, d] = isoDate.split('-').map(Number)
  return `${MONTHS[m - 1]} ${d}, ${y}`
}

async function raw(token: string, method: string, apiPath: string, body?: unknown) {
  const res = await fetch(`${stack.backend}${apiPath}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return { status: res.status, body: await res.json().catch(() => null) }
}

test('Split series: the earlier part cannot be reopened, the later cannot start early', async ({ page }) => {
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const earlier = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    description: RENT, amount: '1500.00', currency: checking.currency, type: 'debit', frequency: 'monthly',
    day_of_month: 10, start_date: monthDay(1, 10), account_id: checking.id, auto_generate: false,
  })
  const split = await rest<{ schedule: Recurring }>(token, 'POST', `/api/recurring-transactions/${earlier.id}/change-from`, {
    from_date: monthDay(3, 10), changes: { amount: '1600.00' }, preview: false,
  })
  const later = split.schedule
  const continued = `This part of "${RENT}" ends on ${shown(monthDay(3, 9))}; the series continues from ${shown(monthDay(3, 10))}. Change the end date on that part.`
  const tooEarly = `The earlier part of "${RENT}" ends on ${shown(monthDay(3, 9))}; this part cannot start before ${shown(monthDay(3, 10))}.`
  const read = async (id: string) =>
    (await rest<Recurring[]>(token, 'GET', '/api/recurring-transactions?status=all')).find((r) => r.id === id)!
  const before = { earlier: await read(earlier.id), later: await read(later.id) }

  // REST: reopening the earlier part, pausing it, starting the later one early: 422, nothing written.
  const refused = {
    clearEnd: await raw(token, 'PATCH', `/api/recurring-transactions/${earlier.id}`, { end_date: null }),
    laterEnd: await raw(token, 'PATCH', `/api/recurring-transactions/${earlier.id}`, { end_date: monthDay(6, 9) }),
    pause: await raw(token, 'PATCH', `/api/recurring-transactions/${earlier.id}`, { is_active: false }),
    wholeSeries: await raw(token, 'POST', `/api/recurring-transactions/${earlier.id}/change-from`, {
      from_date: null, changes: { end_date: null }, preview: true,
    }),
    startEarly: await raw(token, 'PATCH', `/api/recurring-transactions/${later.id}`, { start_date: monthDay(3, 9) }),
  }
  for (const [name, response] of Object.entries(refused)) {
    expect(response.status, name).toBe(422)
    expect(response.body.detail, name).toBe(name === 'startEarly' ? tooEarly : continued)
  }
  expect({ earlier: await read(earlier.id), later: await read(later.id) }).toEqual(before)

  // MCP: the same text from the update and cancel tools, preview and apply, nothing written.
  const mcp = await mcpClient(token)
  const mcpRefused = {
    update: await mcp.call('propose_update_recurring_transaction', { recurring_id: earlier.id, end_date: monthDay(6, 9), apply: true }),
    cancel: await mcp.call('propose_cancel_recurring_transaction', { recurring_id: earlier.id, mode: 'deactivate', apply: true }),
    preview: await mcp.call('propose_update_recurring_transaction', { recurring_id: earlier.id, is_active: false }),
  }
  for (const [name, result] of Object.entries(mcpRefused)) expect(result, name).toMatchObject({ error: continued })
  expect({ earlier: await read(earlier.id), later: await read(later.id) }).toEqual(before)

  // Other edits still work: the earlier part's amount, the current part's end date.
  const amountEdit = await raw(token, 'PATCH', `/api/recurring-transactions/${earlier.id}`, {
    amount: '1510.00', end_date: before.earlier.end_date, is_active: before.earlier.is_active,
  })
  expect(amountEdit.status).toBe(200)
  const laterEnd = await raw(token, 'PATCH', `/api/recurring-transactions/${later.id}`, { end_date: monthDay(8, 10) })
  expect(laterEnd.status).toBe(200)

  // Each month of the series is projected once.
  const projected = await rest<Projected[]>(token, 'GET', `/api/dashboard/projected-transactions?from=${monthDay(1, 1)}&to=${monthDay(7, 1)}`)
  const series = projected
    .filter((p) => p.recurring_id === earlier.id || p.recurring_id === later.id)
    .map((p) => [p.date, p.amount])
    .sort(([a], [b]) => String(a).localeCompare(String(b)))  // the API lists in rule order, not by date
  expect(series).toEqual([
    [monthDay(1, 10), 1510], [monthDay(2, 10), 1510],
    [monthDay(3, 10), 1600], [monthDay(4, 10), 1600], [monthDay(5, 10), 1600], [monthDay(6, 10), 1600],
  ])
  saveEvidence('f058.rest-mcp.json', { before, refused, mcpRefused, amountEdit, laterEnd, series })

  // Screen: the series shows once, under its current part.
  await loginInBrowser(page)
  await page.goto('/recurring')
  await expect(page.getByRole('button', { name: `Actions for ${RENT}` })).toHaveCount(1)
  await screenshot(page, 'f058.screen.recurring-list')
})
