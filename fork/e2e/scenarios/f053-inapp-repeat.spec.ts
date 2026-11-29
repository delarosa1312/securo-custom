// #53: the in-app chat card records a refund through the checked create. The second card for the same refund sees
// it in its preview, the checked create refuses the exact repeat (409, the row found) and records a second one only
// when asked ("Add anyway" sends the rows it showed; a third click on the same card is refused again). The screens'
// POST /api/transactions still takes an identical row.
// The card itself needs an LLM, which the stack has not: its component tests cover it. Synthetic refund on the card.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture, stack } from '../lib/stack'

type Account = { id: string; type: string; currency: string; current_balance: number }
type Tx = { id: string; description: string; amount: string; type: string }
type Recorded = { id: string; date: string; description: string; amount: number }
type Preview = { already_recorded?: Recorded[]; similar_recorded?: Recorded[]; applied?: boolean }

const REFUND = 'Refund Synthetic F-053 Appliance 1/4'

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

async function screenshot(page: Page, name: string) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name)
}

async function rows(token: string): Promise<Tx[]> {
  return (await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(REFUND)}&limit=100`)).items
}

/** What the card's Apply sends, with the status code and body as the card sees them. */
async function cardApply(token: string, body: unknown, acknowledged: string[] = []) {
  const query = acknowledged.map((id) => `acknowledged=${id}`).join('&')
  const res = await fetch(
    `${stack.backend}/api/transactions/create-checked${query ? `?${query}` : ''}`,
    { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
  )
  return { status: res.status, body: await res.json() }
}

test('In-app card: a repeated refund is flagged, refused, and recorded again only when confirmed', async ({ page }) => {
  test.setTimeout(120_000)
  const token = await restToken()
  const mcp = await mcpClient(token)
  const card = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.type === 'credit_card')!
  expect(await rows(token), 'run on a freshly seeded stack').toEqual([])
  const body = { description: REFUND, amount: 75.04, currency: card.currency, type: 'credit', date: iso(new Date()), account_id: card.id }
  const ask = { description: REFUND, amount: 75.04, type: 'credit', account_id: card.id }
  const balanceBefore = card.current_balance

  // 1. The first card: its preview finds nothing, and Apply records the refund.
  const firstPreview = (await mcp.call('propose_create_transaction', ask)) as Preview
  expect(firstPreview.already_recorded).toBeUndefined()
  const first = await cardApply(token, body)
  expect(first.status).toBe(201)

  // 2. The second card for the same refund: its preview lists the row (the card shows "Already recorded").
  const secondPreview = (await mcp.call('propose_create_transaction', ask)) as Preview
  saveEvidence('01-second-preview.json', secondPreview)
  expect(secondPreview.already_recorded?.map((r) => r.id)).toEqual([first.body.id])

  // 3. Apply without confirming (a card made before the first was applied): refused, nothing written.
  const refused = await cardApply(token, body)
  saveEvidence('02-refused.json', refused)
  expect(refused.status).toBe(409)
  expect(refused.body.detail.code).toBe('already_recorded')
  expect(refused.body.detail.already_recorded.map((r: Recorded) => r.id)).toEqual([first.body.id])
  expect(await rows(token)).toHaveLength(1)

  // 4. "Add anyway" with the row the card showed: a second identical refund.
  const confirmed = await cardApply(token, body, [first.body.id])
  expect(confirmed.status).toBe(201)
  expect(await rows(token)).toHaveLength(2)

  // 5. The same card clicked again: the copy it just made was not shown, so it is refused.
  const again = await cardApply(token, body, [first.body.id])
  expect(again.status).toBe(409)
  expect(await rows(token)).toHaveLength(2)

  // 6. The screens' create is unchanged: an identical row is taken without a question.
  await rest(token, 'POST', '/api/transactions', body)
  const after = await rows(token)
  saveEvidence('03-rows.json', after)
  expect(after).toHaveLength(3)
  const cardAfter = (await rest<Account[]>(token, 'GET', '/api/accounts')).find((a) => a.id === card.id)!
  expect(Math.round((cardAfter.current_balance - balanceBefore) * 100)).toBe(3 * 7504)

  // MCP reads the same three rows, and the Transactions page lists them.
  const listed = (await mcp.call('list_transactions', { search: REFUND })) as { items: { id: string }[] }
  expect(listed.items.map((i) => i.id).sort()).toEqual(after.map((r) => r.id).sort())
  await loginInBrowser(page)
  await page.goto('/transactions')
  await page.getByPlaceholder('Search transactions...').fill(REFUND)
  await expect(page.getByText(REFUND)).toHaveCount(3)
  await screenshot(page, '04-three-refunds')
})
