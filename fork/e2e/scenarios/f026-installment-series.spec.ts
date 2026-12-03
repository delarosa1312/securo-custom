// #26: one installment purchase as a series. MCP creates it, edits "this and future" and posts a parcel; REST and MCP
// list every parcel with installments_of; on screen the n/N badge and the edit dialog's "See all 5 installments" open
// the list of parcels, and a row opens that parcel (Q42). Its own synthetic purchase, so the seeded data is untouched.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string }
type Tx = {
  id: string
  date: string
  amount: string | number
  status: string
  installment_number: number | null
  total_installments: number | null
}

const LAMP = 'Synthetic F-026 Lamp'
const WIDE = '/transactions?from=2020-01-01&to=2030-12-31'

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function monthDay(offset: number, day: number): string {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() + offset, day))
}

/** The n/N badge of this spec's purchase: the nearest ancestor of its description that holds a badge, so another
 * purchase on the same page (other specs share the stack) is never clicked. */
function lampBadge(page: Page) {
  return page
    .getByText(LAMP)
    .first()
    .locator('xpath=ancestor::*[.//button[contains(@aria-label, "see all 5 installments")]][1]')
    .getByRole('button', { name: /, see all 5 installments of this purchase$/ })
}

async function screenshot(page: Page, name: string, fullPage = false) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name, fullPage)
}

const byNumber = (rows: Tx[]) => [...rows].sort((a, b) => (a.installment_number ?? 0) - (b.installment_number ?? 0))

test('Installment series: MCP writes, REST and MCP list every parcel, the badge and the edit dialog open the list', async ({ page }) => {
  test.setTimeout(180_000)
  const token = await restToken()
  const mcp = await mcpClient(token)
  const card = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.type === 'credit_card')!
  const search = await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(LAMP)}&limit=50`)
  expect(search.items, 'run on a freshly seeded stack').toEqual([])

  // 1. MCP: preview, then apply, a purchase of 5 x 80.00 whose first parcel was last month.
  const ask = { account_id: card.id, description: LAMP, amount: 80, installments: 5, date: monthDay(-1, 10) }
  const preview = (await mcp.call('propose_create_installments', ask)) as { parcels?: unknown[]; applied?: boolean }
  saveEvidence('01-mcp-create-preview.json', preview)
  expect(preview.applied).not.toBe(true)
  const created = (await mcp.call('propose_create_installments', { ...ask, apply: true })) as { created_ids: string[] }
  saveEvidence('02-mcp-create-applied.json', created)
  expect(created.created_ids).toHaveLength(5)
  const first = created.created_ids[0]

  // 2. REST and MCP list the same five parcels from any one of them.
  const viaRest = byNumber((await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?installments_of=${created.created_ids[3]}&limit=50`)).items)
  const viaMcp = byNumber(((await mcp.call('list_transactions', { installments_of: first, limit: 50 })) as { items: Tx[] }).items)
  saveEvidence('03-listed.json', { viaRest, viaMcp })
  expect(viaRest.map((r) => r.id)).toEqual(viaMcp.map((r) => r.id))
  expect(viaRest.map((r) => `${r.installment_number}/${r.total_installments} ${r.status}`)).toEqual([
    '1/5 posted', '2/5 pending', '3/5 pending', '4/5 pending', '5/5 pending',
  ])

  // 3. MCP: "this and future" from 3/5 changes the amount of 3, 4 and 5; then 2/5 is posted today.
  const id3 = viaRest[2].id
  const update = { transaction_id: id3, apply_to: 'future', amount: 70 }
  saveEvidence('04-mcp-update-preview.json', await mcp.call('propose_update_installments', update))
  saveEvidence('05-mcp-update-applied.json', await mcp.call('propose_update_installments', { ...update, apply: true }))
  saveEvidence('06-mcp-post.json', await mcp.call('propose_post_installment', { transaction_id: viaRest[1].id, apply: true }))
  const after = byNumber((await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?installments_of=${first}&limit=50`)).items)
  saveEvidence('07-after.json', after)
  expect(after.map((r) => `${Number(r.amount).toFixed(2)} ${r.status}`)).toEqual([
    '80.00 posted', '80.00 posted', '70.00 pending', '70.00 pending', '70.00 pending',
  ])
  expect(after[1].date).toBe(iso(new Date()))

  // 4. Screen: the badge opens the list, not the row.
  await loginInBrowser(page)
  await page.goto(WIDE)
  await page.getByPlaceholder('Search transactions...').fill(LAMP)
  await expect(page.getByText(LAMP)).toHaveCount(5)
  await lampBadge(page).click()
  const list = page.getByRole('dialog', { name: `${LAMP}: 5 installments` })
  await expect(list).toBeVisible()
  await expect(list.getByRole('list', { name: 'Installments' }).getByRole('button')).toHaveCount(5)
  await expect(list.getByTestId('installment-series-summary')).toContainText(/Posted\s*2 · .*160\.00/)
  // #86: pending parcels are split by date; 3/5 to 5/5 are all after today.
  await expect(list.getByTestId('installment-series-summary')).toContainText(/Due or overdue\s*0 · .*0\.00/)
  await expect(list.getByTestId('installment-series-summary')).toContainText(/Still to come\s*3 · .*210\.00/)
  await screenshot(page, '01-series-list')

  // 5. A row opens that parcel; its edit dialog says where it sits and opens the list again.
  await list.getByRole('button', { name: /^4\/5/ }).click()
  const edit = page.getByRole('dialog', { name: 'Edit' })
  await expect(edit.getByText(/Installment 4 of 5 · .*370\.00 total/)).toBeVisible()
  await screenshot(page, '02-edit-dialog-link')
  await edit.getByRole('button', { name: 'See all 5 installments' }).click()
  await expect(page.getByRole('dialog', { name: `${LAMP}: 5 installments` })).toBeVisible()
  await expect(page.getByRole('dialog', { name: `${LAMP}: 5 installments` }).locator('[aria-current="true"]')).toContainText('4/5')
  await screenshot(page, '03-list-from-edit-dialog')
  await page.keyboard.press('Escape')

  // 6. The account page's badge opens the same list (its default dates hold this month's parcel, 2/5).
  await page.goto(`/accounts/${card.id}`)
  await lampBadge(page).click()
  await expect(page.getByRole('dialog', { name: `${LAMP}: 5 installments` })).toBeVisible()
  await screenshot(page, '04-account-page-list')
})
