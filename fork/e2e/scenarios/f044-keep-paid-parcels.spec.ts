// #44: "This and future" and "All installments" delete the parcels still to come only (pending, dated after today,
// not marked paid). When a parcel of the range stays, a second dialog lists what goes and what stays; otherwise the
// delete runs at once. REST previews the same rows and MCP reads the result. Its own synthetic series.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Tx = {
  id: string
  amount: string
  status: string
  is_paid: boolean
  installment_number: number | null
  total_installments: number | null
  installment_total_amount: number | null
}
type Row = { id: string; parcel?: string; status: string; note_code?: string }
type Preview = { deleted: Row[]; kept: Row[]; series_after: { parcels: number; total: string; numbers: number[] }[] }

const CHAIR = 'Synthetic F-044 Chair'
const LAMP = 'Synthetic F-044 Lamp'
const WIDE = '/transactions?from=2020-01-01&to=2030-12-31'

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

async function parcels(token: string, description: string): Promise<Tx[]> {
  const res = await rest<{ items: Tx[] }>(
    token, 'GET', `/api/transactions?q=${encodeURIComponent(description)}&limit=100&sort_by=date&sort_dir=asc`,
  )
  return res.items.sort((a, b) => (a.installment_number ?? 0) - (b.installment_number ?? 0))
}

const shape = (rows: Tx[]) => ({
  numbers: rows.map((r) => r.installment_number),
  counts: [...new Set(rows.map((r) => r.total_installments))],
  totals: [...new Set(rows.map((r) => Number(r.installment_total_amount)))],
})

async function openDelete(page: Page, description: string, nth: number, count: number) {
  await page.goto(WIDE)
  await page.getByPlaceholder('Search transactions...').fill(description)
  await expect(page.getByText(description)).toHaveCount(count)
  await page.getByText(description).nth(nth).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).last().click()
  await expect(page.getByText('Apply to which installments?')).toBeVisible()
}

test('#44: scope deletes keep posted, paid and due parcels and ask again when one stays', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const checking = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === 'Synthetic Checking')!
  expect(await parcels(token, CHAIR), 'run on a freshly seeded stack').toEqual([])
  const series = (description: string, amount: string, date: string, installments: number) =>
    rest<Tx[]>(token, 'POST', '/api/transactions/installments', {
      base: { account_id: checking.id, description, amount, date, type: 'debit', currency: checking.currency },
      installments, frequency: 'monthly', first_installment_status: 'posted',
    })

  // The issue's example: 5 x 100.00 from last month; 1 posted, 2 due this month (posted here), 4 paid early.
  const chair = await series(CHAIR, '100.00', monthDay(-1, 1), 5)
  await rest(token, 'PATCH', `/api/transactions/${chair[1].id}`, { status: 'posted' })
  await rest(token, 'PATCH', `/api/transactions/${chair[3].id}`, { is_paid: true })

  // REST preview: what the screen will list, and nothing written.
  const before = await parcels(token, CHAIR)
  const preview = await rest<Preview>(token, 'GET', `/api/transactions/${chair[2].id}/delete-scope?apply_to=future`)
  saveEvidence('01-rest-preview.json', preview)
  expect(preview.deleted.map((r) => r.parcel)).toEqual(['3/5', '5/5'])
  expect(preview.kept.map((r) => [r.parcel, r.note_code])).toEqual([['4/5', 'paid']])
  expect(preview.series_after).toEqual([{ parcels: 4, total: '300.00', reads: '4 charges totaling 300.00', numbers: [1, 2, 4] }])
  expect(await parcels(token, CHAIR)).toEqual(before)

  // Screen: "This and future" on parcel 3 asks again, listing what goes and what stays.
  await loginInBrowser(page)
  await openDelete(page, CHAIR, 2, 5)
  await screenshot(page, '01-scope-dialog')
  await page.getByRole('button', { name: 'This and future', exact: true }).click()
  const second = page.getByRole('dialog', { name: 'Delete 2 installments?' })
  await expect(second).toBeVisible()
  await expect(second.getByText(/Paid installments stay\. Left: 1\/4, 2\/4, and 4\/4, totaling/)).toBeVisible()
  await expect(second.getByText('Marked paid, so it stays. Delete it on its own if it was cancelled too.')).toBeVisible()
  await screenshot(page, '02-second-dialog')

  // Cancel deletes nothing; confirming deletes exactly the listed parcels.
  await second.getByRole('button', { name: 'Cancel' }).click()
  await expect(second).toBeHidden()
  expect(await parcels(token, CHAIR)).toEqual(before)
  await openDelete(page, CHAIR, 2, 5)
  await page.getByRole('button', { name: 'This and future', exact: true }).click()
  await second.getByRole('button', { name: 'Delete 2' }).click()
  await expect(page.getByText('2 installments deleted')).toBeVisible()
  await expect.poll(async () => (await parcels(token, CHAIR)).length).toBe(3)
  const after = await parcels(token, CHAIR)
  saveEvidence('02-chair-after.json', after)
  expect(new Set(after.map((r) => r.id))).toEqual(
    new Set(before.map((r) => r.id).filter((id) => !preview.deleted.some((d) => d.id === id))),
  )
  expect(shape(after)).toEqual({ numbers: [1, 2, 4], counts: [4], totals: [300] })
  await screenshot(page, '03-chair-after', true)

  // Nothing still to come in the range: refused with a message, nothing changes.
  await openDelete(page, CHAIR, 0, 3)
  await page.getByRole('button', { name: 'All installments', exact: true }).click()
  await expect(page.getByText(/No installment still to come in this range/)).toBeVisible()
  await screenshot(page, '04-nothing-to-come')
  expect(await parcels(token, CHAIR)).toEqual(after)

  // Nothing in the range stays: the delete runs at once, as before.
  await series(LAMP, '50.00', monthDay(1, 5), 3)
  await openDelete(page, LAMP, 1, 3)
  await page.getByRole('button', { name: 'This and future', exact: true }).click()
  await expect(page.getByText('2 installments deleted')).toBeVisible()
  await expect(page.getByRole('dialog', { name: /Delete \d+ installments?/ })).toHaveCount(0)
  await expect.poll(async () => (await parcels(token, LAMP)).length).toBe(1)
  expect(shape(await parcels(token, LAMP))).toEqual({ numbers: [1], counts: [1], totals: [50] })

  // MCP reads the same rows.
  const mcp = await mcpClient(token)
  const listed = (await mcp.call('list_transactions', { search: CHAIR })) as { items: { amount: number }[] }
  saveEvidence('03-mcp-chair.json', listed)
  expect(listed.items.map((i) => i.amount)).toEqual([100, 100, 100])
})
