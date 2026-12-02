// #43: a recurring transfer's destination amount takes upstream's amount bounds: zero, negative, too large and
// a value that rounds to zero answer 422 over REST and the same message over MCP, nothing written; cents round
// like the amount field.
import { expect, test } from '@playwright/test'

import { mcpClient, rest, restToken, saveEvidence, stack } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Recurring = { id: string; description: string; destination_amount: string | null }

const BAD: [string, string][] = [
  ['0', 'destination_amount must be greater than zero'],
  ['-5', 'destination_amount must be greater than zero'],
  ['10000000000000.00', 'destination_amount must be at most 9999999999999.99'],
  ['0.001', 'destination_amount must be at least 0.01'],
]

function nextMonthDay(day: number): string {
  const now = new Date()
  const d = new Date(now.getFullYear(), now.getMonth() + 1, day)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

async function restRaw(token: string, method: string, apiPath: string, body?: unknown) {
  const res = await fetch(`${stack.backend}${apiPath}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return { status: res.status, body: (await res.json().catch(() => null)) as unknown }
}

test('Recurring transfer destination amount: same bounds as amount, REST and MCP', async () => {
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const abroad = await rest<Account>(token, 'POST', '/api/accounts', {
    name: 'Synthetic Abroad 43', type: 'checking', balance: 0, currency: checking.currency === 'EUR' ? 'USD' : 'EUR',
  })
  const body = (received: string | null, description = 'Synthetic abroad plan 43') => ({
    description, amount: '200.00', currency: checking.currency, type: 'debit', frequency: 'monthly', day_of_month: 10,
    start_date: nextMonthDay(10), account_id: checking.id, destination_account_id: abroad.id, destination_amount: received,
  })
  const list = () => rest<Recurring[]>(token, 'GET', '/api/recurring-transactions')
  const before = (await list()).length
  const mcp = await mcpClient(token)
  const evidence: Record<string, unknown> = {}

  for (const [value, message] of BAD) {
    const created = await restRaw(token, 'POST', '/api/recurring-transactions', body(value))
    expect(created.status, value).toBe(422)
    expect(JSON.stringify(created.body), value).toContain(message)
    const viaMcp = (await mcp.call('propose_create_recurring_transfer', {
      description: 'Synthetic abroad plan 43', amount: 200, from_account_id: checking.id, to_account_id: abroad.id,
      frequency: 'monthly', day_of_month: 10, start_date: nextMonthDay(10), destination_amount: Number(value), apply: true,
    })) as { error?: string }
    expect(viaMcp.error, value).toContain(message)
    evidence[`create ${value}`] = { rest: created, mcp: viaMcp }
  }
  expect((await list()).length).toBe(before)

  const plan = await rest<Recurring>(token, 'POST', '/api/recurring-transactions', body('36.005'))
  expect(plan.destination_amount).toBe('36.01')
  for (const [value, message] of BAD) {
    const patched = await restRaw(token, 'PATCH', `/api/recurring-transactions/${plan.id}`, { destination_amount: value })
    expect(patched.status, value).toBe(422)
    expect(JSON.stringify(patched.body), value).toContain(message)
    const viaMcp = (await mcp.call('propose_update_recurring_transfer', {
      recurring_id: plan.id, destination_amount: Number(value), apply: true,
    })) as { error?: string }
    expect(viaMcp.error, value).toContain(message)
    evidence[`update ${value}`] = { rest: patched, mcp: viaMcp }
  }
  const after = (await list()).find((r) => r.id === plan.id)!
  expect(after.destination_amount).toBe('36.01')
  saveEvidence('f043.rest-mcp.json', { plan, after, ...evidence })
})
