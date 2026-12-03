import type { Account } from '@/types'
import { hasAvailableSetting, isIncludedInAvailable } from '@/fork/available-balance/available-account'
import type { ScopeDefault, StoredScope, ViewScopeItem } from './types'

type ScopeAccount = Pick<Account, 'id' | 'type' | 'is_closed' | 'include_in_available'>

/** Same accounts as the available balance (F-001): open checking, savings and wallets switched on. */
export function countsAsAvailable(account: Omit<ScopeAccount, 'id'>): boolean {
  return hasAvailableSetting(account.type) && !account.is_closed && isIncludedInAvailable(account)
}

/**
 * The accounts a view shows. `all` and `available` stay within the active global
 * Collection (`collectionIds`, null when none); a custom list is exactly what was ticked,
 * minus accounts that no longer exist.
 */
export function resolveScope(
  stored: StoredScope | null,
  defaultMode: ScopeDefault,
  accounts: readonly ScopeAccount[],
  collectionIds: readonly string[] | null,
): string[] | null {
  const mode = stored?.mode ?? defaultMode
  if (mode === 'custom') {
    const known = new Set(accounts.map((account) => account.id))
    return (stored?.account_ids ?? []).filter((id) => known.has(id))
  }
  const inCollection = collectionIds ? new Set(collectionIds) : null
  if (mode === 'all') return collectionIds ? [...collectionIds] : null
  return accounts.filter((a) => countsAsAvailable(a) && (!inCollection || inCollection.has(a.id))).map((a) => a.id)
}

/** The saved list with one view's selection replaced, or removed when `scope` is null. */
export function withViewScope(items: readonly ViewScopeItem[], viewId: string, scope: StoredScope | null): ViewScopeItem[] {
  const others = items.filter((item) => item.id !== viewId)
  return scope ? [...others, { id: viewId, scope }] : others
}

/** A custom list after ticking or unticking one account, starting from what the view shows now. */
export function toggled(current: string[] | null, accounts: readonly { id: string }[], accountId: string): string[] {
  const base = current ?? accounts.map((account) => account.id)
  return base.includes(accountId) ? base.filter((id) => id !== accountId) : [...base, accountId]
}
