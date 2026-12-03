import type { ScopeBalance } from '@/fork/account-scope'

import type { LedgerResponse } from './types'

/** The per-account balances the selector shows beside each account: confirmed, and projected at the range's end. */
export function scopeBalances(data?: LedgerResponse): Record<string, ScopeBalance> {
  return Object.fromEntries(
    (data?.accounts ?? []).map((a): [string, ScopeBalance] => [
      a.account_id,
      { amount: a.confirmed, currency: data!.currency, projected: a.closing_projected },
    ]),
  )
}
