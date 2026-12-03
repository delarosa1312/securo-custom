import { describe, expect, it } from 'vitest'

import { countsAsAvailable, resolveScope, toggled, withViewScope } from './resolve'

const acc = (id: string, type = 'checking', extra: { is_closed?: boolean; include_in_available?: boolean } = {}) => ({
  id,
  type,
  is_closed: extra.is_closed ?? false,
  include_in_available: extra.include_in_available,
})

const accounts = [
  acc('checking'),
  acc('wallet', 'wallet'),
  acc('reserve', 'savings', { include_in_available: false }),
  acc('card', 'credit_card'),
  acc('old', 'checking', { is_closed: true }),
]

describe('resolveScope', () => {
  it('all is every account, or the active Collection', () => {
    expect(resolveScope(null, 'all', accounts, null)).toBeNull()
    expect(resolveScope({ mode: 'all' }, 'available', accounts, ['card'])).toEqual(['card'])
  })

  it('available is the available balance accounts, within the Collection', () => {
    expect(resolveScope(null, 'available', accounts, null)).toEqual(['checking', 'wallet'])
    expect(resolveScope({ mode: 'available' }, 'all', accounts, ['wallet', 'reserve'])).toEqual(['wallet'])
  })

  it('custom is exactly the ticks, minus deleted accounts, and the Collection does not narrow it', () => {
    expect(resolveScope({ mode: 'custom', account_ids: ['reserve', 'gone'] }, 'all', accounts, ['card'])).toEqual(['reserve'])
    expect(resolveScope({ mode: 'custom', account_ids: [] }, 'all', accounts, null)).toEqual([])
  })

  it('a wallet-only Collection leaves all with no accounts', () => {
    expect(resolveScope(null, 'all', accounts, [])).toEqual([])
  })
})

describe('helpers', () => {
  it('countsAsAvailable follows F-001', () => {
    expect(accounts.filter(countsAsAvailable).map((a) => a.id)).toEqual(['checking', 'wallet'])
  })

  it('toggled starts from what the view shows', () => {
    expect(toggled(null, accounts, 'card')).toEqual(['checking', 'wallet', 'reserve', 'old'])
    expect(toggled(['checking'], accounts, 'card')).toEqual(['checking', 'card'])
  })

  it('withViewScope replaces or removes one view only', () => {
    const items = [{ id: 'a', scope: { mode: 'all' as const } }, { id: 'b', scope: { mode: 'available' as const } }]
    expect(withViewScope(items, 'a', null)).toEqual([items[1]])
    expect(withViewScope(items, 'b', { mode: 'custom', account_ids: [] })).toEqual([
      items[0],
      { id: 'b', scope: { mode: 'custom', account_ids: [] } },
    ])
  })
})
