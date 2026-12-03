// #99: a Leisure provision of 300.00 a month counts only what is left of the month. Recurring screen (switch and
// badge, en and pt-BR, desktop and phone), REST and MCP, the calendar, Upcoming and predictive figures;
// generation never writes it. Synthetic data only, with
// its own account and category per day, so other specs' data never moves its numbers.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Category = { id: string; name: string }
type Rule = { id: string; description: string; is_provision: boolean; next_occurrence: string; auto_generate: boolean }
type Report = { meta: { forecast_start: string } }
type CalendarItem = { recurring_id?: string | null; amount: number; provision_used?: number | null; status?: string | null }
type Calendar = { days: { date: string; items: CalendarItem[] }[] }
type Projected = { recurring_id: string; amount: number; date: string; provision_used?: number | null }
type Forecast = { daily_trajectory: { date: string; events: string[] }[] }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const DESKTOP = { width: 1440, height: 1100 }
const PHONE = { width: 390, height: 844 }

async function both(page: Page, step: string, open: () => Promise<void>) {
  for (const [name, size] of [['desktop', DESKTOP], ['phone', PHONE]] as const) {
    await page.setViewportSize(size)
    await open()
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(800)
    await screenshot(page, `99-${step}-${name}`)
  }
  await page.setViewportSize(DESKTOP)
}

test('#99 provisions: switch, badge, never generated, REST and MCP preview', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  // The app's today (workspace timezone), not the runner's clock.
  const probe = await rest<Report>(token, 'GET', '/api/reports/cash-flow?months=1&interval=monthly')
  const [y, m, d] = probe.meta.forecast_start.split('-').map(Number)
  const today = new Date(y, m - 1, d)
  const stamp = probe.meta.forecast_start
  const ACCOUNT = `Synthetic F-099 Checking ${stamp}`
  const CATEGORY = `Synthetic F-099 Leisure ${stamp}`
  const RULE = `Synthetic F-099 leisure allowance ${stamp}`
  const firstOfMonth = new Date(today.getFullYear(), today.getMonth(), 1)

  // Setup, idempotent: account, category, 120.00 posted and 80.00 pending Leisure today, the 300.00 provision.
  let account = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === ACCOUNT)
  if (!account) {
    account = await rest<Account>(token, 'POST', '/api/accounts', {
      name: ACCOUNT, type: 'checking', balance: '1000.00', currency: 'USD',
    })
  }
  let category = (await rest<Category[]>(token, 'GET', '/api/categories')).find((c) => c.name === CATEGORY)
  if (!category) {
    category = await rest<Category>(token, 'POST', '/api/categories', { name: CATEGORY, icon: 'circle', color: '#0EA5E9' })
    for (const [amount, status] of [['120.00', 'posted'], ['80.00', 'pending']]) {
      await rest(token, 'POST', '/api/transactions', {
        account_id: account.id, category_id: category.id, description: `Synthetic F-099 ${status} leisure`, amount,
        date: iso(today), type: 'debit', currency: account.currency, status,
      })
    }
  }
  let rule = (await rest<Rule[]>(token, 'GET', '/api/recurring-transactions')).find((r) => r.description === RULE)
  if (!rule) {
    rule = await rest<Rule>(token, 'POST', '/api/recurring-transactions', {
      account_id: account.id, category_id: category.id, description: RULE, amount: '300.00',
      currency: account.currency, type: 'debit', frequency: 'monthly', day_of_month: 1,
      start_date: iso(firstOfMonth), is_provision: true,
    })
  }
  expect(rule.is_provision).toBe(true)

  // 1. Generation writes nothing for a provision, even with the button (manual schedules included).
  await rest(token, 'POST', '/api/recurring-transactions/generate')
  const afterGenerate = (await rest<Rule[]>(token, 'GET', '/api/recurring-transactions')).find((r) => r.id === rule!.id)!
  expect(afterGenerate.next_occurrence).toBe(iso(firstOfMonth))
  const overdue = await rest<{ recurring_id?: string; schedule_id?: string }[]>(token, 'GET', '/api/recurring-transactions/overdue')
  expect(JSON.stringify(overdue)).not.toContain(rule.id)

  // 2. REST refuses what a provision cannot be.
  const weekly = await fetchStatus(token, 'PATCH', `/api/recurring-transactions/${rule.id}`, { frequency: 'weekly' })
  expect(weekly).toBe(400)

  // 3. MCP preview: what this month counts (300 less 120 posted and 80 pending).
  const mcp = await mcpClient(token)
  const preview = (await mcp.call('propose_update_recurring_transaction', {
    recurring_id: rule.id, description: RULE,
  })) as { target: { is_provision: boolean }; provision_this_month: { used: number; left: number; label: string } }
  saveEvidence('f099-mcp-preview.json', preview)
  expect(preview.target.is_provision).toBe(true)
  expect(preview.provision_this_month).toMatchObject({ used: 200, left: 100, label: 'Provision, 200.00 used' })

  // 3b. Every projection counts what is left: this month's 100.00 from tomorrow (while the month has a day left),
  // next month's whole 300.00 on the 1st; never on a past day, never overdue.
  const tomorrow = new Date(y, m - 1, d + 1)
  const nextFirst = new Date(y, m, 1)
  const thisMonthLeft = tomorrow.getMonth() === today.getMonth()
  const calendarOf = async (on: Date) => rest<Calendar>(
    token, 'GET', `/api/transactions/calendar?month=${iso(new Date(on.getFullYear(), on.getMonth(), 1))}&account_ids=${account.id}`,
  )
  const listed = (c: Calendar, month: number) => c.days
    .filter((day) => Number(day.date.slice(5, 7)) === month + 1)
    .flatMap((day) => day.items.filter((i) => i.recurring_id === rule!.id)
      .map((i) => ({ date: day.date, amount: i.amount, used: i.provision_used, status: i.status ?? null })))
  const thisCalendar = await calendarOf(today)
  const nextCalendar = await calendarOf(nextFirst)
  saveEvidence('f099-calendar.rest.json', { thisCalendar, nextCalendar })
  expect(listed(thisCalendar, today.getMonth())).toEqual(
    thisMonthLeft ? [{ date: iso(tomorrow), amount: 100, used: 200, status: null }] : [],
  )
  expect(listed(nextCalendar, nextFirst.getMonth())).toEqual([{ date: iso(nextFirst), amount: 300, used: 0, status: null }])

  const projected = (await rest<Projected[]>(
    token, 'GET', `/api/dashboard/projected-transactions?month=${iso(firstOfMonth)}&account_id=${account.id}`,
  )).filter((p) => p.recurring_id === rule!.id)
  expect(projected.map((p) => [p.date, p.amount, p.provision_used])).toEqual(
    thisMonthLeft ? [[iso(tomorrow), 100, 200]] : [],
  )

  const forecast = await rest<Forecast>(token, 'GET', '/api/forecast/cashflow?horizon_days=45&include_discretionary=false')
  const events = forecast.daily_trajectory.flatMap((p) => p.events.filter((e) => e.includes(RULE)).map((e) => [p.date, e]))
  saveEvidence('f099-predictive.rest.json', events)
  expect(events[0]).toEqual(thisMonthLeft
    ? [iso(tomorrow), `-100.00 ${RULE} (Provision, 200.00 used)`]
    : [iso(nextFirst), `-300.00 ${RULE} (Provision, 0.00 used)`])

  // 4. Screen: the badge in the list and the switch in the dialog, desktop and phone, English then Portuguese.
  await loginInBrowser(page)
  const openList = async () => {
    await page.goto('/recurring')
    await expect(page.getByText(RULE)).toBeVisible()
  }
  await both(page, '1-list', openList)
  const row = page.getByRole('row').filter({ hasText: RULE })
  await expect(row.getByText('Provision', { exact: true })).toBeVisible()

  const openDialog = async () => {
    await openList()
    await page.getByRole('button', { name: `Actions for ${RULE}` }).click()
    await page.getByRole('menuitem', { name: 'Edit' }).click()
    await expect(page.getByRole('checkbox', { name: /Provision/ })).toBeChecked()
  }
  await both(page, '2-dialog', openDialog)
  // A provision never generates, so "Generate automatically" is not offered.
  await expect(page.getByRole('checkbox', { name: /Generate/ })).toHaveCount(0)

  await page.goto('/recurring?lng=pt-BR')
  const openPt = async () => {
    await page.goto('/recurring')
    await expect(page.getByRole('row').filter({ hasText: RULE }).getByText('Provisão', { exact: true })).toBeVisible()
  }
  await both(page, '3-list-pt-BR', openPt)
  await page.goto('/recurring?lng=en')
})

async function fetchStatus(token: string, method: string, apiPath: string, body: unknown): Promise<number> {
  try {
    await rest(token, method, apiPath, body)
    return 200
  } catch (error) {
    const match = /\b(\d{3})\b/.exec(String(error))
    return match ? Number(match[1]) : -1
  }
}
