// #27: pay off the rest of an installment purchase from a pending parcel's edit dialog (Q43, Q44). Only from a parcel
// still to come (Q46): a pending parcel dated today or earlier has no action and REST refuses it, naming the next one.
// A discount is entered in the dialog; the parcel is posted today with the amount paid, the parcels after it are
// removed, and the purchase reads true again (Q26). Screen, REST and MCP read the same rows. Synthetic purchase.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture, stack } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string }
type Tx = {
  id: string
  date: string
  amount: string
  status: string
  installment_number: number | null
  total_installments: number | null
  installment_total_amount: string | number | null
}

const DESK = 'Synthetic F-027 Desk'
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

async function parcels(token: string): Promise<Tx[]> {
  const res = await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(DESK)}&limit=50`)
  return res.items.sort((a, b) => (a.installment_number ?? 0) - (b.installment_number ?? 0))
}

async function openParcel(page: Page, label: string) {
  await page.goto(WIDE)
  await page.getByPlaceholder('Search transactions...').fill(DESK)
  await expect(page.getByText(DESK)).toHaveCount(5)
  // The row holding this parcel's n/N, clicked on its description (the n/N itself opens the parcel list with #26).
  await page.getByRole('row').filter({ hasText: DESK }).filter({ hasText: label }).getByText(DESK).click()
  await expect(page.getByRole('dialog', { name: 'Edit' })).toBeVisible()
}

test('Pay off remaining: only from a parcel still to come, with a discount, rows removed and totals true', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const card = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.type === 'credit_card')!
  expect(await parcels(token), 'run on a freshly seeded stack').toEqual([])
  // 1/5 last month (posted), 2/5 on the 1st of this month (pending, today or earlier), 3/5 to 5/5 still to come.
  await rest(token, 'POST', '/api/transactions/installments', {
    base: { account_id: card.id, description: DESK, amount: '100.00', date: monthDay(-1, 1), type: 'debit', currency: card.currency },
    installments: 5, frequency: 'monthly', first_installment_status: 'posted',
  })
  const before = await parcels(token)
  saveEvidence('01-before.json', before)
  await loginInBrowser(page)

  // 1. Q46: 2/5 is dated today or earlier: no action on screen, and REST refuses it naming 3/5.
  await openParcel(page, '2/5')
  await expect(page.getByRole('button', { name: 'Pay off remaining' })).toHaveCount(0)
  await screenshot(page, '01-past-dated-parcel-no-action')
  const refused = await fetch(`${stack.backend}/api/transactions/${before[1].id}/pay-off`, {
    method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ preview: true }),
  })
  const refusal = await refused.json()
  saveEvidence('02-refused.json', { status: refused.status, body: refusal })
  expect(refused.status).toBe(400)
  expect(refusal.detail).toBe('Dated today or earlier, so it may already be on a bill; pay off from 3/5')

  // 2. 3/5 is still to come: the dialog previews 3/5 plus the two after it, 300.00.
  await openParcel(page, '3/5')
  await page.getByRole('button', { name: 'Pay off remaining' }).click()
  const dialog = page.getByRole('dialog', { name: 'Pay off remaining installments' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('Amount paid')).toHaveValue('300.00')
  await expect(dialog.getByTestId('payoff-hint')).toContainText('Installments 3 to 5 add up to')
  await expect(dialog.getByText('Removed', { exact: true })).toBeVisible()
  await expect(dialog.getByText(/^4\/5 · /)).toBeVisible()
  await expect(dialog.getByText(/^5\/5 · /)).toBeVisible()
  await expect(dialog.getByTestId('payoff-after')).toContainText(/3\/3, 3 charges totaling .*500\.00\. Installments 1 and 2 do not change\./)
  await screenshot(page, '03-pay-off-default')

  // 3. A discount: 280.00. The preview follows, then Pay off writes it.
  await dialog.getByLabel('Amount paid').fill('280')
  await expect(dialog.getByTestId('payoff-after')).toContainText(/3 charges totaling .*480\.00/)
  await screenshot(page, '04-pay-off-discount')
  await dialog.getByRole('button', { name: 'Pay off', exact: true }).click()
  await expect(page.getByText('Installments paid off', { exact: true })).toBeVisible()
  await expect(dialog).toBeHidden()
  await expect(page.getByRole('dialog', { name: 'Edit' })).toBeHidden()

  // 4. REST: 1/3 and 2/3 as they were, 3/3 posted today for 280.00, 4/5 and 5/5 gone; every row reads 3 and 480.00.
  await expect.poll(async () => (await parcels(token)).length).toBe(3)
  const after = await parcels(token)
  saveEvidence('05-after.json', after)
  expect(after.map((r) => `${r.installment_number}/${r.total_installments} ${r.amount} ${r.status}`)).toEqual([
    '1/3 100.00 posted', '2/3 100.00 pending', '3/3 280.00 posted',
  ])
  expect(after[2].date).toBe(iso(new Date()))
  for (const r of after) expect(Number(r.installment_total_amount)).toBeCloseTo(480, 2)
  expect(after.map((r) => r.id)).toEqual(before.slice(0, 3).map((r) => r.id))

  // 5. The list and MCP read the same rows.
  await page.goto(WIDE)
  await page.getByPlaceholder('Search transactions...').fill(DESK)
  await expect(page.getByText(DESK)).toHaveCount(3)
  await screenshot(page, '06-list-after', true)
  const mcp = await mcpClient(token)
  const listed = (await mcp.call('list_transactions', { search: DESK })) as { items: { amount: number; status: string }[] }
  saveEvidence('07-mcp-after.json', listed)
  expect(listed.items.map((i) => i.amount).sort((a, b) => a - b)).toEqual([100, 100, 280])
})
