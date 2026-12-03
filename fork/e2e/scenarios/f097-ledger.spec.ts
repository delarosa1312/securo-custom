// #97: the Transactions ledger (Scenario A). Opening balance, each row with the balance after it, a summary that
// adds up, the same day-end balances as the calendar, REST and MCP alike; Confirm asks the paid day. Desktop and
// phone. Synthetic data only, on its own accounts named for this run, removed at the end.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Figures = { opening: string; income: string; expense: string; transfers_in: string; transfers_out: string; net: string; closing: string }
type Row = { key: string; description: string; date: string; state: string; running_projected: string; transaction_id: string | null }
type Ledger = {
  from_date: string; to_date: string; today: string; projected: Figures; confirmed: Figures
  rows: Row[]; next_cursor: string | null; total_rows: number
}
type Calendar = { days: { date: string; in_month: boolean; ending_balance: number }[] }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const cents = (value: number | string) => Math.round(Number(value) * 100)
const usd = (value: number | string) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(Number(value))

test('#97 ledger: Scenario A balances, calendar match, REST and MCP, screen and Confirm', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  // The app's today (workspace timezone), not the runner's clock.
  const probe = await rest<Ledger>(token, 'GET', '/api/transactions/ledger?from=2026-01-01&to=2026-01-01&account_ids=00000000-0000-0000-0000-000000000000')
  const [y, m, d] = probe.today.split('-').map(Number)
  const today = new Date(y, m - 1, d)
  const day = (n: number) => new Date(today.getFullYear(), today.getMonth() + 1, n)
  const from = iso(day(1))
  const to = iso(new Date(today.getFullYear(), today.getMonth() + 2, 0))
  const run = `F-097 ${Date.now()}`
  const created: { accounts: string[]; schedules: string[] } = { accounts: [], schedules: [] }

  try {
    // Scenario A, next month: checking opens at 1,000.00; salary 2,500.00 on the 5th; parcel 600.00 on the 10th;
    // household 400.00 on the 12th; savings transfer 200.00 on the 15th; subscription 50.00 on the 20th.
    const account = async (name: string, balance: string) => {
      const a = await rest<Account>(token, 'POST', '/api/accounts', { name, type: name.includes('Savings') ? 'savings' : 'checking', balance, currency: 'USD' })
      created.accounts.push(a.id)
      return a
    }
    const checking = await account(`Synthetic ${run} Checking`, '1000.00')
    const savings = await account(`Synthetic ${run} Savings`, '0.00')
    const pending = (description: string, amount: string, date: Date) => rest<{ id: string }>(token, 'POST', '/api/transactions', {
      account_id: checking.id, description, amount, date: iso(date), type: 'debit', currency: 'USD', status: 'pending',
    })
    await pending(`Synthetic ${run} parcel`, '600.00', day(10))
    const household = await pending(`Synthetic ${run} household`, '400.00', day(12))
    const schedule = async (body: Record<string, unknown>) => {
      const s = await rest<{ id: string }>(token, 'POST', '/api/recurring-transactions', {
        account_id: checking.id, currency: 'USD', frequency: 'monthly', auto_generate: false, ...body,
      })
      created.schedules.push(s.id)
    }
    await schedule({ description: `Synthetic ${run} salary`, amount: '2500.00', type: 'credit', start_date: iso(day(5)), day_of_month: 5 })
    await schedule({ description: `Synthetic ${run} savings`, amount: '200.00', type: 'debit', start_date: iso(day(15)), day_of_month: 15, destination_account_id: savings.id })
    await schedule({ description: `Synthetic ${run} subscription`, amount: '50.00', type: 'debit', start_date: iso(day(20)), day_of_month: 20 })

    // 1. REST: spending account closes at 2,250.00, with savings 2,450.00; opening + net = closing = last running.
    const ledger = (ids: string[], extra = '') =>
      rest<Ledger>(token, 'GET', `/api/transactions/ledger?from=${from}&to=${to}${ids.map((id) => `&account_ids=${id}`).join('')}${extra}`)
    const spending = await ledger([checking.id])
    const both = await ledger([checking.id, savings.id])
    saveEvidence('f097-spending.rest.json', spending)
    saveEvidence('f097-both.rest.json', both)
    expect(cents(spending.projected.opening)).toBe(100000)
    expect(cents(spending.projected.closing)).toBe(225000)
    expect(cents(both.projected.closing)).toBe(245000)
    for (const l of [spending, both]) {
      const f = l.projected
      expect(cents(f.opening) + cents(f.net)).toBe(cents(f.closing))
      expect(cents(l.rows[l.rows.length - 1].running_projected)).toBe(cents(f.closing))
    }
    expect({ income: spending.projected.income, expense: spending.projected.expense, out: spending.projected.transfers_out })
      .toEqual({ income: '2500.00', expense: '1050.00', out: '200.00' })
    expect(spending.rows.map((r) => r.description.replace(`Synthetic ${run} `, ''))).toEqual(
      ['salary', 'parcel', 'household', 'savings', 'subscription'],
    )

    // 2. Every day's last running balance is the calendar's ending balance for the same accounts.
    const calendar = await rest<Calendar>(token, 'GET', `/api/transactions/calendar?month=${from}&account_ids=${checking.id}`)
    let running = cents(spending.projected.opening)
    for (const cal of calendar.days.filter((c) => c.in_month)) {
      const rows = spending.rows.filter((r) => r.date === cal.date)
      if (rows.length) running = cents(rows[rows.length - 1].running_projected)
      expect(running, cal.date).toBe(cents(cal.ending_balance))
    }

    // 3. Pages and filters keep the full selection's balances.
    const first = await ledger([checking.id], '&limit=2')
    expect(first.rows).toHaveLength(2)
    const rest2 = await ledger([checking.id], `&limit=10&cursor=${encodeURIComponent(first.next_cursor!)}`)
    expect([...first.rows, ...rest2.rows].map((r) => r.key)).toEqual(spending.rows.map((r) => r.key))
    const filtered = await ledger([checking.id], `&q=${encodeURIComponent('household')}`)
    expect(filtered.rows.map((r) => r.running_projected)).toEqual(spending.rows.filter((r) => r.description.includes('household')).map((r) => r.running_projected))
    expect(filtered.projected).toEqual(spending.projected)

    // 4. MCP answers what REST answers.
    const mcp = await mcpClient(token)
    const viaMcp = (await mcp.call('get_ledger', { from, to, account_ids: [checking.id] })) as Ledger
    saveEvidence('f097-spending.mcp.json', viaMcp)
    expect(viaMcp.projected).toEqual(spending.projected)
    expect(viaMcp.rows.map((r) => [r.key, r.running_projected])).toEqual(spending.rows.map((r) => [r.key, r.running_projected]))

    // 5. Viewing writes nothing: the same request twice gives the same answer and no new row exists.
    const again = await ledger([checking.id])
    expect(again).toEqual(spending)

    // 6. The screen, desktop: the ledger view of next month for the checking account.
    await loginInBrowser(page)
    const screenResponse = page.waitForResponse((r) => r.url().includes('/api/transactions/ledger') && r.ok())
    await page.goto(`/transactions?view=ledger&account_id=${checking.id}&from=${from}&to=${to}`)
    saveEvidence('f097-screen.json', await (await screenResponse).json())
    await expect(page.getByTestId('ledger-row')).toHaveCount(5)
    await expect(page.getByTestId('ledger-opening')).toContainText(usd(1000))
    await expect(page.getByTestId('ledger-row').last().getByTestId('ledger-running')).toContainText(usd(2250))
    await expect(page.getByTestId('ledger-figure-closing')).toContainText(usd(2250))
    await page.waitForLoadState('networkidle')
    await screenshot(page, '97-1-ledger-desktop')

    // 7. Confirm the household bill: the dialog shows the expected day and defaults the paid day to today.
    const row = page.getByTestId('ledger-row').filter({ hasText: 'household' })
    await row.getByTestId('ledger-row-menu').click()
    await page.getByTestId('ledger-menu-confirm').click()
    const dialog = page.getByTestId('ledger-confirm-dialog')
    await expect(dialog.getByTestId('ledger-confirm-expected')).toBeVisible()
    await screenshot(page, '97-2-confirm-desktop')
    const patched = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.url().includes(`/api/transactions/${household.id}`))
    await dialog.getByTestId('ledger-confirm-submit').click()
    expect((await patched).request().postDataJSON()).toMatchObject({ status: 'posted', date: probe.today })
    // Paid today, it leaves next month; its money left before the month, so the closing stays 2,250.00.
    await expect(page.getByTestId('ledger-row')).toHaveCount(4)
    const after = await ledger([checking.id])
    saveEvidence('f097-after-confirm.rest.json', after)
    expect(cents(after.projected.opening)).toBe(60000)
    expect(cents(after.projected.closing)).toBe(225000)

    // 8. Phone: rows stack, the summary folds to the two closing balances.
    await page.setViewportSize({ width: 390, height: 844 })
    await page.reload()
    await expect(page.getByTestId('ledger-row')).toHaveCount(4)
    await expect(page.getByTestId('ledger-summary')).toContainText(usd(2250))
    await page.waitForLoadState('networkidle')
    await screenshot(page, '97-1-ledger-phone')
  } finally {
    for (const id of created.schedules) await rest(token, 'DELETE', `/api/recurring-transactions/${id}`).catch(() => undefined)
    for (const id of created.accounts) await rest(token, 'DELETE', `/api/accounts/${id}`).catch(() => undefined)
  }
})
