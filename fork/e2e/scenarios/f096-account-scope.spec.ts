// #96: each view picks its own accounts, kept with the layouts. Balance flow and Spending by category on the
// dashboard and the Transactions page are independent; None fetches nothing; a Collection is a preset that is
// copied, never edited; nothing writes the available-balance setting or a Collection. Desktop and phone.
import { expect, test, type Page, type Request } from '@playwright/test'

import { loginInBrowser, rest, restToken, saveEvidence, screenshot, stack } from '../lib/stack'

type Account = { id: string; name: string; type: string; is_closed: boolean; include_in_available?: boolean }
type Collection = { id: string; name: string; account_ids: string[] }
type ScopeItem = { id: string; scope: { mode: string; account_ids?: string[] } }
type Layouts = { dashboard: unknown; reports: unknown; account_scopes?: ScopeItem[] }

const CHECKING = 'Synthetic Checking'
const SAVINGS = 'Synthetic Savings'
const CARD = 'Synthetic Card'
const GROUP = 'Synthetic f096 group'
const BALANCE_FLOW = 'dashboard:balance-flow'

async function forgetScopes(token: string) {
  const res = await fetch(`${stack.backend}/api/ui/layouts/account_scopes`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(res.status).toBe(204)
}

const accountIdsOf = (request: Request) => new URL(request.url()).searchParams.getAll('account_ids').sort()
const selector = (page: Page, viewId: string) => page.getByTestId(`account-scope-${viewId}`)

test('Per-view account selection: dashboard, Transactions, persistence, None guard, phone', async ({ page }) => {
  const token = await restToken()
  await forgetScopes(token)
  for (const old of (await rest<Collection[]>(token, 'GET', '/api/collections')).filter((c) => c.name === GROUP)) {
    await fetch(`${stack.backend}/api/collections/${old.id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  }
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const id = (name: string) => accounts.find((a) => a.name === name)!.id
  const group = await rest<Collection>(token, 'POST', '/api/collections', {
    name: GROUP,
    account_ids: [id(CHECKING), id(CARD)],
  })
  const before = {
    flags: Object.fromEntries(accounts.map((a) => [a.id, a.include_in_available])),
    collections: await rest<Collection[]>(token, 'GET', '/api/collections'),
  }

  try {
    await loginInBrowser(page)
    await page.goto('/')
    await expect(selector(page, BALANCE_FLOW)).toBeEnabled()
    await expect(selector(page, BALANCE_FLOW)).toContainText('All accounts')
    await expect(selector(page, 'dashboard:spending-by-category')).toContainText('All accounts')
    await screenshot(page, '96-1-desktop')

    // Untick the savings account in Balance flow: the chart asks for the other open accounts only.
    await selector(page, BALANCE_FLOW).click()
    await expect(page.getByRole('checkbox', { name: SAVINGS })).toBeChecked()
    await screenshot(page, '96-2-desktop')
    const flowRequest = page.waitForRequest((r) => r.url().includes('/api/dashboard/balance-history?') && accountIdsOf(r).length > 0)
    await page.getByRole('checkbox', { name: SAVINGS }).click()
    const asked = accountIdsOf(await flowRequest)
    expect(asked).not.toContain(id(SAVINGS))
    expect(asked).toContain(id(CHECKING))
    await expect(page.getByRole('checkbox', { name: SAVINGS })).not.toBeChecked()
    await screenshot(page, '96-3-desktop')

    // Saved server-side for that view only.
    await expect.poll(async () => (await rest<Layouts>(token, 'GET', '/api/ui/layouts')).account_scopes?.map((i) => i.id)).toEqual([BALANCE_FLOW])
    const saved = (await rest<Layouts>(token, 'GET', '/api/ui/layouts')).account_scopes![0]
    expect(saved.scope.mode).toBe('custom')
    expect(saved.scope.account_ids).not.toContain(id(SAVINGS))
    await expect(selector(page, 'dashboard:spending-by-category')).toContainText('All accounts')

    // None: nothing is fetched, the widget says so and offers all accounts back.
    let emptyListAsked = false
    page.on('request', (r) => {
      if (r.url().includes('/api/dashboard/balance-history') && !r.url().includes('months')) emptyListAsked ||= accountIdsOf(r).length === 0
    })
    await page.getByRole('button', { name: 'None', exact: true }).click()
    await page.keyboard.press('Escape')
    await expect(page.getByText('No accounts selected, so there is nothing to show.')).toBeVisible()
    await screenshot(page, '96-4-desktop')
    expect(emptyListAsked).toBe(false)

    // A Collection as preset: its accounts are ticked, the Collection is untouched.
    await selector(page, BALANCE_FLOW).click()
    await page.getByRole('button', { name: `Tick the accounts of ${GROUP}` }).click()
    await expect(page.getByRole('checkbox', { name: CHECKING })).toBeChecked()
    await expect(page.getByRole('checkbox', { name: CARD })).toBeChecked()
    await expect(page.getByRole('checkbox', { name: SAVINGS })).not.toBeChecked()
    await page.keyboard.press('Escape')

    // Remembered after a reload.
    await page.reload()
    await expect(selector(page, BALANCE_FLOW)).toContainText('2 of')

    // Transactions: Available, then the list asks for the available accounts only.
    await page.goto('/transactions')
    // #118: on Transactions the selector is inline (always on the page); the sentence says what it covers.
    const txSelector = page.getByTestId('account-scope-inline-transactions')
    const txLine = page.getByTestId('effective-scope-line')
    await expect(txSelector).toBeVisible()
    await expect(txLine).toContainText('All accounts')
    const listRequest = page.waitForRequest((r) => /\/api\/transactions\?/.test(r.url()) && accountIdsOf(r).length > 0)
    await txSelector.getByRole('button', { name: 'Available', exact: true }).click()
    const listed = accountIdsOf(await listRequest)
    expect(listed).toContain(id(CHECKING))
    expect(listed).not.toContain(id(CARD))
    await expect(txLine).toContainText('Available')
    await screenshot(page, '96-5-desktop')

    // Reset forgets the Transactions choice; Balance flow keeps its own.
    await txSelector.getByRole('button', { name: 'Reset' }).click()
    await expect(txLine).toContainText('All accounts')
    await expect.poll(async () => (await rest<Layouts>(token, 'GET', '/api/ui/layouts')).account_scopes?.map((i) => i.id)).toEqual([BALANCE_FLOW])

    // Phone: the selector opens as a bottom sheet.
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')
    await selector(page, BALANCE_FLOW).scrollIntoViewIfNeeded()
    await screenshot(page, '96-6-phone')
    await selector(page, BALANCE_FLOW).click()
    const sheet = page.getByRole('dialog', { name: 'Accounts in this view' })
    await expect(sheet).toBeVisible()
    await expect(sheet.getByRole('checkbox', { name: CHECKING })).toBeChecked()
    await screenshot(page, '96-7-phone')
    await page.keyboard.press('Escape')
    await page.goto('/transactions')
    // #142: on a phone the panel starts folded; opening it shows the selector.
    await expect(page.getByTestId('financial-context-toggle')).toBeVisible()
    const panelToggle = page.getByTestId('financial-context-toggle')
    if ((await panelToggle.getAttribute('aria-expanded')) !== 'true') await panelToggle.click()
    await expect(page.getByTestId('account-scope-inline-transactions')).toBeVisible()
    await screenshot(page, '96-8-phone')

    // Nothing but the views' own entries changed.
    const after = {
      accounts: await rest<Account[]>(token, 'GET', '/api/accounts'),
      collections: await rest<Collection[]>(token, 'GET', '/api/collections'),
      layouts: await rest<Layouts>(token, 'GET', '/api/ui/layouts'),
    }
    saveEvidence('96.rest.json', { before, after })
    expect(Object.fromEntries(after.accounts.map((a) => [a.id, a.include_in_available]))).toEqual(before.flags)
    expect(after.collections).toEqual(before.collections)
  } finally {
    await forgetScopes(token)
    await fetch(`${stack.backend}/api/collections/${group.id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } })
  }
})
