// F-003 (#9): the configurable spending estimate on the seeded stack, through REST, MCP and the screen.
// Expected figures come from the explanation's own history months, so the estimate is checked against the
// months it says it used. The seed holds one exceptional expense ("Synthetic Wedding catering", 2,400).
// The scenario puts the workspace back on the Securo default at the end and checks it equals upstream again.
import { expect, test, type Page } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Breakdown = { key: string; value: number }
type HistoryMonth = { month: string; spending: string; scheduled: string; left_out_transactions: string; counted: string }
type EstimateMonth = { month: string; estimate: string; spent_so_far: string; forecast: string; days: number }
type Explanation = {
  method: string; months_used: number; window_from: string | null; window_to: string | null; total: string
  history: HistoryMonth[]; months: EstimateMonth[]; excluded_transactions: { description: string }[]
  largest_expenses: { transaction_id: string; description: string; left_out: boolean }[]; budgets_in_view: boolean
}
type Report = {
  summary: { primary_value: number; breakdowns: Breakdown[] }
  trend: { date: string; value: number }[]
  composition: { key: string; value: number }[]
  discretionary_estimate?: Explanation
  budget_forecast?: { total: string }
}
type Settings = { method: string; lookback_months: number; is_default: boolean; excluded_transaction_count: number }

const cents = (value: number | string) => Math.round(Number(value) * 100)
const figure = (report: Report, key: string) => report.summary.breakdowns.find((b) => b.key === key)?.value
const CATERING = 'Synthetic Wedding catering'

function median(values: number[]) {
  const sorted = [...values].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

async function settle(page: Page) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500) // Recharts animation
}

test('F-003 spending estimate: methods, marks, layers, REST, MCP and screen', async ({ page }) => {
  test.setTimeout(240_000)
  const token = await restToken()
  const mcp = await mcpClient(token)
  const CF = '/api/reports/cash-flow?months=6&interval=monthly'

  // 1. Nothing set: Securo's own estimate, upstream's response, MCP the same.
  const settings0 = await rest<Settings>(token, 'GET', '/api/forecast/settings')
  expect(settings0).toMatchObject({ method: 'securo', is_default: true })
  const upstreamBaseline = await rest<Report>(token, 'GET', `${CF}&baseline=true`)
  const plain = await rest<Report>(token, 'GET', CF)
  saveEvidence('f003-1-default-baseline.rest.json', upstreamBaseline)
  expect(upstreamBaseline.discretionary_estimate).toBeUndefined()
  const viaMcpDefault = (await mcp.call('get_cash_flow', { months: 6, interval: 'monthly', baseline: true })) as Report
  expect(viaMcpDefault.trend).toEqual(upstreamBaseline.trend)

  // 2. Previews (nothing saved): the median ignores the outlier month, the mean does not.
  const preview = (method: string) =>
    rest<Explanation>(token, 'GET', `/api/forecast/discretionary-estimate?months=6&method=${method}`)
  const med = await preview('median')
  const mean = await preview('mean')
  saveEvidence('f003-2-preview-median.rest.json', med)
  saveEvidence('f003-2-preview-mean.rest.json', mean)
  expect(med.months_used).toBeGreaterThanOrEqual(3)
  const counted = med.history.map((m) => cents(m.counted))
  expect(cents(med.months[1].estimate)).toBe(Math.round(median(counted)))
  expect(cents(mean.months[1].estimate)).toBe(Math.round(counted.reduce((a, b) => a + b, 0) / counted.length))
  expect(cents(mean.months[1].estimate)).toBeGreaterThan(cents(med.months[1].estimate))
  expect(med.largest_expenses[0].description).toBe(CATERING)
  expect((await rest<Settings>(token, 'GET', '/api/forecast/settings')).is_default).toBe(true)

  try {
    // 3. Median saved: the schedules stay, the estimate is added as spending on top (layer rule).
    await rest(token, 'PUT', '/api/forecast/settings', { method: 'median', lookback_months: 6 })
    const layered = await rest<Report>(token, 'GET', `${CF}&baseline=true`)
    saveEvidence('f003-3-median-baseline.rest.json', layered)
    const explanation = layered.discretionary_estimate!
    expect(explanation.method).toBe('median')
    expect(cents(figure(plain, 'endingBalance')!) - cents(figure(layered, 'endingBalance')!)).toBe(cents(explanation.total))
    const viaMcp = (await mcp.call('get_cash_flow', { months: 6, interval: 'monthly', baseline: true })) as Report
    expect(viaMcp.discretionary_estimate).toEqual(explanation)

    // 4. Leave the catering out through MCP (preview, then apply): the mean drops, the transaction does not change.
    type Row = { id: string; description: string; date: string }
    const txs = await rest<{ items?: Row[] } | Row[]>(
      token, 'GET', `/api/transactions?q=${encodeURIComponent(CATERING)}&limit=10`)
    const list = Array.isArray(txs) ? txs : txs.items ?? []
    const catering = list.find((t) => t.description === CATERING)!
    expect(catering).toBeDefined()
    const before = await rest(token, 'GET', `/api/transactions/${catering.id}`)
    const proposal = (await mcp.call('propose_exclude_transaction_from_forecast', { transaction_id: catering.id })) as Record<string, unknown>
    expect(proposal.applied).toBeUndefined()
    const applied = (await mcp.call('propose_exclude_transaction_from_forecast', { transaction_id: catering.id, apply: true })) as Record<string, unknown>
    saveEvidence('f003-4-mark.mcp.json', { proposal, applied })
    expect(applied.applied).toBe(true)
    expect(await rest(token, 'GET', `/api/transactions/${catering.id}`)).toEqual(before)
    const meanMarked = await preview('mean')
    saveEvidence('f003-4-preview-mean-marked.rest.json', meanMarked)
    expect(meanMarked.excluded_transactions.map((t) => t.description)).toContain(CATERING)
    const drop = cents(mean.months[1].estimate) - cents(meanMarked.months[1].estimate)
    expect(Math.abs(drop - 240000 / mean.history.length)).toBeLessThanOrEqual(1)

    // 5. With "Include budgets" too: allowed with a chosen method; budgeted categories leave the history.
    const both = await rest<Report>(token, 'GET', `${CF}&baseline=true&budget_forecast=true`)
    saveEvidence('f003-5-both.rest.json', both)
    expect(both.budget_forecast).toBeDefined()
    expect(both.discretionary_estimate!.budgets_in_view).toBe(true)

    // 6. The assistant's forecast uses the same method.
    const forecast = (await mcp.call('get_cashflow_forecast', { horizon_days: 60 })) as { discretionary_estimate?: Explanation }
    saveEvidence('f003-6-predictive.mcp.json', forecast)
    expect(forecast.discretionary_estimate?.method).toBe('median')

    // 7. The screen: panel under the chart, settings from the gear, both options on, the transaction box.
    await loginInBrowser(page)
    await page.goto('/reports')
    await page.getByRole('button', { name: 'Cash Flow' }).first().click()
    await page.getByRole('button', { name: 'M', exact: true }).click()
    await page.getByRole('button', { name: 'Include estimate' }).click()
    const panel = page.getByTestId('cash-flow-estimate-panel')
    await expect(panel).toContainText('Median month of the last')
    await settle(page)
    await screenshot(page, 'f003-1-estimate-on')
    await panel.scrollIntoViewIfNeeded()
    await screenshot(page, 'f003-2-panel')
    await page.evaluate(() => window.scrollTo(0, 0))

    await page.getByTestId('estimate-settings-button').click()
    const dialog = page.getByTestId('estimate-settings-dialog')
    await expect(dialog.getByTestId('estimate-settings-preview')).toContainText('a month')
    await expect(dialog.getByTestId('estimate-largest-expenses')).toContainText(CATERING)
    await screenshot(page, 'f003-3-settings')
    await dialog.getByRole('button', { name: 'Cancel' }).click()

    await page.getByTestId('cash-flow-budget-toggle').getByRole('button', { name: 'Include budgets' }).click()
    await expect(page.getByRole('button', { name: 'Include estimate' })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByTestId('cash-flow-budget-panel')).toBeVisible()
    await settle(page)
    await screenshot(page, 'f003-4-both-on')

    await page.goto(`/transactions?q=${encodeURIComponent(CATERING)}&from=${catering.date}&to=${catering.date}`)
    await page.getByText(CATERING).first().click()
    // The mark lives under "More" in the redesigned dialog (#117).
    await page.getByTestId('transaction-more').getByRole('button').first().click()
    const box = page.getByRole('checkbox', { name: /Leave out of forecasts/ })
    await expect(box).toBeChecked()
    await box.scrollIntoViewIfNeeded()
    await screenshot(page, 'f003-5-transaction-box')
  } finally {
    // 8. Back to the Securo default: the estimate is upstream's again.
    const list = await rest<{ transaction_id: string }[]>(token, 'GET', '/api/forecast/exclusions/transactions')
    for (const mark of list) await rest(token, 'DELETE', `/api/forecast/exclusions/transactions/${mark.transaction_id}`)
    await rest(token, 'PUT', '/api/forecast/settings', { method: 'securo', excluded_category_ids: [] })
  }
  const restored = await rest<Report>(token, 'GET', `${CF}&baseline=true`)
  saveEvidence('f003-8-restored-baseline.rest.json', restored)
  expect(restored).toEqual(upstreamBaseline)
})
