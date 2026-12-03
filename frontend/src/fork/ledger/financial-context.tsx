import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'

import { Skeleton } from '@/components/ui/skeleton'
import { AccountScopeEmpty, AccountScopeSelector, showsScopeEmpty, type AccountScope } from '@/fork/account-scope'
import { EffectiveScopeLine } from '@/fork/account-scope/effective-scope-line'
import { extractApiError } from '@/lib/api-errors'
import { monthRange } from '@/lib/month-utils'

import { ledgerApi } from './api'
import { scopeBalances } from './scope-balances'
import { LedgerSummary } from './ledger-summary'

const OPEN_KEY = 'securo.transactions.contextOpen'

function readOpen(): boolean {
  try {
    return localStorage.getItem(OPEN_KEY) === '1'
  } catch {
    return false
  }
}

/**
 * Fork #118: the account selection, the sentence saying what it covers, and the collapsible financial context
 * above Transactions' List and Calendar. The figures are `GET /api/transactions/ledger` with no rows (limit 1):
 * the same server calculation as the Ledger mode, nothing is added up here. It asks only while the panel is open.
 * The page's visibility filters are not sent: balances never depend on them.
 */
export function TransactionsScopeBar({
  scope,
  explicitIds,
  collectionIds,
  from,
  to,
  month,
  onScopeChange,
  selectable,
}: {
  /** The saved selection this mode uses; its selector is shown when `selectable`. */
  scope: AccountScope
  /** The page's own account filter (link or filter bar); it wins over the saved selection. */
  explicitIds: string[]
  /** The Collection's accounts when one is active (null = all); used where the mode has no saved selection. */
  collectionIds: string[] | null
  from: string
  to: string
  month: string
  onScopeChange: () => void
  selectable: boolean
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(readOpen)
  useEffect(() => {
    try {
      localStorage.setItem(OPEN_KEY, open ? '1' : '0')
    } catch {
      /* not remembered */
    }
  }, [open])
  const range = from && to ? { from, to } : monthRange(month)
  const ids = useMemo(() => {
    if (explicitIds.length > 0) return explicitIds
    return (selectable ? scope.accountIds : collectionIds) ?? []
  }, [explicitIds, selectable, scope.accountIds, collectionIds])
  const none = explicitIds.length === 0 && (selectable ? scope.isNone : collectionIds !== null && collectionIds.length === 0)
  const ready = explicitIds.length > 0 || !selectable || scope.ready
  const query = useQuery({
    queryKey: ['transactions', 'ledger', 'context', range.from, range.to, ids],
    queryFn: () => ledgerApi.get({ from: range.from, to: range.to, account_ids: ids.length ? ids : undefined, limit: 1 }),
    enabled: open && ready && !none,
  })

  return (
    <div className="mb-3 grid gap-2" data-testid="transactions-scope-bar">
      {selectable && (
        <AccountScopeSelector scope={scope} variant="inline" balances={scopeBalances(query.data)} onChange={onScopeChange} />
      )}
      {selectable && <EffectiveScopeLine scope={scope} urlAccountCount={explicitIds.length} />}
      {selectable && explicitIds.length === 0 && showsScopeEmpty(scope) && <AccountScopeEmpty scope={scope} className="py-3" />}
      <section aria-label={t('fork.ledger.context.title')} data-testid="financial-context">
        <button
          type="button"
          className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          data-testid="financial-context-toggle"
        >
          {open ? <ChevronDown className="size-3.5" aria-hidden /> : <ChevronRight className="size-3.5" aria-hidden />}
          {t('fork.ledger.context.title')}
        </button>
        {open && !none && (
          <div className="mt-2">
            {query.data ? (
              <>
                <LedgerSummary data={query.data} />
                <p className="mt-1 text-[11px] text-muted-foreground">{t('fork.ledger.context.legend')}</p>
              </>
            ) : query.isError ? (
              <p className="text-sm text-destructive" role="alert">{extractApiError(query.error, t('common.error'))}</p>
            ) : (
              <Skeleton className="h-40 w-full rounded-xl" />
            )}
          </div>
        )}
      </section>
    </div>
  )
}
