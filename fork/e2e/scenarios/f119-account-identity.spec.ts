// #119: an account's own icon and colour. Set in the account form, shown on the accounts page, in the account
// selector and in the ledger; old accounts look as before; REST and MCP read and set it; balances never move.
// Synthetic data only, on two accounts named for this run, removed at the end.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Account = { id: string; name: string; icon: string | null; color: string | null; current_balance: number }

test('#119 account identity: form, tile everywhere, REST and MCP, balances unchanged', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const run = `F-119 ${Date.now()}`
  const created: string[] = []
  try {
    const make = async (name: string, extra: Record<string, unknown> = {}) => {
      const a = await rest<Account>(token, 'POST', '/api/accounts', { name, type: 'checking', balance: '300.00', currency: 'USD', ...extra })
      created.push(a.id)
      return a
    }
    const plain = await make(`Synthetic ${run} Plain`)
    const styled = await make(`Synthetic ${run} Styled`, { icon: 'piggy-bank', color: '#0f766e' })
    expect(styled.color).toBe('#0F766E')
    const read = (id: string) => rest<Account>(token, 'GET', `/api/accounts/${id}`)
    expect(await read(plain.id)).toMatchObject({ icon: null, color: null })
    const balanceBefore = (await read(plain.id)).current_balance

    // Accounts page: the plain account keeps the type tile, the styled one shows its colour.
    await loginInBrowser(page)
    await page.goto('/accounts')
    const tile = (name: string) => page.locator('div.group', { hasText: name }).first().locator('div.rounded-lg').first()
    await expect(tile(`${run} Styled`)).toHaveCSS('background-color', 'rgb(15, 118, 110)')
    await expect(tile(`${run} Plain`)).not.toHaveCSS('background-color', 'rgb(15, 118, 110)')

    // Form: choose Rose for the plain account; only the colour is sent.
    await page.locator('div.group', { hasText: `${run} Plain` }).first().getByRole('button', { name: 'Edit' }).click({ force: true })
    await page.getByRole('radio', { name: 'Rose' }).click()
    await expect(page.getByRole('radio', { name: 'Rose' })).toBeChecked()
    await screenshot(page, '119-1-form-desktop')
    const patched = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.url().includes(`/api/accounts/${plain.id}`))
    await page.getByRole('button', { name: 'Save' }).click()
    const sent = (await patched).request().postDataJSON()
    expect(sent.color).toBe('#BE123C')
    expect('icon' in sent).toBe(false)
    const after = await read(plain.id)
    saveEvidence('f119-after-form.rest.json', after)
    expect(after).toMatchObject({ icon: null, color: '#BE123C' })
    expect(after.current_balance).toBe(balanceBefore)

    // Selector and ledger show the tile (inline selector once #118 is in; the popover otherwise).
    await page.goto('/transactions?view=ledger')
    await page.waitForLoadState('networkidle')
    await screenshot(page, '119-2-ledger-desktop')

    // REST and MCP: read, preview writes nothing, apply sets, an empty value clears.
    const mcp = await mcpClient(token)
    const listed = (await mcp.call('list_accounts', {})) as { items: { id: string; icon: string | null; color: string | null }[] }
    expect(listed.items.find((i) => i.id === styled.id)).toMatchObject({ icon: 'piggy-bank', color: '#0F766E' })
    const preview = (await mcp.call('propose_set_account_appearance', { account_id: plain.id, icon: 'wallet' })) as { changes: Record<string, string> }
    expect(preview.changes).toEqual({ icon: 'wallet' })
    expect((await read(plain.id)).icon).toBeNull()
    await mcp.call('propose_set_account_appearance', { account_id: plain.id, icon: 'wallet', apply: true })
    expect((await read(plain.id)).icon).toBe('wallet')
    await mcp.call('propose_set_account_appearance', { account_id: plain.id, icon: '', color: '', apply: true })
    expect(await read(plain.id)).toMatchObject({ icon: null, color: null })
    expect((await read(plain.id)).current_balance).toBe(balanceBefore)
    const bad = await fetch(`http://127.0.0.1:18000/api/accounts/${plain.id}`, {
      method: 'PATCH', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ color: 'teal' }),
    })
    expect(bad.status).toBe(422)

    // Phone: the form's palette wraps inside the dialog.
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/accounts')
    await page.locator('div.group', { hasText: `${run} Styled` }).first().getByRole('button').last().click()
    await page.getByRole('menuitem', { name: 'Edit' }).click()
    await expect(page.getByTestId('account-appearance')).toBeVisible()
    await screenshot(page, '119-3-form-phone')
  } finally {
    for (const id of created) await rest(token, 'DELETE', `/api/accounts/${id}`).catch(() => undefined)
  }
})
