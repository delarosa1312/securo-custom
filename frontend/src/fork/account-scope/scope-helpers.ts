import { useTranslation } from 'react-i18next'

import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { getAccountName } from '@/lib/account-utils'
import type { Account } from '@/types'
import type { AccountScope } from './types'

/** The same scope, calling `onChange` after each action taken through it. */
export function withOnChange(scope: AccountScope, onChange?: () => void): AccountScope {
  if (!onChange) return scope
  const after = <A extends unknown[]>(action: (...args: A) => void) => (...args: A) => {
    action(...args)
    onChange()
  }
  return {
    ...scope,
    setAccountIds: after(scope.setAccountIds),
    toggle: after(scope.toggle),
    selectAll: after(scope.selectAll),
    selectAvailable: after(scope.selectAvailable),
    selectNone: after(scope.selectNone),
    applyCollection: after(scope.applyCollection),
    reset: after(scope.reset),
  }
}

/** The words the trigger shows: what the view covers now. */
export function useScopeSummary(scope: AccountScope, listed: Account[]): string {
  const { t } = useTranslation()
  const { activeCollection } = useCollectionFilter()
  if (scope.isNone) return t('fork.accountScope.summary.none')
  if (scope.mode === 'all') {
    return activeCollection ? activeCollection.name : t('fork.accountScope.summary.all')
  }
  const count = scope.accountIds?.length ?? listed.length
  if (scope.mode === 'available') return t('fork.accountScope.summary.available', { count })
  if (count === 1) {
    const only = listed.find((account) => account.id === scope.accountIds?.[0])
    if (only) return getAccountName(only)
  }
  return t('fork.accountScope.summary.some', { count, total: listed.length })
}

/** True when someone chose no accounts (not when the global Collection simply has none). */
export const showsScopeEmpty = (scope: AccountScope) => scope.isNone && scope.mode === 'custom'
