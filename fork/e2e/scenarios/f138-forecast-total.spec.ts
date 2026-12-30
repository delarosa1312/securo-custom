// #138: a purchase total the user gave caps what the forecast projects for it (total minus paid), over REST, MCP and
// explain; the same purchase shape without a total projects every parcel left. Its own synthetic rows.
import { expect, test } from '@playwright/test'

import { mcpClient, rest, restToken, saveEvidence } from '../lib/stack'

type Account = { id: string; name: string; type: string; currency: string }
type Candidate = { description: string; apply_body: { transaction_ids: string[] }; estimated_total: string }
type Event = string
type Forecast = { daily_trajectory: { date: string; events: Event[] }[]; commitments: { by_source: { source: string; count: number; outflow: string | number }[] } }

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function monthDay(offset: number, day: number): string {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() + offset, day))
}
const events = (f: Forecast, word: string) => f.daily_trajectory.flatMap((p) => p.events).filter((e) => e.includes(word))

test('#138: a given total caps the forecast; no total projects every parcel left', async () => {
  test.setTimeout(240_000)
  const token = await restToken()
  const accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  const checking = accounts.find((a) => a.name === 'Synthetic Checking')!
  const importRows = (text: string, amount: string) =>
    rest(token, 'POST', '/api/transactions/import', {
      account_id: checking.id, filename: 'synthetic-f138.csv', detected_format: 'csv', detect_duplicates: false,
      transactions: [1, 2, 3].map((n) => ({
        description: `${text} PARC 0${n}/10`, amount, date: monthDay(n - 4, 9), type: 'debit', currency: checking.currency,
      })),
    })
  await importRows('Synthetic F-138 Capped', '50.00')
  await importRows('Synthetic F-138 Plain', '51.00')
  const preview = await rest<{ candidates: Candidate[] }>(token, 'GET', '/api/installments/recognition')
  for (const [text, total] of [['Synthetic F-138 Capped', '175.00'], ['Synthetic F-138 Plain', null]] as const) {
    const candidate = preview.candidates.find((c) => c.description.startsWith(text))!
    await rest(token, 'POST', '/api/installments/recognition/apply', {
      transaction_ids: candidate.apply_body.transaction_ids, estimated_total: candidate.estimated_total, combine: false,
      ...(total ? { purchase_total: total } : {}),
    })
  }

  const query = '/api/forecast/cashflow?horizon_days=365&include_discretionary=false&explain=true'
  const viaRest = await rest<Forecast>(token, 'GET', query)
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_cashflow_forecast', { horizon_days: 365, include_discretionary: false, explain: true })) as Forecast
  saveEvidence('01-forecast.json', { rest: events(viaRest, 'F-138'), mcp: events(viaMcp, 'F-138') })
  for (const forecast of [viaRest, viaMcp]) {
    expect(events(forecast, 'F-138 Capped')).toEqual([expect.stringMatching(/^-25\.00 Synthetic F-138 Capped PARC 03\/10( \(pending\))?$/)])  // 175 total, 150 paid: 25 left
    expect(events(forecast, 'F-138 Plain')).toHaveLength(7)  // no total: every parcel left, as before
  }
})
