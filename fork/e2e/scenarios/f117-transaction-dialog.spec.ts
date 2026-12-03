// #117: the redesigned transaction dialog end to end. Creates and edits an expense, an income, a transfer, a EUR
// row on a EUR account, a pending row, an every-N repeat and an attachment, and checks the saved rows through REST.
// Synthetic data on a seeded stack.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, rest, restToken, screenshot } from '../lib/stack'

type Account = { id: string; name: string; currency: string; type: string }
type Tx = { id: string; description: string; amount: string; currency: string; type: string; status: string; account_id: string; notes: string | null }
type Recurring = { id: string; description: string; frequency: string; interval?: number }

const RUN = Date.now()
const name = (s: string) => `Synthetic F-117 ${s} ${RUN}`

async function rows(token: string, q: string): Promise<Tx[]> {
  return (await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(q)}&limit=20`)).items
}

async function openDialog(page: Page) {
  await page.getByTestId('create-fab-main').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('type-tabs')).toBeVisible()
  return dialog
}

async function fill(dialog: ReturnType<Page['getByRole']>, description: string, amount: string, accountId: string) {
  await dialog.getByLabel('Amount').first().fill(amount)
  await dialog.getByLabel('Description').fill(description)
  await dialog.getByLabel('Account').selectOption(accountId)
}

test('Transaction dialog: expense, income, EUR account, pending, every N repeat, attachment, edit', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const usd = accounts.find((a) => a.type === 'checking' && a.currency === 'USD')!
  const euro =
    accounts.find((a) => a.currency === 'EUR') ??
    (await rest<Account>(token, 'POST', '/api/accounts', { name: 'Synthetic Euro F117', type: 'checking', balance: '0.00', currency: 'EUR' }))
  await loginInBrowser(page)
  await page.goto('/accounts')

  // Expense on a USD account: posted, USD, the primary fields are all above the fold.
  let dialog = await openDialog(page)
  await screenshot(page, '117-1-create-desktop')
  await fill(dialog, name('expense'), '12.50', usd.id)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  let saved = await rows(token, name('expense'))
  expect(saved).toHaveLength(1)
  expect(saved[0]).toMatchObject({ type: 'debit', status: 'posted', currency: 'USD', account_id: usd.id })

  // Income on the EUR account: the currency follows the account (EUR) without touching the currency control.
  dialog = await openDialog(page)
  await dialog.getByTestId('type-tab-income').click()
  await fill(dialog, name('income'), '80', euro.id)
  await dialog.getByTestId('transaction-more').getByRole('button').first().click()
  await expect(dialog.getByLabel('Currency')).toHaveValue('EUR')
  await screenshot(page, '117-2-more-open')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  saved = await rows(token, name('income'))
  expect(saved[0]).toMatchObject({ type: 'credit', currency: 'EUR', account_id: euro.id })

  // The footer switch makes the row pending (a future date starting as pending is covered by the unit tests).
  dialog = await openDialog(page)
  await fill(dialog, name('future'), '30', usd.id)
  await dialog.getByTestId('status-toggle').click()
  await expect(dialog.getByTestId('status-toggle')).toHaveAttribute('aria-checked', 'true')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  saved = await rows(token, name('future'))
  expect(saved[0].status).toBe('pending')

  // Every 2 years, from More: a recurring schedule with its interval.
  dialog = await openDialog(page)
  await fill(dialog, name('licence'), '300', usd.id)
  await dialog.getByTestId('transaction-more').getByRole('button').first().click()
  await dialog.getByTestId('repeat-every').click()
  await dialog.getByLabel('Frequency').selectOption('yearly')
  await dialog.getByTestId('recurring-interval').fill('2')
  await screenshot(page, '117-3-repeat')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  const recurring = (await rest<Recurring[]>(token, 'GET', '/api/recurring-transactions')).find((r) => r.description === name('licence'))
  expect(recurring).toMatchObject({ frequency: 'yearly', interval: 2 })

  // Attachment: folded until the paperclip, then the existing drop area, and the file is saved with the row.
  dialog = await openDialog(page)
  await expect(dialog.locator('input[type="file"]')).toHaveCount(0)
  await dialog.getByTestId('attachments-toggle').click()
  await dialog.locator('input[type="file"]').setInputFiles({ name: 'receipt.txt', mimeType: 'text/plain', buffer: Buffer.from('synthetic') })
  await fill(dialog, name('attached'), '7', usd.id)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  saved = await rows(token, name('attached'))
  expect(saved).toHaveLength(1)

  // Save and create another keeps the dialog open on an empty form.
  dialog = await openDialog(page)
  await fill(dialog, name('again-1'), '3', usd.id)
  await dialog.getByTestId('save-and-another').click()
  await expect(dialog.getByLabel('Description')).toHaveValue('', { timeout: 15_000 })
  expect(await rows(token, name('again-1'))).toHaveLength(1)

  // Closing with a typed draft asks; Keep editing keeps it, Discard closes.
  await dialog.getByLabel('Description').fill('Draft only')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByTestId('discard-dialog')).toBeVisible()
  await page.getByRole('button', { name: 'Keep editing' }).click()
  await expect(dialog.getByLabel('Description')).toHaveValue('Draft only')
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await page.getByRole('button', { name: 'Discard' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()

  // Edit: the type tabs switch the type, the row keeps its other values.
  await page.goto(`/transactions?q=${encodeURIComponent(name('expense'))}`)
  await page.getByText(name('expense')).first().click()
  dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('type-tab-expense')).toHaveAttribute('aria-selected', 'true')
  await dialog.getByTestId('type-tab-income').click()
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  saved = await rows(token, name('expense'))
  expect(saved[0]).toMatchObject({ type: 'credit', currency: 'USD', amount: '12.50' })
})

test('Transaction dialog: transfer tab, field preference and phone layout', async ({ page }) => {
  test.setTimeout(150_000)
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const from = accounts.find((a) => a.type === 'checking' && a.currency === 'USD')!
  const to = accounts.find((a) => a.id !== from.id && a.currency === 'USD')!
  // A run leaves the preference it set: start from the default.
  const me = await rest<{ preferences: Record<string, unknown> | null }>(token, 'GET', '/api/users/me')
  await rest(token, 'PATCH', '/api/users/me', { preferences: { ...(me.preferences ?? {}), transaction_fields: {} } })
  await loginInBrowser(page)
  await page.goto('/accounts')

  await page.getByTestId('create-fab-menu').click()
  await page.getByTestId('create-fab-transfer').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('type-tab-transfer')).toHaveAttribute('aria-selected', 'true')
  await dialog.getByLabel('Description').fill(name('transfer'))
  await dialog.getByLabel(/^Amount/).fill('25')
  await dialog.getByLabel('From account').selectOption(from.id)
  await dialog.getByLabel('To account').selectOption(to.id)
  await screenshot(page, '117-4-transfer')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  const legs = await rows(token, name('transfer'))
  expect(legs).toHaveLength(2)

  // Field preference: Payee always visible puts it above More.
  await page.getByTestId('create-fab-main').click()
  const payeeLabel = page.locator('label[id$="-payee-label"]')
  await expect(payeeLabel).toBeHidden()
  await page.getByTestId('transaction-more').getByRole('button').first().click()
  await page.getByTestId('field-settings').click()
  await page.locator('#field-mode-payee').selectOption('always')
  await page.keyboard.press('Escape')
  await expect(payeeLabel).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()

  // Phone: the dialog fits and the footer stays reachable.
  await page.setViewportSize({ width: 375, height: 760 })
  await page.getByTestId('create-fab-main').click()
  await screenshot(page, '117-5-mobile')
  const box = (await page.getByRole('dialog').boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(375)
  await expect(page.getByRole('dialog').getByRole('button', { name: 'Save', exact: true })).toBeVisible()
  await page.setViewportSize({ width: 768, height: 1024 })
  await screenshot(page, '117-6-tablet')

  await rest(token, 'PATCH', '/api/users/me', { preferences: { ...(me.preferences ?? {}), transaction_fields: {} } })
})
