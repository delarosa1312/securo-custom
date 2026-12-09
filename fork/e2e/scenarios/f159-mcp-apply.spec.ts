// #159: an external MCP client applies only what the server previewed, once. Payee with a synthetic valid CNPJ:
// preview then apply, replay, stale apply, apply without an id, and a token of another workspace. REST shows exactly
// one payee at the end. Synthetic data only.
import { expect, test } from '@playwright/test'

import { mcpClient, rest, restToken, saveEvidence, stack } from '../lib/stack'

type Payee = { id: string; name: string; tax_ids: { kind: string; value: string }[] }
type Workspace = { id: string; name: string }

const NAME = `Synthetic F-159 Supplies ${Date.now()}`
const ARGS = { name: NAME, type: 'company', tax_ids: [{ kind: 'cnpj', value: '11.222.333/0001-81' }] }

const payeesNamed = async (token: string, workspaceId?: string): Promise<Payee[]> => {
  const all = await rest<Payee[] | { items: Payee[] }>(token, 'GET', '/api/payees?limit=200', undefined, workspaceId)
  return (Array.isArray(all) ? all : all.items).filter((p) => p.name === NAME)
}

const content = (result: { structuredContent?: unknown }) => result.structuredContent as Record<string, any>

test('F-159 server-checked proposals: preview, apply once, replay, stale, no id, other workspace', async () => {
  const token = await restToken()
  const [seedWs] = await rest<Workspace[]>(token, 'GET', '/api/workspaces')
  const biz = await rest<Workspace>(token, 'POST', '/api/workspaces', {
    name: `Synthetic F-159 Business ${Date.now()}`, kind: 'business', default_currency: 'BRL', self_membership: true,
  })
  const personal = await mcpClient(token, seedWs.id)
  const business = await mcpClient(token, biz.id)

  // Discovery: every proposal tool lists the proposal_id input, others do not.
  const list = await (await fetch(stack.mcp, {
    method: 'POST',
    headers: { Authorization: `Bearer ${(await rest<{ token: string }>(token, 'POST', '/api/agents/mcp-tokens', undefined, seedWs.id)).token}`,
      'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list' }),
  })).json()
  const tools = list.result.tools as { name: string; inputSchema: { properties: Record<string, unknown> } }[]
  const withApply = tools.filter((t) => 'apply' in t.inputSchema.properties)
  expect(withApply.length).toBeGreaterThan(10)
  expect(withApply.every((t) => 'proposal_id' in t.inputSchema.properties)).toBe(true)
  expect(tools.filter((t) => !('apply' in t.inputSchema.properties)).some((t) => 'proposal_id' in t.inputSchema.properties)).toBe(false)

  // Preview: an id, nothing written.
  const preview = content(await personal.raw('propose_create_payee', ARGS))
  saveEvidence('f159-preview.json', preview)
  expect(preview.status).toBe('preview')
  expect(preview.proposal_id).toMatch(/^prp_/)
  expect(await payeesNamed(token, seedWs.id)).toHaveLength(0)

  // Apply without an id: refused with the preview and a new id; nothing written.
  const noId = content(await personal.raw('propose_create_payee', { ...ARGS, apply: true }))
  saveEvidence('f159-no-id.json', noId)
  expect([noId.status, noId.error_code, noId.applied]).toEqual(['rejected', 'preview_required', false])
  expect(noId.proposal_id).toMatch(/^prp_/)
  expect(await payeesNamed(token, seedWs.id)).toHaveLength(0)

  // Stale: other arguments with the id from the preview.
  const stale = content(await personal.raw('propose_create_payee', { ...ARGS, name: `${NAME} X`, apply: true, proposal_id: preview.proposal_id }))
  expect(stale.error_code).toBe('stale_proposal')
  expect(await payeesNamed(token, seedWs.id)).toHaveLength(0)

  // Another workspace's token cannot use the personal preview.
  const wrongWs = content(await business.raw('propose_create_payee', { ...ARGS, apply: true, proposal_id: preview.proposal_id }))
  saveEvidence('f159-other-workspace.json', wrongWs)
  expect(wrongWs.error_code).toBe('proposal_not_found')
  expect(await payeesNamed(token, biz.id)).toHaveLength(0)

  // Apply with the id: once.
  const applied = content(await personal.raw('propose_create_payee', { ...ARGS, apply: true, proposal_id: preview.proposal_id }))
  saveEvidence('f159-applied.json', applied)
  expect(applied.status).toBe('applied')
  expect(applied.payee.tax_ids).toEqual([{ kind: 'cnpj', value: '11222333000181' }])

  // Replay: the same result, nothing written twice.
  const replay = content(await personal.raw('propose_create_payee', { ...ARGS, apply: true, proposal_id: preview.proposal_id }))
  expect(replay.replayed).toBe(true)
  expect(replay.payee.id).toBe(applied.payee.id)

  const found = await payeesNamed(token, seedWs.id)
  saveEvidence('f159-rest-payees.json', found)
  expect(found).toHaveLength(1)

  // Two applies at once with one id: one payee, whatever the answers (applied, replayed or in progress).
  const race = { ...ARGS, name: `${NAME} Race` }
  const racePreview = content(await personal.raw('propose_create_payee', race))
  const answers = await Promise.all([1, 2, 3].map(async () =>
    content(await personal.raw('propose_create_payee', { ...race, apply: true, proposal_id: racePreview.proposal_id }))))
  saveEvidence('f159-race.json', answers)
  expect(answers.filter((a) => a.status === 'applied' && !a.replayed)).toHaveLength(1)
  expect(answers.every((a) => a.status === 'applied' || a.error_code === 'proposal_in_progress')).toBe(true)
  const raced = (await rest<Payee[] | { items: Payee[] }>(token, 'GET', '/api/payees?limit=200', undefined, seedWs.id))
  expect((Array.isArray(raced) ? raced : raced.items).filter((p) => p.name === race.name)).toHaveLength(1)
})
