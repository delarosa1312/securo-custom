// #37: applying a transfer conversion with an unknown series id answers 404 over REST and "Transfer series not
// found" over MCP, writing nothing; a series converted (or changed) since its preview still answers 409.
import { expect, test } from '@playwright/test'

import { mcpClient, rest, restToken, saveEvidence, stack } from '../lib/stack'

type Account = { id: string; name: string }
type Series = { series_id: string; description: string; count: number }

const RESERVE = 'Synthetic reserve 37'

function monthDay(offset: number, day: number): string {
  const now = new Date()
  const d = new Date(now.getFullYear(), now.getMonth() + offset, day)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

async function restRaw(token: string, method: string, apiPath: string, body?: unknown) {
  const res = await fetch(`${stack.backend}${apiPath}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return { status: res.status, body: (await res.json().catch(() => null)) as Record<string, unknown> | null }
}

test('Transfer conversion: unknown series 404, converted series 409, REST and MCP', async () => {
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const savings = accounts.find((a) => a.name === 'Synthetic Savings')!
  for (const offset of [1, 2, 3]) {
    await rest(token, 'POST', '/api/transactions/transfer', {
      from_account_id: checking.id, to_account_id: savings.id, amount: '120.00', date: monthDay(offset, 22), description: RESERVE,
    })
  }
  const listed = await rest<{ series: Series[] }>(token, 'GET', '/api/recurring-transactions/transfer-conversions')
  const series = listed.series.find((s) => s.description === RESERVE)!
  expect(series.count).toBe(3)
  const again = await rest<{ series: Series[] }>(token, 'GET', '/api/recurring-transactions/transfer-conversions')
  expect(again.series.find((s) => s.description === RESERVE)!.series_id).toBe(series.series_id)
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('list_transfer_conversions')) as { series: Series[] }
  expect(viaMcp.series.map((s) => s.series_id)).toEqual(listed.series.map((s) => s.series_id))
  const schedules = async () => (await rest<unknown[]>(token, 'GET', '/api/recurring-transactions')).length
  const before = await schedules()

  const unknownId = '0f0e0d0c-0b0a-8909-8807-060504030201'
  const unknownRest = await restRaw(token, 'POST', `/api/recurring-transactions/transfer-conversions/${unknownId}/apply`)
  expect(unknownRest.status).toBe(404)
  expect(unknownRest.body?.detail).toBe('Transfer series not found')
  const unknownMcp = (await mcp.call('propose_convert_transfer_series', { series_id: unknownId, apply: true })) as Record<string, unknown>
  expect(unknownMcp).toMatchObject({ error: 'Transfer series not found' })
  expect(await schedules()).toBe(before)

  const applied = await restRaw(token, 'POST', `/api/recurring-transactions/transfer-conversions/${series.series_id}/apply`)
  expect(applied.status).toBe(201)
  expect(await schedules()).toBe(before + 1)
  const staleRest = await restRaw(token, 'POST', `/api/recurring-transactions/transfer-conversions/${series.series_id}/apply`)
  expect(staleRest.status).toBe(409)
  expect(String(staleRest.body?.detail)).toContain('preview again')
  const staleMcp = (await mcp.call('propose_convert_transfer_series', { series_id: series.series_id, apply: true })) as Record<string, unknown>
  expect(String(staleMcp.error)).toContain('preview again')
  expect(await schedules()).toBe(before + 1)
  saveEvidence('f037.rest-mcp.json', { series, unknownRest, unknownMcp, applied: applied.status, staleRest, staleMcp })
})
