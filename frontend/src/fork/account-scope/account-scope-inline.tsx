import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { RotateCcw } from 'lucide-react'

import { AccountIcon } from '@/components/account-icon'
import { Button } from '@/components/ui/button'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { getAccountName } from '@/lib/account-utils'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Account } from '@/types'
import type { AccountScope } from './types'
import type { ScopeBalance } from './account-scope-selector'
import { Shortcut } from './scope-shortcut'

/**
 * Fork #118: the same selection as the popover, always on the page. One click ticks or unticks an account;
 * unticked accounts stay listed; All / Available / None and the Collections fill the ticks. The selection is
 * the view's own: nothing here touches an account's settings or a Collection.
 */
export function InlineScope({
  scope,
  listed,
  balances,
  className,
  renderAccounts,
}: {
  scope: AccountScope
  listed: Account[]
  balances?: Record<string, ScopeBalance>
  className?: string
  /** Fork #142: draws the accounts itself (a table) in place of the chips; shortcuts and Collections stay. */
  renderAccounts?: (listed: Account[]) => ReactNode
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { collections } = useCollectionFilter()
  const presets = collections.filter((c) => c.account_ids.length > 0)
  const selected = scope.accountIds ? new Set(scope.accountIds) : null
  const disabled = !scope.ready || !scope.canSave

  return (
    <div className={cn('flex flex-col gap-2 text-sm', className)} data-testid={`account-scope-inline-${scope.viewId}`}>
      <div className="flex flex-wrap items-center gap-1.5">
        <div role="group" aria-label={t('fork.accountScope.shortcuts')} className="flex flex-wrap gap-1.5">
          <Shortcut pressed={scope.mode === 'all'} onClick={scope.selectAll}>{t('fork.accountScope.all')}</Shortcut>
          <Shortcut pressed={scope.mode === 'available'} onClick={scope.selectAvailable}>{t('fork.accountScope.available')}</Shortcut>
          <Shortcut pressed={scope.mode === 'custom' && scope.isNone} onClick={scope.selectNone}>{t('fork.accountScope.none')}</Shortcut>
        </div>
        {presets.length > 0 && (
          <div role="group" aria-label={t('fork.accountScope.collections')} className="flex flex-wrap gap-1.5">
            {presets.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => scope.applyCollection(c.id)}
                className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-[11px] hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                aria-label={t('fork.accountScope.usePreset', { name: c.name })}
              >
                <span className="size-2 rounded-full" style={{ backgroundColor: c.color }} aria-hidden />
                {c.name}
              </button>
            ))}
          </div>
        )}
        {!scope.isDefault && (
          <Button type="button" variant="ghost" size="sm" className="h-6 gap-1 px-2 text-xs" onClick={scope.reset}>
            <RotateCcw className="size-3" aria-hidden />
            {t('fork.accountScope.reset')}
          </Button>
        )}
      </div>
      {renderAccounts ? renderAccounts(listed) : <ul aria-label={t('fork.accountScope.accounts')} className="flex flex-wrap gap-1.5">
        {listed.map((account) => {
          const balance = balances?.[account.id]
          const checked = selected ? selected.has(account.id) : true
          return (
            <li key={account.id}>
              <label
                className={cn(
                  'flex cursor-pointer items-center gap-1.5 rounded-lg border px-2 py-1 text-xs hover:bg-muted/60',
                  checked ? 'border-primary/40 bg-primary/5' : 'border-border text-muted-foreground',
                  disabled && 'cursor-not-allowed opacity-60',
                )}
              >
                <input
                  type="checkbox"
                  className="size-3.5 shrink-0 accent-primary"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => scope.toggle(account.id)}
                />
                <AccountIcon account={account} size="xs" />
                <span className="max-w-40 truncate">{getAccountName(account)}</span>
                {balance && (
                  <span className="tabular-nums text-muted-foreground">
                    {mask(formatCurrency(Number(balance.amount), balance.currency, locale))}
                    {balance.projected !== undefined && (
                      <span className="ml-1 opacity-70">
                        {t('fork.accountScope.projectedShort')} {mask(formatCurrency(Number(balance.projected), balance.currency, locale))}
                      </span>
                    )}
                  </span>
                )}
              </label>
            </li>
          )
        })}
        {listed.length === 0 && <li className="text-xs text-muted-foreground">{t('fork.accountScope.noAccounts')}</li>}
      </ul>}
    </div>
  )
}
