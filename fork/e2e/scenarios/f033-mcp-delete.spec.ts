// #33: a purchase in four parcels is returned through MCP alone. The two paid parcels are refunded as credits
// (150.07), the two still to come are previewed (149.80, nothing written) and cancelled. Afterwards the card and
// every projection read exactly as before the purchase existed, REST and MCP agree, and the screen shows the two
// paid parcels as "2/2" plus the refunds. Its own synthetic purchase on the seeded card.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string; current_balance: number }
type Tx = {
  id: string
  date: string
  description: string
  amount: string
  type: string
  status: string
  installment_number: number | null
  total_installments: number | null
  installment_total_amount: number | null
}
type Trend = { trend: { date: string; value: number }[] }
type Forecast = { daily_trajectory: { date: string; ending_balance: string | number }[] }

const ITEM = 'Synthetic F-033 Appliance'
const PARCELS: [string, string][] = [['75.04', 'posted'], ['75.03', 'posted'], ['74.90', 'pending'], ['74.90', 'pending']]

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

async function screenshot(page: Page, name: string) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name)
}

async function rows(token: string, search: string): Promise<Tx[]> {
  const res = await rest<{ items: Tx[] }>(
    token, 'GET', `/api/transactions?q=${encodeURIComponent(search)}&limit=100&sort_by=date&sort_dir=asc`,
  )
  return res.items
}

/** What the card and the projections read from today on: the card's balance, its daily Cash Flow trend, the
 * predictive forecast. Earlier days differ by design: the paid parcels were owed until the refunds came in. */
async function reading(token: string, mcp: Awaited<ReturnType<typeof mcpClient>>, card: Account) {
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const cashFlow = await rest<Trend>(
    token, 'GET', `/api/reports/cash-flow?months=3&interval=daily&account_ids=${card.id}`,
  )
  const predictive = await rest<Forecast>(token, 'GET', '/api/forecast/cashflow?horizon_days=90&include_discretionary=false')
  const viaMcp = (await mcp.call('get_cashflow_forecast', { horizon_days: 90, include_discretionary: false })) as Forecast
  expect(viaMcp.daily_trajectory.map((d) => Number(d.ending_balance)))
    .toEqual(predictive.daily_trajectory.map((d) => Number(d.ending_balance)))
  const mcpCard = ((await mcp.call('list_accounts')) as { items: Account[] }).items.find((a) => a.id === card.id)!
  const restCard = accounts.find((a) => a.id === card.id)!
  expect(mcpCard.current_balance).toBe(restCard.current_balance)
  return {
    card: restCard.current_balance,
    cashFlow: cashFlow.trend.filter((p) => p.date >= iso(new Date())).map((p) => [p.date, p.value]),
    predictive: predictive.daily_trajectory.map((d) => [d.date, Number(d.ending_balance)]),
  }
}

test('Returned purchase through MCP: refunds, preview, cancellation, nothing left', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const mcp = await mcpClient(token)
  const card = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.type === 'credit_card')!
  expect(await rows(token, ITEM), 'run on a freshly seeded stack').toEqual([])
  const untouched = await reading(token, mcp, card)
  saveEvidence('f033.before-purchase.json', untouched)

  // The purchase: four monthly parcels from 45 days ago, two paid, two still to come.
  const start = new Date()
  start.setDate(start.getDate() - 45)
  const series = await rest<Tx[]>(token, 'POST', '/api/transactions/installments', {
    base: { account_id: card.id, description: ITEM, amount: '75.00', date: iso(start), type: 'debit', currency: card.currency },
    installments: 4, frequency: 'monthly', first_installment_status: 'posted',
  })
  for (const [i, [amount, status]] of PARCELS.entries()) {
    await rest(token, 'PATCH', `/api/transactions/${series[i].id}`, { amount, status, apply_to: 'this' })
  }
  const owed = await reading(token, mcp, card)
  saveEvidence('f033.with-purchase.json', owed)
  expect(owed.predictive).not.toEqual(untouched.predictive)

  // 1. Refunds of the two paid parcels, as credits on the card.
  for (const [i, [amount]] of PARCELS.slice(0, 2).entries()) {
    const out = (await mcp.call('propose_create_transaction', {
      description: `Refund ${ITEM} ${i + 1}/4`, amount: Number(amount), type: 'credit', account_id: card.id, apply: true,
    })) as { applied?: boolean }
    expect(out.applied).toBe(true)
  }
  const repeat = (await mcp.call('propose_create_transaction', {
    description: `Refund ${ITEM} 1/4`, amount: 75.04, type: 'credit', account_id: card.id, apply: true,
  })) as { error?: string; applied?: boolean }
  saveEvidence('f033.mcp-repeat-refused.json', repeat)
  expect(repeat.error).toMatch(/^Already recorded:/)
  expect(repeat.applied).toBeUndefined()

  // 2. Preview: 149.80, nothing written.
  const before = await rows(token, ITEM)
  const preview = (await mcp.call('propose_cancel_installments', { transaction_id: series[2].id })) as {
    amount_cancelled: number
    deleted: { parcel: string }[]
    kept: { parcel: string }[]
    series_after: { reads: string }[]
    apply_body: { transaction_ids: string[] }
  }
  saveEvidence('f033.mcp-preview.json', preview)
  expect(preview.amount_cancelled).toBe(149.8)
  expect(preview.deleted.map((r) => r.parcel)).toEqual(['3/4', '4/4'])
  expect(preview.kept.map((r) => r.parcel)).toEqual(['1/4', '2/4'])
  expect(preview.series_after[0].reads).toBe('2 charges totaling 150.07')
  expect(await rows(token, ITEM)).toEqual(before)
  const restPreview = await rest<{ amount_cancelled: string; apply_body: unknown }>(
    token, 'POST', `/api/transactions/${series[2].id}/cancel-installments`, { preview: true },
  )
  expect(Number(restPreview.amount_cancelled)).toBe(149.8)
  expect(restPreview.apply_body).toEqual(preview.apply_body)

  // 3. Confirm with the parcels the preview listed.
  const applied = (await mcp.call('propose_cancel_installments', {
    transaction_id: series[2].id, transaction_ids: preview.apply_body.transaction_ids, apply: true,
  })) as { applied?: boolean; deleted_ids: string[] }
  saveEvidence('f033.mcp-apply.json', applied)
  expect(applied.applied).toBe(true)
  expect(applied.deleted_ids.sort()).toEqual([series[2].id, series[3].id].sort())

  // 4 and 6. Paid parcels and refunds as they were; the purchase nets to 0.00 over REST and MCP.
  const left = await rows(token, ITEM)
  saveEvidence('f033.rows-after.json', left)
  const parcels = left.filter((r) => r.installment_number !== null)
  expect(parcels.map((r) => [r.installment_number, r.amount, r.status, r.total_installments])).toEqual([
    [1, '75.04', 'posted', 2], [2, '75.03', 'posted', 2],
  ])
  expect(parcels.every((r) => Number(r.installment_total_amount) === 150.07)).toBe(true)
  const cents = (list: { amount: string | number; type: string }[]) =>
    list.reduce((acc, r) => acc + (r.type === 'debit' ? 1 : -1) * Math.round(Number(r.amount) * 100), 0)
  expect(cents(left)).toBe(0)
  const viaMcp = (await mcp.call('list_transactions', { search: ITEM, limit: 50 })) as { items: Tx[] }
  expect(cents(viaMcp.items)).toBe(0)
  expect(viaMcp.items.length).toBe(left.length)

  // 5. Nothing of the purchase remains: the card and every projection read as before it existed.
  const after = await reading(token, mcp, card)
  saveEvidence('f033.after.json', after)
  expect(after).toEqual(untouched)

  // Screen: the purchase reads 2 charges and the refunds sit beside it.
  await loginInBrowser(page)
  await page.goto(`/transactions?q=${encodeURIComponent(ITEM)}&from=2020-01-01&to=2030-12-31`)
  await expect(page.getByText(`Refund ${ITEM} 1/4`).first()).toBeVisible()
  await expect(page.getByText('2/2', { exact: true }).first()).toBeVisible()
  await screenshot(page, 'f033.transactions-after')
})
