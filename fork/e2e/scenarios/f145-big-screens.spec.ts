// #145: big screens. The width toggle per page (remembered per user), Transactions without a cut column at 1920,
// the draggable context panel, full account names on the dashboard, the Rules condition wrapping. Synthetic data.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, screenshot } from '../lib/stack'

const mainBox = (page: Page) => page.locator('main > div:last-child').evaluate((el) => el.getBoundingClientRect().width)

async function setToggle(page: Page, want: 'full' | 'box') {
  const toggle = page.getByTestId('page-width-toggle')
  const pressed = (await toggle.getAttribute('aria-pressed')) === 'true'
  if (pressed !== (want === 'full')) {
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-pressed', String(want === 'full'))
  }
}

test('#145 full width toggle, transactions, panel, dashboard, rules', async ({ page }) => {
  test.setTimeout(240_000)
  await page.setViewportSize({ width: 1920, height: 1080 })
  await loginInBrowser(page)

  for (const size of [{ width: 1920, height: 1080 }, { width: 1440, height: 900 }]) {
    await page.setViewportSize(size)
    for (const [route, name, defaultFull] of [['/', 'dashboard', true], ['/transactions', 'transactions', true], ['/budgets', 'budgets', true], ['/rules', 'rules', false]] as const) {
      await page.goto(route)
      await page.waitForLoadState('networkidle')
      const toggle = page.getByTestId('page-width-toggle')
      await expect(toggle).toHaveAttribute('aria-pressed', String(defaultFull))
      await screenshot(page, `${size.width}-${name}-${defaultFull ? 'full' : 'box'}`)
      await setToggle(page, defaultFull ? 'box' : 'full')
      // The box is 80rem, so it grows with the Text size setting (#146).
      const boxPx = (80 * (await page.evaluate(() => parseFloat(getComputedStyle(document.documentElement).fontSize))))
      expect(Math.round(await mainBox(page))).toBeLessThanOrEqual(defaultFull ? boxPx : size.width)
      if (!defaultFull && size.width > 1500) expect(await mainBox(page)).toBeGreaterThan(boxPx + 20)
      await screenshot(page, `${size.width}-${name}-${defaultFull ? 'box' : 'full'}`)
      await setToggle(page, defaultFull ? 'full' : 'box') // leave the user as found
    }
  }

  // Remembered per user: survives a reload.
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.goto('/rules')
  await setToggle(page, 'full')
  await page.reload()
  await expect(page.getByTestId('page-width-toggle')).toHaveAttribute('aria-pressed', 'true')
  await setToggle(page, 'box')

  // Transactions full width, at 1920 and 1440: no column cut (the table's scroll box has nothing to scroll).
  for (const size of [{ width: 1920, height: 1080 }, { width: 1440, height: 900 }]) {
    // The size is the page's own: the app reserves the scrollbar's space beside it (scrollbar-gutter), shown or not.
    const gutter = await page.evaluate(() => Math.round(window.innerWidth - document.body.getBoundingClientRect().width))
    await page.setViewportSize({ width: size.width + gutter, height: size.height })
    await page.goto('/transactions')
    await page.waitForLoadState('networkidle')
    // The Amount header is the last cell: it must end inside the table's scroll box (nothing hidden to its right).
    const cut = await page.locator('table', { hasText: 'Amount' }).first().evaluate((table) => {
      const box = table.parentElement!.getBoundingClientRect()
      const last = table.querySelector('thead th:last-child')!.getBoundingClientRect()
      return Math.round(last.right - box.right) + (table.parentElement!.scrollLeft > 0 ? 1000 : 0)
    })
    const scrollable = await page.locator('table', { hasText: 'Amount' }).first().evaluate((t) => t.getBoundingClientRect().width - t.parentElement!.clientWidth)
    expect(cut, `cut at ${size.width}`).toBeLessThanOrEqual(1)
    expect(scrollable, `table wider than its box at ${size.width}`).toBeLessThanOrEqual(1)
  }
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.goto('/transactions')
  await page.waitForLoadState('networkidle')

  // Panel: wider by default on a big window, drag changes it, double click resets.
  const panel = page.getByTestId('transactions-context-panel')
  const w0 = (await panel.boundingBox())!.width
  expect(w0).toBeGreaterThan(330)
  const handle = page.getByTestId('context-panel-resize')
  const hb = (await handle.boundingBox())!
  await page.mouse.move(hb.x + hb.width / 2, hb.y + 40)
  await page.mouse.down()
  await page.mouse.move(hb.x + hb.width / 2 + 100, hb.y + 40, { steps: 5 })
  await page.mouse.up()
  const w1 = (await panel.boundingBox())!.width
  expect(w1).toBeGreaterThan(w0 + 60)
  await page.reload()
  await page.waitForLoadState('networkidle')
  expect(Math.abs((await panel.boundingBox())!.width - w1)).toBeLessThan(2)
  await screenshot(page, 'transactions-panel-dragged')
  await handle.dblclick()
  expect(Math.abs((await panel.boundingBox())!.width - w0)).toBeLessThan(2)

  // Dashboard: account names are not cut to "Synthetic ...".
  await page.goto('/')
  await page.waitForLoadState('networkidle')
  const names = page.getByTestId('fork-account-balances').locator('tbody tr td:first-child span.truncate')
  const count = await names.count()
  expect(count).toBeGreaterThan(0)
  for (let i = 0; i < count; i++) {
    expect(await names.nth(i).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  }

  // The floating button clears the end of the page.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
  const fab = (await page.getByTestId('create-fab').boundingBox())!
  const last = await page.locator('main > div:last-child').evaluate((el) => el.getBoundingClientRect().bottom - parseFloat(getComputedStyle(el).paddingBottom))
  expect(fab.y).toBeGreaterThanOrEqual(last - 1)
})
