// #122: the Unused filter, merging a category (what moves, the forecast exclusion and a provision kept, the old one
// hidden not deleted), normalizing imported tags (preview, apply, idempotent, notes kept), REST and MCP alike.
// Its own synthetic rows.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot as capture } from '../lib/stack'

type Account = { id: string; currency: string }
type Category = { id: string; name: string; is_hidden: boolean }
type Tx = { id: string; category_id: string | null; notes: string | null }
type Settings = { excluded_category_ids: string[] }

const SRC = 'Synthetic F-122 Source'
const DST = 'Synthetic F-122 Target'
const IDLE = 'Synthetic F-122 Idle'
const MARKER = 'Tags (Meu Dinheiro): ["trip 2025", "work"]'

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
async function screenshot(page: Page, name: string) {
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== 'running'))
  await capture(page, name, false)
}

test('#122: unused filter, merge keeps everything, tags normalize', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const account = (await rest<Account[]>(token, 'GET', '/api/accounts'))[0]
  const existing = await rest<Category[]>(token, 'GET', '/api/categories?include_hidden=true')
  expect(existing.filter((c) => c.name.startsWith('Synthetic F-122')), 'run on a freshly seeded stack').toEqual([])
  const make = (name: string) => rest<Category>(token, 'POST', '/api/categories', { name, icon: 'circle', color: '#0EA5E9' })
  const [src, dst, idle] = [await make(SRC), await make(DST), await make(IDLE)]
  const today = new Date()
  const tx = await rest<Tx>(token, 'POST', '/api/transactions', {
    account_id: account.id, category_id: src.id, description: 'Synthetic F-122 lunch', amount: '25.00',
    date: iso(today), type: 'debit', currency: account.currency, status: 'posted',
  })
  await rest(token, 'POST', '/api/recurring-transactions', {
    account_id: account.id, category_id: src.id, description: 'Synthetic F-122 provision', amount: '100.00',
    currency: account.currency, type: 'debit', frequency: 'monthly', day_of_month: 1,
    start_date: iso(new Date(today.getFullYear(), today.getMonth(), 1)), is_provision: true,
  })
  const before = await rest<Settings>(token, 'GET', '/api/forecast/settings')
  await rest(token, 'PUT', '/api/forecast/settings', { method: 'securo', excluded_category_ids: [...before.excluded_category_ids, src.id] })

  // The Unused filter lists only what nothing uses.
  await loginInBrowser(page)
  await page.goto('/categories')
  await expect(page.getByText(SRC)).toBeVisible()
  await page.getByRole('button', { name: 'Unused', exact: true }).click()
  await expect(page.getByText(IDLE)).toBeVisible()
  await expect(page.getByText(SRC)).toHaveCount(0)
  await screenshot(page, 'f122-1-unused')
  await page.getByRole('button', { name: /^Unused only/ }).click()

  // Merge: the preview names what moves; nothing is written until the button.
  const row = page.getByText(SRC, { exact: true }).locator('xpath=ancestor::div[contains(@class,"border-b")][1]')
  await row.getByRole('button', { name: 'Merge into another category' }).click()
  const dialog = page.getByRole('dialog', { name: `Merge ${SRC}` })
  await dialog.getByRole('button', { name: /Select category/ }).click()
  await page.getByRole('option', { name: DST }).click()
  await expect(dialog.getByText('Provisions')).toBeVisible()
  await expect(dialog.getByText('Forecast exclusions')).toBeVisible()
  await expect(dialog.getByText('Transactions', { exact: true })).toBeVisible()
  await screenshot(page, 'f122-2-merge-preview')
  expect((await rest<Tx[]>(token, 'GET', `/api/transactions?q=Synthetic%20F-122%20lunch`) as unknown as { items: Tx[] }).items[0].category_id).toBe(src.id)
  await dialog.getByRole('button', { name: 'Merge and hide' }).click()
  await expect(dialog).toHaveCount(0)

  const moved = (await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=Synthetic%20F-122%20lunch`)).items[0]
  expect(moved.category_id).toBe(dst.id)
  const settings = await rest<Settings>(token, 'GET', '/api/forecast/settings')
  expect(settings.excluded_category_ids).toContain(dst.id)
  expect(settings.excluded_category_ids).not.toContain(src.id)
  const all = await rest<Category[]>(token, 'GET', '/api/categories?include_hidden=true')
  expect(all.find((c) => c.id === src.id)?.is_hidden).toBe(true)
  const provision = (await rest<{ description: string; category_id: string }[]>(token, 'GET', '/api/recurring-transactions'))
    .find((r) => r.description === 'Synthetic F-122 provision')
  expect(provision?.category_id).toBe(dst.id)

  // MCP: the same preview, and an archived, empty source is refused.
  const mcp = await mcpClient(token)
  const usage = (await mcp.call('list_category_usage', { unused_only: true })) as { items: { id: string }[] }
  expect(usage.items.map((i) => i.id)).toContain(idle.id)
  const again = (await mcp.call('propose_merge_categories', { source_id: src.id, target_id: dst.id })) as { error?: string }
  expect(again.error).toBeTruthy()
  saveEvidence('01-mcp.json', { usage, again })

  // Tags: the marker line becomes hashtags after a preview; the notes stay; a second run does nothing.
  const notes = `Synthetic F-122 trip #work\n${MARKER}`
  const tagged = await rest<Tx>(token, 'POST', '/api/transactions', {
    account_id: account.id, description: 'Synthetic F-122 tagged', amount: '12.00', date: iso(today), type: 'debit',
    currency: account.currency, status: 'posted', notes,
  })
  await page.goto('/categories')
  await page.getByRole('button', { name: 'Normalize tags' }).click()
  const tags = page.getByRole('dialog', { name: 'Normalize imported tags' })
  await expect(tags.getByText('Synthetic F-122 tagged')).toBeVisible()
  await expect(tags.getByText('Adds #trip-2025')).toBeVisible()
  await screenshot(page, 'f122-3-tags-preview')
  expect((await rest<Tx>(token, 'GET', `/api/transactions/${tagged.id}`)).notes).toBe(notes)
  await tags.getByRole('button', { name: /^Add tags to/ }).click()
  await expect(tags.getByText(/No imported tags left to convert/)).toBeVisible()
  const after = (await rest<Tx>(token, 'GET', `/api/transactions/${tagged.id}`)).notes ?? ''
  expect(after.startsWith(notes)).toBe(true)
  expect(after).toContain('#trip-2025')
  expect(after.match(/#work/g)).toHaveLength(1) // not added twice
  const preview = (await mcp.call('propose_migrate_imported_tags', {})) as { to_change: number }
  expect(preview.to_change).toBe(0)
  const listed = (await mcp.call('list_tags', {})) as { items: { tag: string }[] }
  expect(listed.items.map((i) => i.tag)).toContain('#trip-2025')
  void tx
})
