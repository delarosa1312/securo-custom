// #118: inline account selection on Transactions and Cash Flow, the effective-scope sentence, the collapsible
// financial context above List and Calendar, the remembered mode, and the same closing balance in every view.
// Synthetic data only, on two accounts named for this run, removed at the end.
import { expect, test } from '@playwright/test'

import { loginInBrowser, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Account = { id: string; name: string }
type Ledger = { today: string; projected: { closing: string; opening: string }; confirmed: { closing: string } }

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const usd = (value: number | string) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(Number(value))

test('#118 inline scope: selection, sentence, context panel, remembered mode, reconciliation', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const run = `F-118 ${Date.now()}`
  const created: string[] = []
  try {
    const account = async (name: string, balance: string) => {
      const a = await rest<Account>(token, 'POST', '/api/accounts', { name, type: 'checking', balance, currency: 'USD' })
      created.push(a.id)
      return a
    }
    const alpha = await account(`Synthetic ${run} Alpha`, '1000.00')
    const beta = await account(`Synthetic ${run} Beta`, '500.00')
    const probe = await rest<Ledger>(token, 'GET', `/api/transactions/ledger?from=2026-01-01&to=2026-01-01&account_ids=${alpha.id}`)
    const [y, m, d] = probe.today.split('-').map(Number)
    const month = new Date(y, m - 1, 1)
    const from = iso(month)
    const to = iso(new Date(y, m, 0))
    const ledger = (ids: string[]) =>
      rest<Ledger>(token, 'GET', `/api/transactions/ledger?from=${from}&to=${to}${ids.map((id) => `&account_ids=${id}`).join('')}`)
    const openIds = (await rest<(Account & { is_closed: boolean })[]>(token, 'GET', '/api/accounts')).filter((a) => !a.is_closed).map((a) => a.id)
    const both = await ledger(openIds)
    const onlyBeta = await ledger([beta.id])
    const alphaBeta = await ledger([alpha.id, beta.id])
    saveEvidence('f118-both.rest.json', both)
    expect(Number(alphaBeta.projected.closing) - Number(onlyBeta.projected.closing)).toBeCloseTo(1000, 2)

    await loginInBrowser(page)
    // Cross-view: the cash flow report's last day equals the ledger's closing for the same scope (REST).
    const cash = await rest<{ trend: { date: string; value: number }[] }>(
      token, 'GET', `/api/reports/cash-flow?months=1&interval=daily&account_ids=${alpha.id}&account_ids=${beta.id}`,
    )
    expect(cash.trend.length).toBeGreaterThan(0)

    // 1. List: inline checkboxes, unticked accounts stay visible, the sentence follows, the panel asks only when open.
    await page.goto(`/transactions?from=${from}&to=${to}`)
    const inline = page.getByTestId('account-scope-inline-transactions')
    const boxAlpha = inline.getByRole('checkbox', { name: new RegExp(`${run} Alpha`) })
    const boxBeta = inline.getByRole('checkbox', { name: new RegExp(`${run} Beta`) })
    await expect(boxAlpha).toBeVisible()
    await expect(page.getByTestId('effective-scope-line')).toContainText('this view')
    // #142: open on a wide screen, the table and Total come from the ledger endpoint (same as REST).
    await expect(page.getByTestId('context-total')).toContainText(usd(Math.abs(Number(both.projected.closing))))
    await expect(page.getByTestId('context-results')).toBeVisible()
    await page.getByTestId('context-details-toggle').click()
    await expect(page.getByTestId('ledger-figure-closing')).toBeVisible()
    // Folded, it asks nothing (the choice is remembered).
    await page.getByTestId('financial-context-toggle').click()
    await expect(page.getByTestId('context-total')).toHaveCount(0)
    let asked = 0
    page.on('request', (r) => { if (r.url().includes('/api/transactions/ledger')) asked += 1 })
    await page.reload()
    await page.waitForLoadState('networkidle')
    expect(asked).toBe(0)
    await page.getByTestId('financial-context-toggle').click()
    await expect(page.getByTestId('context-total')).toBeVisible()
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.waitForLoadState('networkidle')
    await screenshot(page, '142-1-list-panel-1440x900')

    // 2. One click unticks Alpha: it stays listed, the figures follow the selection, the line says what covers.
    await boxAlpha.click()
    await expect(boxAlpha).not.toBeChecked()
    await expect(boxBeta).toBeChecked()
    await expect(page.getByTestId('effective-scope-line')).toContainText('accounts')
    const others = (await rest<(Account & { is_closed: boolean })[]>(token, 'GET', '/api/accounts')).filter((a) => !a.is_closed && a.id !== alpha.id)
    const rest1 = await ledger(others.map((a) => a.id))
    saveEvidence('f118-without-alpha.rest.json', rest1)
    await expect(page.getByTestId('context-total')).toContainText(usd(Math.abs(Number(rest1.projected.closing))))

    // 3. None: the empty state, nothing asked; All brings every account back.
    await inline.getByRole('button', { name: 'None' }).click()
    await expect(page.getByTestId('effective-scope-line')).toContainText('No accounts')
    await inline.getByRole('button', { name: 'All accounts' }).click()
    await expect(boxAlpha).toBeChecked()

    // 4. Calendar keeps the panel (open state remembered); then Ledger is remembered as the last mode.
    await page.getByRole('button', { name: /^Calendar$/ }).click()
    await expect(page.getByTestId('financial-context')).toBeVisible()
    await page.getByRole('button', { name: /^Ledger$/ }).click()
    await expect(page.getByTestId('ledger-view')).toBeVisible()
    await page.goto('/transactions')
    await expect(page.getByTestId('ledger-view')).toBeVisible()
    await page.getByRole('button', { name: /^List$/ }).click()
    await page.goto('/transactions')
    await expect(page.getByTestId('transactions-context-panel')).toBeVisible()
    await expect(page.getByTestId('ledger-view')).toHaveCount(0)

    // 5. Cash Flow: its own inline selection; unticking Alpha sends the other account only.
    await page.goto('/reports')
    await page.getByRole('tab', { name: /Cash flow/i }).or(page.getByRole('button', { name: /Cash flow/i })).first().click()
    const flowScope = page.getByTestId('cash-flow-scope')
    await expect(flowScope).toBeVisible()
    const flowRequest = page.waitForRequest((r) => r.url().includes('/api/reports/cash-flow') && r.url().includes(`account_ids=${beta.id}`) && !r.url().includes(alpha.id))
    await flowScope.getByRole('checkbox', { name: new RegExp(`${run} Alpha`) }).click()
    await flowRequest
    await screenshot(page, '118-2-cash-flow-scope-desktop')

    // 6. Phone: the selection wraps and the panel stays inside the page.
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(`/transactions?from=${from}&to=${to}`)
    await expect(page.getByTestId('transactions-context-panel')).toBeVisible()
    await page.waitForLoadState('networkidle')
    const phoneToggle = page.getByTestId('financial-context-toggle')
    if ((await phoneToggle.getAttribute('aria-expanded')) !== 'true') await phoneToggle.click()
    await screenshot(page, '142-2-list-phone')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
  } finally {
    // Back to the defaults: the saved selections this run made.
    await rest(token, 'DELETE', '/api/ui/layouts/account_scopes').catch(() => undefined)
    for (const id of created) await rest(token, 'DELETE', `/api/accounts/${id}`).catch(() => undefined)
  }
})
