import { useMemo, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChevronsUpDown, RotateCcw, Wallet } from 'lucide-react'

import { AccountIcon } from '@/components/account-icon'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { useIsMobile } from '@/hooks/use-mobile'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { accounts as accountsApi } from '@/lib/api'
import { getAccountName, sortAccountsByDisplayName } from '@/lib/account-utils'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Account } from '@/types'
import type { AccountScope } from './types'
import { useScopeSummary, withOnChange } from './scope-helpers'
import { Shortcut } from './scope-shortcut'
import { InlineScope } from './account-scope-inline'

export interface ScopeBalance {
  amount: number | string
  currency: string
  /** Fork #118: shown beside the confirmed amount when given (the ledger's projected closing). */
  projected?: number | string
}

interface Props {
  scope: AccountScope
  /** Per account id, shown beside the account when given; formatted only, never summed here. */
  balances?: Record<string, ScopeBalance>
  /** Which accounts are listed; every open account by default. */
  accountFilter?: (account: Account) => boolean
  align?: 'start' | 'end'
  /** Fork #118: `inline` lists the accounts in the page instead of behind a button. */
  variant?: 'popover' | 'inline'
  /** Fork #142: with `inline`, draws the account list itself. */
  renderAccounts?: (listed: Account[]) => ReactNode
  className?: string
  /** Called after any change made here, e.g. to drop a page's own URL filter. */
  onChange?: () => void
}

const isOpen = (account: Account) => !account.is_closed

/**
 * Fork #96: tick the accounts one view covers. Recalculates at once (no Apply);
 * All / Available / None and the Collections are shortcuts that fill the ticks.
 */
export function AccountScopeSelector({ scope: given, balances, accountFilter = isOpen, align = 'end', variant = 'popover', renderAccounts, className, onChange }: Props) {
  const scope = useMemo(() => withOnChange(given, onChange), [given, onChange])
  const { t } = useTranslation()
  const isMobile = useIsMobile()
  const [open, setOpen] = useState(false)
  const { data } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const listed = useMemo(() => sortAccountsByDisplayName((data ?? []).filter(accountFilter)), [data, accountFilter])
  const summary = useScopeSummary(scope, listed)

  const trigger = (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={!scope.ready || !scope.canSave}
      aria-haspopup="dialog"
      aria-expanded={open}
      aria-label={t('fork.accountScope.triggerLabel', { summary })}
      data-testid={`account-scope-${scope.viewId}`}
      className={cn('h-7 max-w-48 gap-1.5 px-2 text-[11px] font-medium', !scope.isDefault && 'border-primary/50', className)}
      onClick={isMobile ? () => setOpen(true) : undefined}
    >
      <Wallet className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">{summary}</span>
      <ChevronsUpDown className="size-3 shrink-0 opacity-60" aria-hidden />
    </Button>
  )
  if (variant === 'inline') {
    return <InlineScope scope={scope} listed={listed} balances={balances} className={className} renderAccounts={renderAccounts} />
  }
  const body = <ScopeBody scope={scope} listed={listed} balances={balances} summary={summary} />

  if (isMobile) {
    return (
      <>
        {trigger}
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent
            className="top-auto bottom-0 left-0 max-h-[85dvh] w-full max-w-full translate-x-0 translate-y-0 gap-3 overflow-y-auto rounded-t-2xl rounded-b-none p-4 sm:max-w-full"
          >
            <DialogTitle className="text-base">{t('fork.accountScope.title')}</DialogTitle>
            <DialogDescription className="sr-only">{t('fork.accountScope.hint')}</DialogDescription>
            {body}
          </DialogContent>
        </Dialog>
      </>
    )
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent align={align} className="w-80 p-3" aria-label={t('fork.accountScope.title')}>
        {body}
      </PopoverContent>
    </Popover>
  )
}

function ScopeBody({
  scope,
  listed,
  balances,
  summary,
}: {
  scope: AccountScope
  listed: Account[]
  balances?: Record<string, ScopeBalance>
  summary: string
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const { collections, activeCollection } = useCollectionFilter()
  const selected = useMemo(() => (scope.accountIds ? new Set(scope.accountIds) : null), [scope.accountIds])
  const presets = collections.filter((c) => c.account_ids.length > 0)

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="text-[11px] text-muted-foreground">{t('fork.accountScope.hint')}</p>
      <div role="group" aria-label={t('fork.accountScope.shortcuts')} className="flex flex-wrap gap-1.5">
        <Shortcut pressed={scope.mode === 'all'} onClick={scope.selectAll}>
          {t('fork.accountScope.all')}
        </Shortcut>
        <Shortcut pressed={scope.mode === 'available'} onClick={scope.selectAvailable}>
          {t('fork.accountScope.available')}
        </Shortcut>
        <Shortcut pressed={scope.mode === 'custom' && scope.isNone} onClick={scope.selectNone}>
          {t('fork.accountScope.none')}
        </Shortcut>
      </div>
      {presets.length > 0 && (
        <div role="group" aria-label={t('fork.accountScope.collections')} className="flex flex-col gap-1">
          <p className="text-[10.5px] font-semibold uppercase tracking-[0.08em] text-muted-foreground/70">
            {t('fork.accountScope.collections')}
          </p>
          <div className="flex flex-wrap gap-1.5">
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
        </div>
      )}
      {scope.mode !== 'custom' && activeCollection && (
        <p className="text-[11px] text-muted-foreground">
          {t('fork.accountScope.withinCollection', { name: activeCollection.name })}
        </p>
      )}
      {scope.mode === 'custom' && activeCollection && (
        <p className="text-[11px] text-muted-foreground">
          {t('fork.accountScope.overridesCollection', { name: activeCollection.name })}
        </p>
      )}
      <ul aria-label={t('fork.accountScope.accounts')} className="-mx-1 flex max-h-72 flex-col overflow-y-auto">
        {listed.map((account) => {
          const balance = balances?.[account.id]
          const checked = selected ? selected.has(account.id) : true
          return (
            <li key={account.id}>
              <label className="flex cursor-pointer items-center gap-2 rounded-md px-1 py-1.5 hover:bg-muted/60">
                <input
                  type="checkbox"
                  className="size-4 shrink-0 accent-primary"
                  checked={checked}
                  onChange={() => scope.toggle(account.id)}
                />
                <AccountIcon account={account} size="xs" />
                <span className="min-w-0 flex-1 truncate">{getAccountName(account)}</span>
                {balance && (
                  <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
                    {mask(formatCurrency(Number(balance.amount), balance.currency, locale))}
                    {balance.projected !== undefined && (
                      <span className="ml-1.5 opacity-70">
                        {t('fork.accountScope.projectedShort')} {mask(formatCurrency(Number(balance.projected), balance.currency, locale))}
                      </span>
                    )}
                  </span>
                )}
              </label>
            </li>
          )
        })}
        {listed.length === 0 && <li className="px-1 py-2 text-xs text-muted-foreground">{t('fork.accountScope.noAccounts')}</li>}
      </ul>
      <div className="flex items-center justify-between gap-2 border-t border-border pt-2">
        <span aria-live="polite" className="truncate text-[11px] text-muted-foreground">
          {summary}
        </span>
        {!scope.isDefault && (
          <Button type="button" variant="ghost" size="sm" className="h-7 gap-1 px-2 text-xs" onClick={scope.reset}>
            <RotateCcw className="size-3" aria-hidden />
            {t('fork.accountScope.reset')}
          </Button>
        )}
      </div>
    </div>
  )
}

/** What a view shows when nothing is ticked: it fetches nothing and offers all accounts back. */
export function AccountScopeEmpty({ scope, className }: { scope: AccountScope; className?: string }) {
  const { t } = useTranslation()
  return (
    <div className={cn('flex flex-col items-center gap-2 py-10 text-center text-sm text-muted-foreground', className)}>
      <p>{t('fork.accountScope.emptyText')}</p>
      <Button type="button" variant="outline" size="sm" onClick={scope.selectAll}>
        {t('fork.accountScope.all')}
      </Button>
    </div>
  )
}
