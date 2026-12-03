// #84 (D-029): the predictive forecast never projects a paid installment purchase as a bill; detected patterns are
// optional and labelled; an overdue rule occurrence counts tomorrow (#95); 24 months. REST and MCP (no screen change).
// Synthetic data only, on its own account and names keyed by month (setup once a month), so it relies on no other spec.
// The forecast is a workspace figure, so the checks compare its own named events and invariants, not totals.
import { expect, test } from '@playwright/test'

import { mcpClient, rest, restToken, saveEvidence, stack } from '../lib/stack'

type Account = { id: string; name: string; currency: string }
type Point = { date: string; events: string[]; event_sources?: string[]; ending_balance: string }
type Forecast = {
  summary: { start_date: string; projected_ending_balance: string; total_projected_outflow: string }
  daily_trajectory: Point[]
  commitments?: {
    include_detected: boolean
    overdue: { count: number; outflow: string; oldest_date: string } | null
    by_source: { source: string; count: number; inflow: string; outflow: string }[]
  }
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const monthsAgo = (n: number, day: number) => {
  const now = new Date()
  return iso(new Date(now.getFullYear(), now.getMonth() - n, day))
}
const cents = (value: string | number) => Math.round(Number(value) * 100)
const named = (f: Forecast, name: string) =>
  f.daily_trajectory.flatMap((p) => p.events.map((e, i) => ({ date: p.date, event: e, source: p.event_sources?.[i] })))
    .filter((x) => x.event.includes(name))

test('#84 predictive forecast: installments, include_detected, sources, 730 days', async () => {
  test.setTimeout(120_000)
  const token = await restToken()
  // The seed workspace's currency: the detector leaves out rows it cannot convert, and the stack stores no rates.
  const CURRENCY = 'USD'
  // Keyed by currency too, so a stack holding an earlier BRL setup of this month sets up again.
  const month = `${iso(new Date()).slice(0, 7)} ${CURRENCY}`
  const ACCOUNT = `Synthetic F-084 Checking ${month}`
  const PARCEL = `Synthetic F-084 Parcel ${month}`
  const IMPORTED = `Synthetic F-084 Imported ${month}`
  const STORE = `Synthetic F-084 Stream ${month}`
  const RUNNING = `Synthetic F-084 Running ${month}`
  const RENT = `Synthetic F-084 Rent ${month}`
  const day = Math.min(new Date().getDate(), 28)

  // Setup once per month: its own checking; a 4 x 100.00 purchase fully paid (parcel fields set), the same
  // purchase as an import left it (only a note marker, not recognized), a monthly 100.00 with no schedule (a
  // detected pattern) and a rent rule whose occurrence this month is already due.
  let accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
  if (!accounts.some((a) => a.name === ACCOUNT)) {
    await rest(token, 'POST', '/api/accounts', { name: ACCOUNT, type: 'checking', balance: '2000.00', currency: CURRENCY })
    accounts = await rest<Account[]>(token, 'GET', '/api/accounts')
    const acct = accounts.find((a) => a.name === ACCOUNT)!
    for (let n = 1; n <= 4; n++) {
      const when = monthsAgo(5 - n, day)
      await rest(token, 'POST', '/api/transactions', {
        account_id: acct.id, description: PARCEL, amount: '100.00', date: when, type: 'debit', currency: CURRENCY,
        status: 'posted', installment_number: n, total_installments: 4, installment_total_amount: '400.00',
        installment_purchase_date: monthsAgo(4, day),
      })
      await rest(token, 'POST', '/api/transactions', {
        account_id: acct.id, description: IMPORTED, amount: '100.00', date: when, type: 'debit', currency: CURRENCY,
        status: 'posted', notes: `Parcela (Meu Dinheiro): ${n}/4`,
      })
      if (n <= 3) {
        // A bank purchase 3 of 10 synced, its parcels to come not reported yet: 7 left.
        await rest(token, 'POST', '/api/transactions', {
          account_id: acct.id, description: RUNNING, amount: '50.00', date: monthsAgo(4 - n, day), type: 'debit',
          currency: CURRENCY, status: 'posted', installment_number: n, total_installments: 10,
          installment_total_amount: '500.00', installment_purchase_date: monthsAgo(3, day),
        })
      }
      await rest(token, 'POST', '/api/transactions', {
        account_id: acct.id, description: STORE, amount: '100.00', date: when, type: 'debit', currency: CURRENCY,
        status: 'posted',
      })
    }
    await rest(token, 'POST', '/api/recurring-transactions', {
      description: RENT, amount: '120.00', currency: CURRENCY, type: 'debit', frequency: 'monthly',
      day_of_month: 1, start_date: monthsAgo(0, 1), account_id: acct.id, auto_generate: false,
    })
  }

  const base = '/api/forecast/cashflow?horizon_days=90&include_discretionary=false'
  const plain = await rest<Forecast>(token, 'GET', base)
  const explicit = await rest<Forecast>(token, 'GET', `${base}&include_detected=false`)
  const explained = await rest<Forecast>(token, 'GET', `${base}&explain=true`)
  saveEvidence('f084-forecast.rest.json', { plain, explicit, explained })

  // 1. The paid purchase projects nothing, in every mode, with parcel fields or only a marker.
  for (const f of [plain, explicit, explained]) {
    expect(named(f, PARCEL)).toEqual([])
    expect(named(f, IMPORTED)).toEqual([])
  }

  // 2. The plain monthly debit is an inference by default, labelled detected; left out on request.
  expect(named(plain, STORE).length).toBeGreaterThan(0)
  // A later run in the same month may find the rows past their expected date: detected_late then.
  expect(named(explained, STORE).every((x) => x.source === 'detected' || x.source === 'detected_late')).toBe(true)
  expect(named(explained, STORE).length).toBe(named(plain, STORE).length)
  expect(named(explicit, STORE)).toEqual([])

  // 3. The default body is upstream's; explain changes no number; the detected total is exactly the difference.
  expect(plain.commitments).toBeUndefined()
  expect(plain.daily_trajectory[0].event_sources).toBeUndefined()
  expect(explained.summary).toEqual(plain.summary)
  const detected = explained.commitments!.by_source.filter((s) => s.source.startsWith('detected'))
  const net = detected.reduce((sum, s) => sum + cents(s.inflow) - cents(s.outflow), 0)
  expect(cents(plain.summary.projected_ending_balance) - cents(explicit.summary.projected_ending_balance)).toBe(net)

  // 4. The rent rule counts from its next occurrence on, as a schedule; this month's, already due and not a row,
  // counts tomorrow as overdue_schedule with its due date in the name (#95, Q52).
  const today = explained.summary.start_date  // the workspace's today, not the runner's
  const rent = named(explained, RENT)
  const [y, m, d] = today.split('-').map(Number)
  const tomorrow = iso(new Date(y, m - 1, d + 1))
  expect(rent.filter((x) => x.source === 'overdue_schedule').map((x) => [x.date, x.event.includes('(overdue since')]))
    .toEqual([[tomorrow, true]])
  const later = rent.filter((x) => x.source !== 'overdue_schedule')
  expect(later.length).toBeGreaterThan(0)
  expect(later.every((x) => x.source === 'schedule' && x.date > today)).toBe(true)
  // ...and is described in commitments.overdue, at least this month's 120.00 since the 1st.
  const overdue = explained.commitments!.overdue!
  expect(overdue.count).toBeGreaterThanOrEqual(1)
  expect(cents(overdue.outflow)).toBeGreaterThanOrEqual(12000)
  expect(overdue.oldest_date <= monthsAgo(0, 1)).toBe(true)
  expect(plain.commitments).toBeUndefined()

  // 5. 24 months through REST; 731 days refused.
  const long = await rest<Forecast>(token, 'GET', '/api/forecast/cashflow?horizon_days=730&include_discretionary=false')
  expect(long.daily_trajectory).toHaveLength(731)
  // The running purchase: its 7 parcels left, then nothing.
  expect(named(long, RUNNING)).toHaveLength(7)
  const refused = await fetch(`${stack.backend}/api/forecast/cashflow?horizon_days=731`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(refused.status).toBe(422)

  // 6. MCP: the same answers.
  const mcp = await mcpClient(token)
  const viaMcp = (await mcp.call('get_cashflow_forecast', {
    horizon_days: 730, include_discretionary: false, include_detected: false, explain: true,
  })) as Forecast
  saveEvidence('f084-forecast.mcp.json', { summary: viaMcp.summary, commitments: viaMcp.commitments })
  expect(viaMcp.daily_trajectory).toHaveLength(731)
  expect(viaMcp.commitments!.include_detected).toBe(false)
  expect(named(viaMcp, STORE)).toEqual([])
  expect(named(viaMcp, PARCEL)).toEqual([])
  expect(named(viaMcp, RENT).length).toBeGreaterThanOrEqual(23)
  expect(named(viaMcp, RENT).filter((x) => x.source === 'overdue_schedule').map((x) => x.date)).toEqual([tomorrow])
  expect(named(viaMcp, RENT).filter((x) => x.source !== 'overdue_schedule')
    .every((x) => x.source === 'schedule' && x.date > today)).toBe(true)
  expect(viaMcp.commitments!.overdue!.count).toBe(overdue.count)
})
