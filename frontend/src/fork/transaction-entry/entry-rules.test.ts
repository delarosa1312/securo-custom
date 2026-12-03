import { describe, expect, it } from 'vitest'

import { currencyAfterAccountChange, defaultStatusFor } from './entry-rules'
import { effectiveMode, readFieldModes } from './field-visibility'

describe('transaction entry rules (#117)', () => {
  it('starts a future-dated row as pending and any other as posted', () => {
    expect(defaultStatusFor('2026-12-04', '2026-12-03')).toBe('pending')
    expect(defaultStatusFor('2026-12-03', '2026-12-03')).toBe('posted')
    expect(defaultStatusFor('2026-11-30', '2026-12-03')).toBe('posted')
  })

  it('follows the account currency unless the person chose one, and never on an existing row', () => {
    const base = { creating: true, deliberate: false, current: 'USD', accountCurrency: 'EUR' }
    expect(currencyAfterAccountChange(base)).toBe('EUR')
    expect(currencyAfterAccountChange({ ...base, deliberate: true })).toBe('USD')
    expect(currencyAfterAccountChange({ ...base, creating: false })).toBe('USD')
    expect(currencyAfterAccountChange({ ...base, accountCurrency: undefined })).toBe('USD')
  })

  it('reads field modes with collapsed as the default and ignores bad values', () => {
    expect(readFieldModes(undefined).payee).toBe('collapsed')
    expect(readFieldModes({ transaction_fields: { payee: 'always', notes: 'nonsense', splits: 'hidden' } })).toMatchObject({
      payee: 'always',
      notes: 'collapsed',
      splits: 'hidden',
    })
  })

  it('never hides a field that holds a value', () => {
    expect(effectiveMode('hidden', true)).toBe('collapsed')
    expect(effectiveMode('hidden', false)).toBe('hidden')
    expect(effectiveMode('always', true)).toBe('always')
  })
})
