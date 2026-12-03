import { describe, expect, it } from 'vitest'
import { defaultFullWidth, pageKey, readFullWidth, widthClass } from './page-width'

describe('page width', () => {
  it('keys pages by first segment and splits the account detail', () => {
    expect(pageKey('/')).toBe('dashboard')
    expect(pageKey('/transactions')).toBe('transactions')
    expect(pageKey('/accounts')).toBe('accounts')
    expect(pageKey('/accounts/abc')).toBe('account-detail')
    expect(pageKey('/rules/')).toBe('rules')
  })

  it('starts the wide pages full width and the rest boxed', () => {
    for (const key of ['dashboard', 'transactions', 'reports', 'budgets', 'account-detail']) expect(defaultFullWidth(key)).toBe(true)
    for (const key of ['rules', 'accounts', 'plugins', 'workspace']) expect(defaultFullWidth(key)).toBe(false)
  })

  it('lets a saved choice win over the default, in both directions', () => {
    expect(readFullWidth({ page_width: { transactions: false, rules: true } }, 'transactions')).toBe(false)
    expect(readFullWidth({ page_width: { transactions: false, rules: true } }, 'rules')).toBe(true)
    expect(readFullWidth({ page_width: { rules: true } }, 'budgets')).toBe(true)
    expect(readFullWidth(null, 'rules')).toBe(false)
    expect(readFullWidth({ page_width: 'bad' }, 'dashboard')).toBe(true)
  })

  it('off keeps the 1280 px box', () => {
    expect(widthClass(false)).toBe('max-w-7xl')
    expect(widthClass(true)).toBe('max-w-none')
  })
})
