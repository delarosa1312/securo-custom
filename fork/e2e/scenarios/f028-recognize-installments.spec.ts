// #28: recognize installment purchases among imported rows, preview first, one purchase at a time (D-026). A file
// import brings "Synthetic F-028 Store PARC 03/10" to 05/10 for 45.00, a month apart, and two migration-style rows
// with the parcel in a note. The screen keeps the original count, the parcels still to come and what they add up
// to apart; Apply asks again and sets the fields on those rows only; Undo clears them; MCP applies the other.
// Its own synthetic rows, found by their own descriptions, so other specs' data never matters.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string }
type Tx = {
  id: string
  description: string
  amount: string
  installment_number: number | null
  total_installments: number | null
  installment_total_amount: string | number | null
  installment_series_id: string | null
}
type Candidate = { description: string; apply_body: { transaction_ids: string[] }; total_installments: number; remaining_count: number }
type Recognition = { candidates: Candidate[]; recognized: { series_id: string; description: string }[] }

const STORE = 'Synthetic F-028 Store'
const GYM = 'Synthetic F-028 Gym'

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function monthDay(offset: number, day: number): string {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() + offset, day))
}

async function screenshot(page: Page, name: string, fullPage = false) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name, fullPage)
}

async function rows(token: string, text: string): Promise<Tx[]> {
  const res = await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(text)}&limit=50`)
  return res.items.sort((a, b) => a.description.localeCompare(b.description))
}

const ours = (r: Recognition, text: string) => r.candidates.filter((c) => c.description.startsWith(text))

test('Recognize installments: preview, apply with a second confirmation, undo, and MCP alike', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const card = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.type === 'credit_card')!
  expect(await rows(token, 'Synthetic F-028'), 'run on a freshly seeded stack').toEqual([])

  // An export: parcels 3 to 5 of 10 on three statements in a row, ending three months ago; the migration's rows keep
  // the parcel in a note.
  await rest(token, 'POST', '/api/transactions/import', {
    account_id: card.id, filename: 'synthetic-f028.csv', detected_format: 'csv', detect_duplicates: false,
    transactions: [
      ...[3, 4, 5].map((n, i) => ({
        description: `${STORE} PARC 0${n}/10`, amount: '45.00', date: monthDay(i - 5, 8), type: 'debit', currency: card.currency,
      })),
      ...[1, 2].map((n, i) => ({
        description: GYM, amount: '60.00', date: monthDay(i - 2, 3), type: 'debit', currency: card.currency,
        notes: `Parcela (Synthetic App): ${n}/6`,
      })),
    ],
  })
  const imported = await rows(token, 'Synthetic F-028')
  saveEvidence('01-imported.json', imported)
  expect(imported).toHaveLength(5)
  expect(imported.every((r) => r.installment_series_id === null)).toBe(true)

  // 1. REST and MCP list the same two purchases; nothing is written.
  const preview = await rest<Recognition>(token, 'GET', '/api/installments/recognition')
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('propose_recognize_installments', {})) as Recognition
  saveEvidence('02-preview.json', { rest: preview, mcp: viaMcp })
  const store = ours(preview, STORE)
  const gym = ours(preview, GYM)
  expect(store.map((c) => [c.total_installments, c.remaining_count, c.apply_body.transaction_ids.length])).toEqual([[10, 5, 3]])
  expect(gym.map((c) => [c.total_installments, c.remaining_count, c.apply_body.transaction_ids.length])).toEqual([[6, 4, 2]])
  expect(ours(viaMcp, 'Synthetic F-028').map((c) => c.apply_body)).toEqual(
    ours(preview, 'Synthetic F-028').map((c) => c.apply_body),
  )
  expect(await rows(token, 'Synthetic F-028')).toEqual(imported)

  // 2. Screen: the Import page's button; the store purchase keeps its three figures apart.
  await loginInBrowser(page)
  await page.goto('/import')
  await page.getByRole('button', { name: 'Recognize installments' }).click()
  const dialog = page.getByRole('dialog', { name: 'Recognize installments' })
  const storeCard = dialog.getByTestId('recognition-candidate').filter({ hasText: STORE })
  await expect(storeCard.getByText('10 installments')).toBeVisible()
  await expect(storeCard.getByText(/3 parcels \(3 to 5\), .*135\.00/)).toBeVisible()
  await expect(storeCard.getByText('Not in Securo: parcels 1, 2')).toBeVisible()
  await expect(storeCard.getByTestId('recognition-remaining')).toContainText(/5 parcels after 5\/10, .*225\.00/)
  await expect(storeCard.getByText(/450\.00, estimated/)).toBeVisible()
  await screenshot(page, '01-preview')

  // 3. Apply asks again, then marks exactly the three rows.
  await storeCard.getByRole('button', { name: 'Apply' }).click()
  await expect(storeCard.getByTestId('recognition-confirm')).toContainText('Mark these 3 rows as installments 3 to 5 of 10?')
  await screenshot(page, '02-confirm')
  await storeCard.getByRole('button', { name: 'Mark as installments' }).click()
  await expect(page.getByText('Installments recognized')).toBeVisible()
  await expect(dialog.getByTestId('recognized-series').filter({ hasText: STORE })).toContainText(/3 of 10 parcels in Securo, .*450\.00 total/)
  await screenshot(page, '03-recognized')
  const applied = await rows(token, STORE)
  saveEvidence('03-applied.json', applied)
  expect(applied.map((r) => `${r.installment_number}/${r.total_installments} ${Number(r.installment_total_amount).toFixed(2)} ${r.amount}`)).toEqual([
    '3/10 450.00 45.00', '4/10 450.00 45.00', '5/10 450.00 45.00',
  ])
  expect(new Set(applied.map((r) => r.installment_series_id)).size).toBe(1)
  expect(applied.map((r) => r.description)).toEqual(imported.filter((r) => r.description.startsWith(STORE)).map((r) => r.description))
  expect((await rows(token, GYM)).every((r) => r.installment_series_id === null)).toBe(true)

  // 4. Undo asks again and returns the rows to what they were.
  const recognized = dialog.getByTestId('recognized-series').filter({ hasText: STORE })
  await recognized.getByRole('button', { name: 'Undo' }).click()
  await recognized.getByRole('button', { name: 'Undo recognition' }).click()
  await expect(page.getByText('Recognition undone')).toBeVisible()
  await expect(dialog.getByTestId('recognition-candidate').filter({ hasText: STORE })).toBeVisible()
  expect(await rows(token, STORE)).toEqual(imported.filter((r) => r.description.startsWith(STORE)))

  // 5. The next statement joins the purchase: apply 3 to 5 again over REST, import 6/10, apply it; one series.
  const again = ours(await rest<Recognition>(token, 'GET', '/api/installments/recognition'), STORE)[0]
  await rest(token, 'POST', '/api/installments/recognition/apply', again.apply_body)
  await rest(token, 'POST', '/api/transactions/import', {
    account_id: card.id, filename: 'synthetic-f028-next.csv', detected_format: 'csv', detect_duplicates: false,
    transactions: [{ description: `${STORE} PARC 06/10`, amount: '45.00', date: monthDay(-2, 8), type: 'debit', currency: card.currency }],
  })
  const next = ours(await rest<Recognition>(token, 'GET', '/api/installments/recognition'), STORE)
  saveEvidence('04-next-statement.json', next)
  expect(next.map((c) => (c as Candidate & { extends_series_id: string | null }).extends_series_id)).not.toEqual([null])
  await rest(token, 'POST', '/api/installments/recognition/apply', next[0].apply_body)
  const joined = await rows(token, STORE)
  expect(joined.map((r) => `${r.installment_number}/${r.total_installments}`).sort()).toEqual(['3/10', '4/10', '5/10', '6/10'])
  expect(new Set(joined.map((r) => r.installment_series_id)).size).toBe(1)

  // 6. MCP applies the migration-style purchase with the preview's ids.
  const done = (await mcp.call('propose_recognize_installments', { ...gym[0].apply_body, apply: true })) as { applied?: boolean }
  saveEvidence('05-mcp-applied.json', done)
  expect(done.applied).toBe(true)
  const gymRows = await rows(token, GYM)
  expect(gymRows.map((r) => `${r.installment_number}/${r.total_installments}`).sort()).toEqual(['1/6', '2/6'])
})
