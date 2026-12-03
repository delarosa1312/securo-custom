import { useMemo } from 'react'

import { AccountScopeEmpty, AccountScopeSelector, useAccountScope, type ScopeBalance } from '@/fork/account-scope'
import { monthRange } from '@/lib/month-utils'

import type { PageHandlers } from './use-ledger-actions'
import { LedgerScreen } from './ledger-view'
import type { LedgerParams } from './types'

const TYPES = new Set(['debit', 'credit', 'transfer'])
const STATUSES = new Set(['posted', 'pending'])
/** #96's per-view selection: the ledger opens on the accounts counted as available. */
const VIEW_ID = 'ledger'

/**
 * The page's own state as the ledger's request: its range (the month on screen when the page shows all
 * history), its visibility filters, which hide rows and never change a balance, and the accounts: the page's
 * explicit account filter (the URL) when set, otherwise the ledger's own saved selection (#96).
 */
export function LedgerView(props: {
  from: string
  to: string
  month: string
  /** The page's explicit account filter (URL or on-page); it wins over the saved selection, as on the list. */
  accountIds: string[]
  /** After a change in the selector: the page drops its explicit filter. */
  onScopeChange: () => void
  q: string
  categoryIds: string[]
  tags: string[]
  payeeId: string
  type: string
  status: string
  minAmount: string
  maxAmount: string
  canWrite: boolean
  page: PageHandlers
}) {
  const { from, to, month, q, categoryIds, tags, payeeId, type, status, minAmount, maxAmount } = props
  const range = from && to ? { from, to } : monthRange(month)
  const filters = useMemo(() => {
    const amount = (value: string) => (value.trim() === '' || Number.isNaN(Number(value)) ? undefined : Number(value))
    return {
      q: q || undefined,
      category_ids: categoryIds.length ? categoryIds : undefined,
      tags: tags.length ? tags : undefined,
      payee_id: payeeId || undefined,
      type: TYPES.has(type) ? (type as LedgerParams['type']) : undefined,
      status: STATUSES.has(status) ? (status as LedgerParams['status']) : undefined,
      min_amount: amount(minAmount),
      max_amount: amount(maxAmount),
    }
  }, [q, categoryIds, tags, payeeId, type, status, minAmount, maxAmount])
  const scope = useAccountScope(VIEW_ID, { default: 'available' })
  const explicit = props.accountIds.length > 0
  // Nothing selected, or no account counts as available: say so instead of asking for every account.
  if (!explicit && scope.isNone) {
    return (
      <div className="grid gap-3 px-4 sm:px-5" data-testid="ledger-view">
        <div className="flex justify-end"><AccountScopeSelector scope={scope} onChange={props.onScopeChange} /></div>
        <AccountScopeEmpty scope={scope} className="py-4" />
      </div>
    )
  }
  const balances = (data?: { accounts: { account_id: string; confirmed: string }[]; currency: string }) =>
    Object.fromEntries((data?.accounts ?? []).map((a): [string, ScopeBalance] => [a.account_id, { amount: a.confirmed, currency: data!.currency }]))
  return (
    <LedgerScreen
      from={range.from}
      to={range.to}
      accountIds={explicit ? props.accountIds : (scope.queryIds ?? [])}
      enabled={explicit || (scope.ready && !scope.isNone)}
      toolbar={(data) => (
        <div className="flex justify-end">
          <AccountScopeSelector scope={scope} balances={balances(data)} onChange={props.onScopeChange} />
        </div>
      )}
      filters={filters}
      canWrite={props.canWrite}
      page={props.page}
    />
  )
}
