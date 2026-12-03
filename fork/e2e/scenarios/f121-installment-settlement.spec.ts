// #121: early payoff with a purchase total (A: 160 as 40, 40 and 80; B: 80 as 20 and 60), a part paid from another
// account, settlement with stale pending parcels cancelled only on confirm, stopping a detected payment, and a
// provision that counts its category group. REST, MCP and the screen answer alike. Its own synthetic rows.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string; is_closed?: boolean }
type Tx = { id: string; description: string; amount: string; status: string; account_id: string; installment_series_id: string | null }
type Offer = { cross_account: boolean; suggested_total: string | null; estimated_total: string; apply_body: { transaction_ids: string[]; combine: true; cross_account?: true } }
type Candidate = { description: string; recorded_count: number; combine_with: Offer[]; apply_body: { transaction_ids: string[] }; estimated_total: string }
type Recognition = { candidates: Candidate[]; recognized: { series_id: string; description: string; remaining_amount: string; remaining_count: number; known_total: string | null }[] }

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function monthDay(offset: number, day: number): string {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() + offset, day))
}
async function screenshot(page: Page, name: string) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name, false)
}
async function rows(token: string, text: string): Promise<Tx[]> {
  const res = await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(text)}&limit=50`)
  return res.items.sort((a, b) => a.description.localeCompare(b.description))
}
const mine = (r: Recognition, text: string) => r.candidates.filter((c) => c.description.startsWith(text))

test('#121: purchase total, cross-account, settle, stale parcels, stop, provision group', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const card = accounts.find((a) => a.type === 'credit_card')!
  // The cross-account combine needs the card's currency (a purchase is one currency); other specs add foreign accounts.
  const other = accounts.find((a) => a.id !== card.id && a.type !== 'credit_card' && a.currency === card.currency && !a.is_closed)!
  expect(await rows(token, 'Synthetic F-121'), 'run on a freshly seeded stack').toEqual([])
  const mcp = await mcpClient(token)

  // Early payoff A and B: the regular parcels and the larger payment are two candidates; the preview offers them
  // combined and only suggests the total.
  const importRows = (text: string, parcels: [number, string, number][], count: number, account = card) =>
    rest(token, 'POST', '/api/transactions/import', {
      account_id: account.id, filename: 'synthetic-f121.csv', detected_format: 'csv', detect_duplicates: false,
      transactions: parcels.map(([n, amount, month]) => ({
        description: `${text} PARC 0${n}/0${count}`, amount, date: monthDay(month, 8), type: 'debit', currency: account.currency,
      })),
    })
  await importRows('Synthetic F-121 Phone', [[1, '40.00', -5], [2, '40.00', -4], [3, '80.00', -3]], 4)
  await importRows('Synthetic F-121 Desk', [[1, '20.00', -5], [2, '60.00', -4]], 4)
  const before = await rows(token, 'Synthetic F-121')

  const preview = await rest<Recognition>(token, 'GET', '/api/installments/recognition')
  const viaMcp = (await mcp.call('propose_recognize_installments', {})) as Recognition
  saveEvidence('01-preview.json', { rest: preview, mcp: viaMcp })
  expect(mine(viaMcp, 'Synthetic F-121').map((c) => c.apply_body)).toEqual(mine(preview, 'Synthetic F-121').map((c) => c.apply_body))
  expect(await rows(token, 'Synthetic F-121')).toEqual(before)
  const phone = mine(preview, 'Synthetic F-121 Phone').find((c) => c.combine_with.length)!
  const offer = phone.combine_with[0]
  expect(offer.suggested_total).toBe('160.00')
  const applied = await rest<{ series_id: string; remaining_amount: string; remaining_count: number }>(
    token, 'POST', '/api/installments/recognition/apply',
    { transaction_ids: offer.apply_body.transaction_ids, estimated_total: offer.estimated_total, combine: true, purchase_total: '160.00' },
  )
  expect(Number(applied.remaining_amount)).toBe(0)
  expect(applied.remaining_count).toBe(0)
  // B through MCP, preview first.
  const desk = mine(preview, 'Synthetic F-121 Desk').find((c) => c.combine_with.length)!
  const deskOffer = desk.combine_with[0]
  const call = { transaction_ids: deskOffer.apply_body.transaction_ids, combine: true, estimated_total: Number(deskOffer.estimated_total), purchase_total: 80 }
  const proposal = (await mcp.call('propose_recognize_installments', call)) as { combined: { remaining_amount: number } }
  expect(proposal.combined.remaining_amount).toBe(0)
  const done = (await mcp.call('propose_recognize_installments', { ...call, apply: true })) as { series_id: string; remaining_amount: number }
  expect(done.remaining_amount).toBe(0)
  const after = await rows(token, 'Synthetic F-121')
  // Only the installment fields changed.
  expect(after.map((r) => [r.description, r.amount, r.status, r.account_id])).toEqual(
    before.map((r) => [r.description, r.amount, r.status, r.account_id]),
  )
  saveEvidence('02-recognized.json', await rest(token, 'GET', '/api/installments/recognition'))

  // Cross-account: parcel 3 was paid from another account.
  for (const [n, account, month] of [[1, card, -5], [2, card, -4], [3, other, -3], [4, card, -2]] as const) {
    await importRows('Synthetic F-121 Bike', [[n, '50.00', month]], 6, account)
  }
  const second = await rest<Recognition>(token, 'GET', '/api/installments/recognition')
  const bike = mine(second, 'Synthetic F-121 Bike').find((c) => c.combine_with.some((o) => o.cross_account))!
  const cross = bike.combine_with.find((o) => o.cross_account)!
  const refused = await rest<unknown>(token, 'POST', '/api/installments/recognition/apply', {
    transaction_ids: cross.apply_body.transaction_ids, estimated_total: cross.estimated_total, combine: true,
  }).then(() => 'applied', (e: Error) => e.message)
  expect(String(refused)).toContain('409')
  await rest(token, 'POST', '/api/installments/recognition/apply', {
    transaction_ids: cross.apply_body.transaction_ids, estimated_total: cross.estimated_total, combine: true, cross_account: true,
  })
  const bikes = await rows(token, 'Synthetic F-121 Bike')
  expect(new Set(bikes.map((r) => r.account_id))).toEqual(new Set([card.id, other.id]))

  // Stale pending parcels: a recognized purchase with pending parcels still to come.
  for (const [n, month, status] of [[1, -1, 'posted'], [2, 0, 'posted'], [3, 1, 'pending'], [4, 2, 'pending']] as const) {
    await rest(token, 'POST', '/api/transactions', {
      account_id: card.id, description: `Synthetic F-121 Lamp PARC 0${n}/04`, amount: '30.00', date: monthDay(month, 20),
      type: 'debit', currency: card.currency, status,
    })
  }
  const third = await rest<Recognition>(token, 'GET', '/api/installments/recognition')
  const lamp = mine(third, 'Synthetic F-121 Lamp')[0]
  const lampSeries = (await rest<{ series_id: string }>(token, 'POST', '/api/installments/recognition/apply', {
    transaction_ids: lamp.apply_body.transaction_ids, estimated_total: lamp.estimated_total,
  })).series_id
  // The two purchases paid up to the total given are listed (nothing stale); this one, with no total, is not.
  expect((await rest<{ series_id: string }[]>(token, 'GET', '/api/installments/settlement')).map((s) => s.series_id)).not.toContain(lampSeries)
  await rest(token, 'POST', `/api/installments/recognition/${lampSeries}/settle`, {})
  const state = await rest<{ series_id: string; stale: { id: string }[] }[]>(token, 'GET', '/api/installments/settlement')
  saveEvidence('03-settlement.json', state)
  const stale = state.find((s) => s.series_id === lampSeries)!.stale
  expect(stale).toHaveLength(2)
  const lamps = await rows(token, 'Synthetic F-121 Lamp')
  expect(lamps.filter((r) => r.status === 'pending')).toHaveLength(2) // nothing is deleted by flagging

  await loginInBrowser(page)
  await page.goto('/import')
  await page.getByRole('button', { name: 'Recognize installments' }).click()
  const dialog = page.getByRole('dialog', { name: 'Recognize installments' })
  await expect(dialog.getByTestId('stale-parcels')).toBeVisible()
  await expect(dialog.getByTestId('series-settled')).toBeVisible()
  await screenshot(page, '04-stale-parcels')
  await dialog.getByRole('button', { name: 'Cancel these 2 pending parcels' }).click()
  await expect(dialog.getByText('Delete these 2 pending parcels?')).toBeVisible()
  expect((await rows(token, 'Synthetic F-121 Lamp')).length).toBe(4)
  await dialog.getByRole('button', { name: 'Delete pending parcels' }).click()
  await expect.poll(async () => (await rows(token, 'Synthetic F-121 Lamp')).length).toBe(2)
  expect((await rows(token, 'Synthetic F-121 Lamp')).every((r) => r.status === 'posted')).toBe(true)

  // Stop projecting a detected payment, over MCP (preview, then apply) and REST.
  const proposal2 = (await mcp.call('propose_stop_detected_payment', { normalized_key: 'Synthetic F-121 Gym', direction: 'outflow' })) as { proposal: unknown }
  expect(proposal2.proposal).toBeTruthy()
  expect(await rest<unknown[]>(token, 'GET', '/api/installments/suppressed-patterns')).toEqual([])
  await mcp.call('propose_stop_detected_payment', { normalized_key: 'Synthetic F-121 Gym', direction: 'outflow', apply: true })
  const stopped = await rest<{ normalized_key: string }[]>(token, 'GET', '/api/installments/suppressed-patterns')
  expect(stopped.map((s) => s.normalized_key)).toEqual(['synthetic f-121 gym'])
  saveEvidence('05-stopped.json', stopped)

  // Provision scope: off by default; the field is saved and read back.
  const categories = await rest<{ id: string; name: string }[]>(token, 'GET', '/api/categories')
  const created = await rest<{ id: string; provision_include_group: boolean | null }>(token, 'POST', '/api/recurring-transactions', {
    description: 'Synthetic F-121 Allowance', amount: 200, currency: card.currency, type: 'debit', frequency: 'monthly',
    start_date: monthDay(1, 1), account_id: other.id, category_id: categories[0].id, is_provision: true,
  })
  expect(created.provision_include_group).toBeNull()
  const patched = await rest<{ provision_include_group: boolean | null }>(token, 'PATCH', `/api/recurring-transactions/${created.id}`, { provision_include_group: true })
  expect(patched.provision_include_group).toBe(true)
  saveEvidence('06-provision.json', patched)
})
