// #151: one person, two workspaces, each with its own primary currency. The seed workspace stays USD, a second one
// is BRL; the screen, REST and MCP (one token per workspace) report their own; changing the second one to EUR and
// back changes nothing in the first and a BRL 6,000.00 to EUR 1,000.00 transfer keeps its exchanged amount.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Workspace = { id: string; name: string }
type Prefs = { preferences: { currency_display: string } }
type Leg = { type: string; amount: number | string; amount_primary: number | string | null }

const money = (value: number | string | null) => (value === null ? null : Number(value).toFixed(2))

test('Primary currency per workspace: screen, REST, MCP and a transfer', async ({ page }) => {
  const token = await restToken()
  const [seedWs] = await rest<Workspace[]>(token, 'GET', '/api/workspaces')
  const biz = await rest<Workspace>(token, 'POST', '/api/workspaces', {
    name: `Synthetic Business ${Date.now()}`, kind: 'business', default_currency: 'BRL', self_membership: true,
  })
  const currencyOf = async (ws: Workspace) =>
    (await rest<Prefs>(token, 'GET', '/api/users/me', undefined, ws.id)).preferences.currency_display
  const setCurrency = (ws: Workspace, code: string) =>
    rest(token, 'PATCH', `/api/workspaces/${ws.id}`, { default_currency: code }, ws.id)

  // REST: each workspace answers with its own currency.
  expect(await currencyOf(seedWs)).toBe('USD')
  expect(await currencyOf(biz)).toBe('BRL')

  // MCP: one token per workspace.
  for (const [ws, code] of [[seedWs, 'USD'], [biz, 'BRL']] as const) {
    const mcp = await mcpClient(token, ws.id)
    const result = await mcp.call('get_available_balance', {})
    expect(result.primary_currency, `MCP in ${ws.name}`).toBe(code)
  }

  // Screen: switching workspace switches the currency shown, without a reload.
  await loginInBrowser(page)
  await page.goto('/')
  await expect(page.locator('body')).not.toContainText('R$')
  await screenshot(page, 'seed-workspace-usd')
  await page.getByRole('button', { name: seedWs.name }).click()
  await page.getByRole('menuitem', { name: biz.name }).click()
  await expect(page.locator('body')).toContainText('R$')
  await screenshot(page, 'business-workspace-brl')

  // A transfer of BRL 6,000.00 that arrives as EUR 1,000.00 in the business workspace.
  const make = (name: string, currency: string) =>
    rest<{ id: string }>(token, 'POST', '/api/accounts', { name, type: 'checking', balance: 0, currency }, biz.id)
  const brl = await make('Synthetic BRL', 'BRL')
  const eur = await make('Synthetic EUR', 'EUR')
  await rest(token, 'POST', '/api/transactions/transfer', {
    from_account_id: brl.id, to_account_id: eur.id, amount: 6000, destination_amount: 1000,
    date: '2026-03-10', description: 'Synthetic exchange',
  }, biz.id)
  const legs = async () =>
    (await rest<{ items: Leg[] } | Leg[]>(token, 'GET', '/api/transactions?page_size=100', undefined, biz.id)) as any
  const pair = async () => {
    const body = await legs()
    const items: (Leg & { description: string })[] = Array.isArray(body) ? body : body.items
    return items.filter((t) => t.description === 'Synthetic exchange')
  }
  const seedBefore = await rest(token, 'GET', '/api/dashboard/summary', undefined, seedWs.id)
  let rows = await pair()
  expect(rows.map((r) => money(r.amount_primary))).toEqual(['6000.00', '6000.00'])

  for (const code of ['EUR', 'BRL']) {
    await setCurrency(biz, code)
    rows = await pair()
    const values = rows.map((r) => money(r.amount_primary))
    expect(new Set(values).size, `both legs read one amount in ${code}`).toBe(1)
    expect(values[0]).toBe(code === 'EUR' ? '1000.00' : '6000.00')
    expect(await currencyOf(seedWs), `seed workspace after ${code}`).toBe('USD')
  }
  expect(await rest(token, 'GET', '/api/dashboard/summary', undefined, seedWs.id)).toEqual(seedBefore)
  saveEvidence('transfer-legs', rows)
  saveEvidence('seed-summary', seedBefore)
})
