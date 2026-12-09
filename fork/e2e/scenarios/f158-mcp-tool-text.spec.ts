// #158: over MCP with an external token, tool descriptions state facts (no assistant-directed wording), every tool
// has a title, the two tools ChatGPT blocked carry accurate annotations, read tools are read-only, and a preview
// still writes nothing. No UI.
import { expect, test } from '@playwright/test'

import { mcpClient, rest, restToken, saveEvidence } from '../lib/stack'

type Tool = {
  name: string
  title?: string
  description: string
  inputSchema: Record<string, any>
  annotations: Record<string, unknown>
}

const BANNED: Array<[string, RegExp]> = [
  ['shouting modal', /\b(MUST|NEVER|ALWAYS|STRICT|IMPORTANT|CRITICAL|REQUIRES)\b/],
  ['tell or ask the user', /\b(tell|ask|inform|remind|warn) the user\b/i],
  ['reply or response of the assistant', /\byour (reply|response|answer|message)\b/i],
  ['second person', /\byou(r|rself)?\b/i],
  ['names the model', /\b(the (model|assistant|LLM) (should|must|needs|can|may|reads|knows)|gives the model)\b/i],
  ['bracketed banner', /^\s*\[/],
  ['wording rule', /\b(describe|phrase|say)\b[^.]{0,40}\bas\b\s*['"“]/i],
]

function* texts(tool: Tool): Generator<[string, string]> {
  yield [`${tool.name}.description`, tool.description]
  const walk = function* (node: any, path: string): Generator<[string, string]> {
    if (Array.isArray(node)) {
      for (const [i, v] of node.entries()) yield* walk(v, `${path}[${i}]`)
    } else if (node && typeof node === 'object') {
      if (typeof node.description === 'string') yield [`${tool.name}.${path}`, node.description]
      for (const [k, v] of Object.entries(node)) if (k !== 'description') yield* walk(v, `${path}.${k}`)
    }
  }
  yield* walk(tool.inputSchema, 'inputSchema')
}

test('MCP tool text is declarative and annotations are accurate', async () => {
  const token = await restToken()
  const mcp = await mcpClient(token)
  const tools = (await mcp.listTools()) as Tool[]
  const byName = new Map(tools.map((t) => [t.name, t]))
  expect(tools.length).toBeGreaterThanOrEqual(91)

  // No banned pattern in any description or parameter description.
  const hits: string[] = []
  for (const tool of tools) {
    for (const [where, text] of texts(tool)) {
      for (const [label, rx] of BANNED) if (rx.test(text)) hits.push(`${label}: ${where}`)
    }
  }
  expect(hits).toEqual([])

  // Every tool has a human title, also in annotations; reads are read-only, proposals are not.
  for (const tool of tools) {
    expect(tool.title, tool.name).toBeTruthy()
    expect(tool.annotations.title, tool.name).toBe(tool.title)
    expect(tool.annotations.openWorldHint, tool.name).toBe(false)
    const proposal = tool.name.startsWith('propose_')
    expect(tool.annotations.readOnlyHint, tool.name).toBe(!proposal)
  }

  // Every proposal opens with the one shared paragraph.
  const preface = byName.get('propose_create_payee')!.description.split(' Build a preview')[0]
  expect(preface).toContain('Preview by default')
  for (const tool of tools.filter((t) => t.name.startsWith('propose_'))) {
    expect(tool.description.startsWith(preface), tool.name).toBe(true)
  }

  // The two tools ChatGPT blocked.
  const payee = byName.get('propose_create_payee')!
  expect(payee.title).toBe('Create payee')
  expect(payee.annotations).toMatchObject({ readOnlyHint: false, destructiveHint: false })
  const update = byName.get('propose_update_transaction')!
  expect(update.title).toBe('Update transaction')
  expect(update.annotations).toMatchObject({ readOnlyHint: false })
  expect(update.annotations).not.toHaveProperty('destructiveHint')
  expect(update.annotations).not.toHaveProperty('idempotentHint')
  expect(byName.get('list_transactions')!.annotations).toMatchObject({ readOnlyHint: true })

  // Names and the apply parameter are unchanged; a preview still writes nothing.
  expect(payee.inputSchema.properties.apply).toMatchObject({ type: 'boolean', default: false })
  const before = await rest<unknown[]>(token, 'GET', '/api/payees')
  const preview = (await mcp.call('propose_create_payee', { name: 'Synthetic Payee 158' })) as Record<string, unknown>
  expect(preview.kind).toBe('create_payee')
  expect(preview).not.toHaveProperty('applied')
  expect((await rest<unknown[]>(token, 'GET', '/api/payees')).length).toBe(before.length)

  await saveEvidence('f158-annotations', {
    count: tools.length,
    sample: ['propose_create_payee', 'propose_update_transaction', 'list_transactions'].map((n) => ({
      name: n, title: byName.get(n)!.title, annotations: byName.get(n)!.annotations,
    })),
  })
})
