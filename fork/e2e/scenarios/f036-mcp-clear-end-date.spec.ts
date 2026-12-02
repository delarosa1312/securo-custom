// #36: an external MCP client removes a recurring end date (plain schedule and transfer) with clear_end_date; the
// preview writes nothing and shows the date it removes; leaving the field out keeps the date; the schedule reads
// back open-ended over REST and on the Recurring screen's edit form.
import { expect, test } from '@playwright/test'

import { loginInBrowser, mcpClient, rest, restToken, saveEvidence, screenshot } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Recurring = { id: string; description: string; end_date: string | null; amount: string }
type Proposal = {
  kind?: string
  target?: Record<string, unknown>
  changes?: Record<string, unknown>
  applied?: boolean
  error?: string
}

const GYM = 'Synthetic Gym 36'
const PLAN = 'Synthetic plan 36'
const ENDS = '2027-06-30'

function nextMonthDay(day: number): string {
  const now = new Date()
  const d = new Date(now.getFullYear(), now.getMonth() + 1, day)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

test('MCP clears a recurring end date; omitted keeps it', async ({ page }) => {
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const savings = accounts.find((a) => a.name === 'Synthetic Savings')!
  const gym = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    description: GYM, amount: '30.00', currency: checking.currency, type: 'debit', frequency: 'monthly',
    day_of_month: 5, start_date: nextMonthDay(5), end_date: ENDS, account_id: checking.id,
  })
  const plan = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', {
    description: PLAN, amount: '200.00', currency: checking.currency, type: 'debit', frequency: 'monthly',
    day_of_month: 10, start_date: nextMonthDay(10), end_date: ENDS, account_id: checking.id,
    destination_account_id: savings.id,
  })
  const read = async (id: string) =>
    (await rest<Recurring[]>(token, 'GET', '/api/recurring-transactions')).find((r) => r.id === id)!
  const mcp = await mcpClient(token)

  // Leaving the field out keeps the date.
  const amountOnly = (await mcp.call('propose_update_recurring_transaction', { recurring_id: gym.id, amount: 35, apply: true })) as Proposal
  expect(amountOnly).toMatchObject({ applied: true, changes: { amount: 35 } })
  expect((await read(gym.id)).end_date).toBe(ENDS)

  // Both together are refused, nothing written.
  const both = (await mcp.call('propose_update_recurring_transaction', {
    recurring_id: gym.id, end_date: '2027-12-31', clear_end_date: true, apply: true,
  })) as Proposal
  expect(both.error).toBe('clear_end_date cannot be combined with end_date')
  expect((await read(gym.id)).end_date).toBe(ENDS)

  // Preview: the date it removes, nothing written.
  const preview = (await mcp.call('propose_update_recurring_transaction', { recurring_id: gym.id, clear_end_date: true })) as Proposal
  expect(preview.kind).toBe('update_recurring_transaction')
  expect(preview.target?.end_date).toBe(ENDS)
  expect(preview.changes).toEqual({ end_date: null })
  expect(preview).not.toHaveProperty('applied')
  expect((await read(gym.id)).end_date).toBe(ENDS)

  // Apply: open-ended, plain schedule and transfer alike.
  const cleared = (await mcp.call('propose_update_recurring_transaction', { recurring_id: gym.id, clear_end_date: true, apply: true })) as Proposal
  expect(cleared.applied).toBe(true)
  const transfer = (await mcp.call('propose_update_recurring_transfer', { recurring_id: plan.id, clear_end_date: true, apply: true })) as Proposal
  expect(transfer).toMatchObject({ applied: true, changes: { end_date: null }, target: { end_date: ENDS } })
  const gymAfter = await read(gym.id)
  const planAfter = await read(plan.id)
  expect(gymAfter.end_date).toBeNull()
  expect(gymAfter.amount).toBe('35.00')
  expect(planAfter.end_date).toBeNull()
  saveEvidence('f036.mcp-rest.json', { amountOnly, both, preview, cleared, transfer, gymAfter, planAfter })

  // Screen: the edit form shows no end date.
  await loginInBrowser(page)
  await page.goto('/recurring')
  await page.getByRole('button', { name: `Actions for ${GYM}` }).first().click()
  await page.getByRole('menuitem', { name: 'Edit', exact: true }).click()
  const form = page.getByRole('dialog')
  await expect(form).toBeVisible()
  await expect(form.getByRole('button', { name: /end date/i })).toBeVisible()
  await screenshot(page, 'f036.screen.edit-form-open-ended')
})
