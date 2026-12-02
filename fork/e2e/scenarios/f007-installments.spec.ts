// F-007 (issue #10): an installment series keeps its count and total true after deletes (Q26), the account page
// and the dashboard ask which installments to delete (Q25), and "This and future" leaves a parcel already paid
// (Q25). Screen, REST and MCP read the same rows. Its own synthetic series, so the seeded one is untouched.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string }
type Tx = {
  id: string
  date: string
  amount: string
  status: string
  installment_number: number | null
  total_installments: number | null
  installment_total_amount: number | null
  installment_series_id: string | null
}

const PHONE = 'Synthetic F-007 Phone'
const CHAIR = 'Synthetic F-007 Chair'
const BIKE = 'Synthetic F-007 Bike'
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

/** Q26: every parcel left stores the highest number left and the sum of the parcels left. */
function expectTrue(rows: Tx[]) {
  const highest = Math.max(...rows.map((r) => r.installment_number ?? 0))
  const sum = rows.reduce((acc, r) => acc + Math.round(Number(r.amount) * 100), 0) / 100
  for (const r of rows) {
    expect(r.total_installments).toBe(highest)
    expect(Number(r.installment_total_amount)).toBeCloseTo(sum, 2)
  }
}

async function confirmScope(page: Page, choice: string, shot: string) {
  await expect(page.getByText('Apply to which installments?')).toBeVisible()
  await screenshot(page, shot)
  await page.getByRole('button', { name: choice, exact: true }).click()
  await expect(page.getByText('Apply to which installments?')).toBeHidden()
}

test('Installments: counts after deletes, scope prompt everywhere, paid parcels kept', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const checking = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.name === 'Synthetic Checking')!
  expect(await parcels(token, PHONE), 'run on a freshly seeded stack').toEqual([])
  const series = (description: string, amount: string, date: string, installments: number) =>
    rest<Tx[]>(token, 'POST', '/api/transactions/installments', {
      base: { account_id: checking.id, description, amount, date, type: 'debit', currency: checking.currency },
      installments, frequency: 'monthly', first_installment_status: 'posted',
    })
  await series(PHONE, '150.00', monthDay(-2, 1), 10)
  await series(CHAIR, '50.00', iso(new Date()), 3)
  const bike = await series(BIKE, '100.00', monthDay(1, 5), 6)
  await loginInBrowser(page)

  // Account page: deleting a parcel asks for the scope; "This and future" cancels the rest. The parcel opened is
  // dated this month, today or earlier, so it stays (#44) and a second dialog asks again.
  await page.goto(`/accounts/${checking.id}`)
  await page.getByText(PHONE).first().click()
  await page.getByRole('button', { name: 'Delete', exact: true }).last().click()
  await confirmScope(page, 'This and future', '01-account-page-scope')
  const again = page.getByRole('dialog', { name: /^Delete \d+ installments\?$/ })
  await expect(again).toBeVisible()
  await screenshot(page, '01b-account-page-keeps-due-parcel')
  await again.getByRole('button', { name: /^Delete \d+$/ }).click()
  await expect.poll(async () => (await parcels(token, PHONE)).length).toBeLessThan(10)
  const phone = await parcels(token, PHONE)
  saveEvidence('01-phone-after-cancel.json', phone)
  expectTrue(phone)
  expect(phone.at(-1)!.total_installments).toBeLessThan(10)

  // Dashboard: the same prompt; "This one" removes the opened parcel only.
  await page.goto('/')
  await page.getByText(CHAIR).first().click()
  await page.getByRole('button', { name: 'Delete', exact: true }).last().click()
  await confirmScope(page, 'This one', '02-dashboard-scope')
  await expect.poll(async () => (await parcels(token, CHAIR)).length).toBe(2)
  const chair = await parcels(token, CHAIR)
  saveEvidence('02-chair-after-delete.json', chair)
  expect(chair.map((r) => r.installment_number)).toEqual([2, 3])
  expectTrue(chair)

  // "This and future" from parcel 2 leaves parcel 3, paid ahead, at its amount.
  await rest(token, 'PATCH', `/api/transactions/${bike[2].id}`, { status: 'posted' })
  await page.goto(WIDE)
  await page.getByPlaceholder('Search transactions...').fill(BIKE)
  await expect(page.getByText(BIKE)).toHaveCount(6)
  await page.getByText(BIKE).nth(4).click()
  await page.getByLabel('Amount', { exact: true }).fill('90')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await confirmScope(page, 'This and future', '03-edit-scope')
  await expect.poll(async () => (await parcels(token, BIKE))[1].amount).toBe('90.00')
  const bikeAfter = await parcels(token, BIKE)
  saveEvidence('03-bike-after-edit.json', bikeAfter)
  expect(bikeAfter.map((r) => r.amount)).toEqual(['100.00', '90.00', '100.00', '90.00', '90.00', '90.00'])
  expectTrue(bikeAfter)
  await page.reload()
  await page.getByPlaceholder('Search transactions...').fill(BIKE)
  await expect(page.getByText(BIKE)).toHaveCount(6)
  await screenshot(page, '04-bike-list', true)

  // The tooltip and MCP read the stored figures.
  // #26 made the badge a button that opens the purchase's list; it keeps the title.
  const badge = page.locator('button', { hasText: /^2\/6$/ }).first()
  expect(await badge.getAttribute('title')).toContain('6 charges totaling 560')
  const mcp = await mcpClient(token)
  const listed = (await mcp.call('list_transactions', { search: BIKE })) as { items: { amount: number }[] }
  saveEvidence('05-mcp-bike.json', listed)
  expect(listed.items.map((i) => i.amount).sort((a, b) => a - b)).toEqual([90, 90, 90, 90, 100, 100])
})
