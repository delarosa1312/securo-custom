// Fork #120: saved dashboards from before the consolidation keep their widgets, places and widths, once each.
import { describe, expect, it } from 'vitest'

import { defaultLayout, DASHBOARD_WIDGETS, resizeItem, resolveLayout } from '@/lib/library'
import type { CategoryLine, Upcoming, UpcomingItem } from './api'
import { billsConfig, categoriesConfig, cleanConfig, resultsView } from './config'
import { categorySlices, rollingUpcoming } from './logic'

const ids = (items: { id: string }[]) => items.map((i) => i.id)

describe('saved layouts from before the consolidation', () => {
  it('the folded widgets are no longer in the library', () => {
    const library = DASHBOARD_WIDGETS.map((w) => w.id)
    for (const gone of ['month-result', 'spending-distribution', 'upcoming']) expect(library).not.toContain(gone)
  })

  it('maps each old id to its merged widget in place, keeping the width and the mode that reproduces it', () => {
    const saved = [
      { id: 'overview' },
      { id: 'month-result', span: 6 as const },
      { id: 'spending-distribution', span: 8 as const },
      { id: 'upcoming' },
      { id: 'balance-flow' },
    ]
    expect(resolveLayout('dashboard', saved)).toEqual([
      { id: 'overview' },
      { id: 'fork-results', span: 6, config: { view: 'summary' } },
      { id: 'fork-categories', span: 8, config: { side: 'expenses', form: 'donut' } },
      { id: 'fork-payables', config: { direction: 'both', window: 'rolling' } },
      { id: 'balance-flow' },
    ])
  })

  it('does not duplicate: the first place and width win, and the widget\'s own mode beats the folded one\'s', () => {
    const both = resolveLayout('dashboard', [
      { id: 'month-result', span: 6 },
      { id: 'fork-results', span: 4, config: { view: 'chart' } },
    ])
    expect(both).toEqual([{ id: 'fork-results', span: 6, config: { view: 'chart' } }])
    const plain = resolveLayout('dashboard', [{ id: 'fork-results' }, { id: 'month-result' }])
    expect(plain).toEqual([{ id: 'fork-results' }])
    const own = resolveLayout('dashboard', [{ id: 'month-result', span: 6 }, { id: 'fork-results' }])
    expect(own).toEqual([{ id: 'fork-results', span: 6 }])
  })

  it('removes repeats of any id, keeps unknown plugin ids while plugins load, and drops unknown ones', () => {
    expect(ids(resolveLayout('dashboard', [{ id: 'goals' }, { id: 'goals' }, { id: 'gone-widget' }]))).toEqual(['goals'])
    expect(ids(resolveLayout('dashboard', [{ id: 'plugin:a/b:c' }, { id: 'gone-widget' }], null))).toEqual(['plugin:a/b:c'])
  })

  it('reads a saved layout without writing: the input stays as it was', () => {
    const saved = [{ id: 'upcoming' }]
    resolveLayout('dashboard', saved)
    expect(saved).toEqual([{ id: 'upcoming' }])
  })

  it('leaves the reports surface alone and a new user\'s default unchanged', () => {
    expect(ids(resolveLayout('reports', [{ id: 'upcoming' }]))).toEqual([])
    expect(defaultLayout('dashboard').every((i) => !('config' in i))).toBe(true)
  })

  it('keeps a widget\'s mode through a resize, and drops a bad config', () => {
    const entries = DASHBOARD_WIDGETS
    const next = resizeItem([{ id: 'fork-results', config: { view: 'chart' } }], entries, 'fork-results', 12)
    expect(next).toEqual([{ id: 'fork-results', span: 12, config: { view: 'chart' } }])
    expect(cleanConfig({ view: { a: 1 } })).toBeUndefined()
    expect(cleanConfig([1])).toBeUndefined()
    expect(cleanConfig({ view: 'chart', x: { y: 1 } })).toEqual({ view: 'chart' })
  })

  it('a bad saved mode falls back to the default', () => {
    expect(resultsView({ view: 'nope' })).toBe('table')
    expect(categoriesConfig({ side: 'x', form: 'donut', budget: 'yes' })).toEqual({ side: 'income', form: 'donut', basis: 'projected', budget: false })
    expect(billsConfig(undefined, 'receivable')).toEqual({ direction: 'receivable', window: 'month' })
  })
})

const item = (p: Partial<UpcomingItem>): UpcomingItem => ({
  kind: 'pending', date: '2026-11-25', description: 'x', amount: 100, currency: 'USD', amount_primary: 100, direction: 'payable',
  transfer: null, counts: true, overdue: false, bucket: 'later', id: null, recurring_id: null, account_id: null, account_name: null,
  counterpart_account_id: null, counterpart_account_name: null, category_id: null, category_name: null, category_icon: null,
  category_color: null, status: null, frequency: null, installment_number: null, total_installments: null, invoice_id: null, ...p,
})
const upcoming = (month: string, items: UpcomingItem[], extra: Partial<Upcoming> = {}): Upcoming => ({
  month, currency: 'USD', start: month, end: month, today: '2026-11-20', payables: { total: 0, overdue: 0, count: 0, by_bucket: {} },
  receivables: { total: 0, overdue: 0, count: 0, by_bucket: {} }, net: 0, internal_transfers: 0, fx_adjustment: 0,
  unconverted_currencies: [], item_count: items.length, items, ...extra,
})

describe('rolling window', () => {
  it('keeps overdue and the next 30 days across two months and totals only what counts', () => {
    const nov = upcoming('2026-11-01', [
      item({ description: 'late', date: '2026-11-10', overdue: true, bucket: 'overdue', amount_primary: 50 }),
      item({ description: 'rent', date: '2026-11-25', amount_primary: 1000 }),
      item({ description: 'pay in', date: '2026-11-28', direction: 'receivable', amount_primary: 300, bucket: 'next_7_days' }),
      item({ description: 'own transfer', date: '2026-11-26', transfer: 'internal', counts: false, amount_primary: 200 }),
    ])
    const dec = upcoming('2026-12-01', [
      item({ description: 'in window', date: '2026-12-20', amount_primary: 70 }),
      item({ description: 'outside', date: '2026-12-21', amount_primary: 999 }),
    ], { unconverted_currencies: ['JPY'] })
    const r = rollingUpcoming([nov, dec])
    expect(r.items.map((i) => i.description)).toEqual(['late', 'rent', 'own transfer', 'pay in', 'in window'])
    expect(r.payables).toEqual({ total: 1120, overdue: 50, count: 3, by_bucket: { overdue: 50, later: 1070 } })
    expect(r.receivables.total).toBe(300)
    expect(r.internal_transfers).toBe(200)
    expect(r.end).toBe('2026-12-20')
    expect(r.unconverted_currencies).toEqual(['JPY'])
  })
})

describe('donut slices', () => {
  const line = (id: string, projected: number, confirmed = 0): CategoryLine => ({ category_id: id, name: id, icon: null, color: null, confirmed, projected })
  it('five largest by the chosen basis, the rest as one, nothing at zero', () => {
    const lines = ['a', 'b', 'c', 'd', 'e', 'f', 'g'].map((id, i) => line(id, 100 - i * 10, id === 'a' ? 5 : 0))
    const slices = categorySlices(lines, 'projected', 'Other')
    expect(slices.map((s) => [s.key, s.value])).toEqual([['a', 100], ['b', 90], ['c', 80], ['d', 70], ['e', 60], ['other', 90]])
    expect(categorySlices(lines, 'confirmed', 'Other').map((s) => s.key)).toEqual(['a'])
  })
})
