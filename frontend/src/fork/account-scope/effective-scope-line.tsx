import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { accounts as accountsApi } from '@/lib/api'
import { sortAccountsByDisplayName } from '@/lib/account-utils'
import type { Account } from '@/types'
import type { AccountScope } from './types'
import { useScopeSummary } from './scope-helpers'

const isOpen = (account: Account) => !account.is_closed

/**
 * Fork #118: one sentence saying which accounts a view covers and why: the view's own selection, the Collection
 * chosen at the top of the page, or an account filter from the link. Words only; it changes nothing.
 */
export function EffectiveScopeLine({
  scope,
  urlAccountCount = 0,
  className,
}: {
  scope: AccountScope
  /** Accounts named by the page's own filter (link or filter bar); they win over the saved selection. */
  urlAccountCount?: number
  className?: string
}) {
  const { t } = useTranslation()
  const { activeCollection } = useCollectionFilter()
  const { data } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const listed = useMemo(() => sortAccountsByDisplayName((data ?? []).filter(isOpen)), [data])
  const summary = useScopeSummary(scope, listed)
  if (!scope.ready) return null
  let source: string
  if (urlAccountCount > 0) {
    source = t('fork.accountScope.line.url', { count: urlAccountCount })
  } else if (scope.mode === 'custom') {
    source = activeCollection
      ? t('fork.accountScope.line.viewOverrides', { name: activeCollection.name })
      : t('fork.accountScope.line.view')
  } else {
    source = activeCollection
      ? t('fork.accountScope.line.collection', { name: activeCollection.name })
      : t('fork.accountScope.line.view')
  }
  const what = urlAccountCount > 0 ? t('fork.accountScope.line.filtered', { count: urlAccountCount }) : summary
  return (
    <p className={className ?? 'text-[11px] text-muted-foreground'} data-testid="effective-scope-line" aria-live="polite">
      {t('fork.accountScope.line.text', { what, source })}
    </p>
  )
}
