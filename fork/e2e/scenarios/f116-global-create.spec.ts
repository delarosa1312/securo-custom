// #116: the global create button opens the one transaction dialog (expense by default, income from the menu), the
// transfer form from the menu, and the command palette opens the same dialog. Synthetic data on a seeded stack.
import { expect, test } from '@playwright/test'

import { loginInBrowser, rest, restToken, screenshot } from '../lib/stack'

type Tx = { id: string; description: string; amount: string; type: string }
const INCOME = `Synthetic F-116 Refund ${Date.now()}`

test('Global create: expense, income, transfer and palette open the same dialogs on any page', async ({ page }) => {
  test.setTimeout(150_000)
  const token = await restToken()
  await loginInBrowser(page)

  for (const path of ['/', '/accounts', '/reports']) {
    await page.goto(path)
    await expect(page.getByTestId('create-fab')).toBeVisible()
  }

  // Main click: the dialog as an expense, type changeable.
  await page.goto('/accounts')
  await page.getByTestId('create-fab-main').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('type-tab-expense')).toHaveAttribute('aria-selected', 'true')
  await screenshot(page, '116-1-expense-desktop')
  await dialog.getByTestId('type-tab-income').click()
  await expect(dialog.getByTestId('type-tab-income')).toHaveAttribute('aria-selected', 'true')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Discard' }).click() // the type was changed, so closing asks first
  await expect(dialog).toBeHidden()

  // Menu by keyboard: income, and the row is saved as income.
  await page.getByTestId('create-fab-menu').focus()
  await page.keyboard.press('Enter')
  await page.screenshot({ path: `${process.env.FORK_E2E_OUT ?? 'results'}/116-2-menu.png` })
  await page.getByTestId('create-fab-income').click()
  await expect(dialog.getByTestId('type-tab-income')).toHaveAttribute('aria-selected', 'true')
  await dialog.getByLabel('Description').fill(INCOME)
  await dialog.getByLabel('Amount').first().fill('12.50')
  await dialog.getByLabel('Account').selectOption({ index: 1 })
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  const saved = (await rest<{ items: Tx[] }>(token, 'GET', `/api/transactions?q=${encodeURIComponent(INCOME)}&limit=10`)).items
  expect(saved).toHaveLength(1)
  expect(saved[0].type).toBe('credit')

  // Transfer: its own form, from the menu.
  await page.getByTestId('create-fab-menu').click()
  await page.getByTestId('create-fab-transfer').click()
  await expect(page.getByRole('dialog').getByTestId('type-tab-transfer')).toHaveAttribute('aria-selected', 'true')
  await screenshot(page, '116-3-transfer')
  await page.keyboard.press('Escape')

  // Command palette: "New transaction" opens the same dialog, no ?new=1.
  await page.keyboard.press('Control+k')
  await page.getByPlaceholder('What are you looking for?').fill('new transaction')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog').getByTestId('type-tab-expense')).toHaveAttribute('aria-selected', 'true')
  expect(page.url()).not.toContain('new=1')
  await page.keyboard.press('Escape')
})

test('Global create on a phone: the button is reachable and inside the screen', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 760 })
  await loginInBrowser(page)
  await page.goto('/transactions')
  const fab = page.getByTestId('create-fab')
  await expect(fab).toBeVisible()
  const box = (await fab.boundingBox())!
  expect(box.x + box.width).toBeLessThanOrEqual(375)
  expect(box.y + box.height).toBeLessThanOrEqual(760)
  await screenshot(page, '116-4-mobile')
  await page.getByTestId('create-fab-main').click()
  await expect(page.getByRole('dialog').getByTestId('type-tab-expense')).toHaveAttribute('aria-selected', 'true')
  await screenshot(page, '116-5-mobile-dialog')
})
