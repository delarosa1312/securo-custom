// #120: a dashboard saved before the consolidation renders with the merged widgets, once each, at its widths;
// modes switch and are remembered; nothing is reset. Synthetic data only; the saved arrangement is restored at the end.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, rest, restToken, screenshot } from '../lib/stack'

type Item = { id: string; span?: number; config?: Record<string, unknown> }
type Layouts = { dashboard?: Item[] | null; account_scopes?: unknown[] }

async function settle(page: Page) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(800)
}

test('#120 an old saved layout renders consolidated, modes switch and persist, no duplicates', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const before = await rest<Layouts>(token, 'GET', '/api/ui/layouts')
  const scopesBefore = JSON.stringify(before.account_scopes ?? null)
  try {
    // Saved by an older build: the three folded ids, widths, and an id of a widget that no longer exists.
    await rest(token, 'PUT', '/api/ui/layouts/dashboard', {
      items: [{ id: 'overview' }, { id: 'month-result', span: 6 }, { id: 'spending-distribution', span: 6 }, { id: 'upcoming', span: 12 }, { id: 'balance-flow' }],
    })
    await loginInBrowser(page)
    await page.goto('/')
    await settle(page)

    // Each merged widget once, at its place, in the mode that reproduces the old one.
    await expect(page.getByTestId('fork-results')).toHaveCount(1)
    await expect(page.getByTestId('fork-results-summary')).toBeVisible()
    await expect(page.getByTestId('fork-categories')).toHaveCount(1)
    await expect(page.getByTestId('fork-categories-donut')).toBeVisible()
    await expect(page.getByTestId('fork-payables')).toHaveCount(1)
    await expect(page.getByTestId('fork-payables').getByText('Upcoming')).toBeVisible()
    await expect(page.getByTestId('fork-receivables')).toHaveCount(0)
    // Reading the layout wrote nothing.
    const untouched = await rest<Layouts>(token, 'GET', '/api/ui/layouts')
    expect(untouched.dashboard?.map((i) => i.id)).toEqual(['overview', 'month-result', 'spending-distribution', 'upcoming', 'balance-flow'])
    await screenshot(page, '120-1-old-layout-desktop', true)

    // Switch modes: the arrangement is saved with the migrated ids, widths and the chosen modes.
    await page.getByTestId('fork-results-mode').getByRole('button', { name: 'Chart' }).click()
    await expect(page.getByTestId('fork-results-chart')).toBeVisible()
    await page.getByTestId('fork-categories-side').getByRole('button', { name: 'Income' }).click()
    await expect(page.getByTestId('fork-categories-donut')).toBeVisible()
    await page.getByTestId('fork-payables-direction').getByRole('button', { name: 'To pay' }).click()
    await expect(page.getByTestId('fork-payables').getByText('To pay').first()).toBeVisible()
    await settle(page)
    const saved = (await rest<Layouts>(token, 'GET', '/api/ui/layouts')).dashboard ?? []
    expect(saved.map((i) => i.id)).toEqual(['overview', 'fork-results', 'fork-categories', 'fork-payables', 'balance-flow'])
    expect(saved[1]).toMatchObject({ span: 6, config: { view: 'chart' } })
    expect(saved[2]).toMatchObject({ span: 6, config: { side: 'income', form: 'donut' } })
    expect(saved[3]).toMatchObject({ span: 12, config: { direction: 'payable', window: 'rolling' } })
    await screenshot(page, '120-2-modes-desktop', true)

    // Reload: the modes come back; no duplicates.
    await page.reload()
    await settle(page)
    await expect(page.getByTestId('fork-results-chart')).toBeVisible()
    await expect(page.getByTestId('fork-results')).toHaveCount(1)
    await expect(page.getByTestId('fork-categories')).toHaveCount(1)

    // Both old and new ids saved: one widget each, the first place wins.
    await rest(token, 'PUT', '/api/ui/layouts/dashboard', {
      items: [{ id: 'month-result', span: 6 }, { id: 'fork-results', span: 4, config: { view: 'table' } }, { id: 'upcoming' }, { id: 'fork-payables' }],
    })
    await page.reload()
    await settle(page)
    await expect(page.getByTestId('fork-results')).toHaveCount(1)
    await expect(page.getByTestId('fork-payables')).toHaveCount(1)
    await expect(page.getByTestId('fork-results-closing')).toBeVisible()

    // Phone.
    await rest(token, 'PUT', '/api/ui/layouts/dashboard', {
      items: [{ id: 'fork-results', config: { view: 'chart' } }, { id: 'fork-categories', config: { side: 'expenses', form: 'donut', budget: true } }, { id: 'fork-receivables', config: { direction: 'both' } }],
    })
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')
    await settle(page)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
    await screenshot(page, '120-3-phone', true)

    // Account scopes were never touched.
    expect(JSON.stringify((await rest<Layouts>(token, 'GET', '/api/ui/layouts')).account_scopes ?? null)).toBe(scopesBefore)
  } finally {
    if (before.dashboard) await rest(token, 'PUT', '/api/ui/layouts/dashboard', { items: before.dashboard })
    else await rest(token, 'DELETE', '/api/ui/layouts/dashboard').catch(() => undefined) // 204 has no body
  }
})
