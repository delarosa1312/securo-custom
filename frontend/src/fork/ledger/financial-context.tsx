import { Fragment, useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'

import { AccountIcon } from '@/components/account-icon'
import { Skeleton } from '@/components/ui/skeleton'
import { AccountScopeEmpty, AccountScopeSelector, showsScopeEmpty, type AccountScope } from '@/fork/account-scope'
import { EffectiveScopeLine } from '@/fork/account-scope/effective-scope-line'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { useIsMobile } from '@/hooks/use-mobile'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { accounts as accountsApi } from '@/lib/api'
import { getAccountName, sortAccountsByDisplayName } from '@/lib/account-utils'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency, ltrAmount } from '@/lib/format'
import { monthRange } from '@/lib/month-utils'
import { cn } from '@/lib/utils'
import type { Account } from '@/types'

import { usePanelWidth } from './panel-width' // fork #145
import { ledgerApi } from './api'
import type { LedgerFigures, LedgerResponse } from './types'
import { hiddenResult, visibleResult } from './visible-result'
import { amountClass } from '@/fork/readability/amount-color' // fork #146

const OPEN_KEY = 'securo.transactions.contextOpen'

/** Stored choice wins; otherwise open on wide screens and folded on a phone. */
function readOpen(isMobile: boolean): boolean {
  try {
    const stored = localStorage.getItem(OPEN_KEY)
    if (stored !== null) return stored === '1'
  } catch {
    /* not remembered */
  }
  return !isMobile
}

/**
 * Fork #118, #142: the account table and the results of the selection, beside the list on wide screens (stacked
 * above it on a phone, folded by default). Figures are `GET /api/transactions/ledger` with no rows (limit 1), the
 * same server calculation as the Ledger mode; nothing is added up here, the Total row is the response's closing
 * figures. It asks only while open and never sends the page's visibility filters: balances do not depend on them.
 */
export function TransactionsContextPanel({
  scope,
  explicitIds,
  collectionIds,
  from,
  to,
  month,
  onScopeChange,
  selectable,
}: {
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
  const isMobile = useIsMobile()
  const [open, setOpen] = useState(() => readOpen(isMobile))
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
  const Toggle = open ? PanelLeftClose : PanelLeftOpen
  const panel = usePanelWidth()
  const startDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    const startX = e.clientX
    const startWidth = panel.width
    const rtl = document.documentElement.dir === 'rtl'
    const move = (ev: PointerEvent) => panel.set(startWidth + (rtl ? startX - ev.clientX : ev.clientX - startX))
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  return (
    <aside
      className={cn('relative mb-3 min-w-0 lg:sticky lg:top-4 lg:mb-0 lg:self-start', open && 'lg:w-[var(--ctx-w)]')}
      style={{ '--ctx-w': `${panel.width}px` } as React.CSSProperties}
      data-testid="transactions-context-panel"
      aria-label={t('fork.ledger.context.title')}
    >
      <section data-testid="financial-context">
        <button
          type="button"
          className="flex w-full items-center gap-1.5 rounded-lg border bg-card px-3 py-2 text-xs font-medium text-muted-foreground hover:text-foreground"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          data-testid="financial-context-toggle"
        >
          <Toggle className="size-3.5 shrink-0" aria-hidden />
          <span className={cn('truncate', !open && 'lg:sr-only')}>{t('fork.ledger.context.title')}</span>
        </button>
        {open && (
          <div className="mt-2 grid gap-3 rounded-xl border bg-card p-3 text-card-foreground">
            {selectable ? (
              <AccountScopeSelector
                scope={scope}
                variant="inline"
                onChange={onScopeChange}
                renderAccounts={(listed) => (
                  <AccountsTable listed={listed} data={query.data} scope={scope} loading={query.isPending && !none && ready} />
                )}
              />
            ) : (
              <AccountsTable listed={null} data={query.data} scope={scope} loading={query.isPending && !none && ready} />
            )}
            {selectable && <EffectiveScopeLine scope={scope} urlAccountCount={explicitIds.length} />}
            {selectable && explicitIds.length === 0 && showsScopeEmpty(scope) && <AccountScopeEmpty scope={scope} className="py-3" />}
            {query.isError && <p className="text-sm text-destructive" role="alert">{extractApiError(query.error, t('common.error'))}</p>}
            {query.data && <Results data={query.data} />}
            <p className="text-xs text-muted-foreground">{t('fork.ledger.context.legend')}</p>
          </div>
        )}
      </section>
      {open && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={t('fork.ledger.context.resize')}
          title={t('fork.ledger.context.resize')}
          data-testid="context-panel-resize"
          onPointerDown={startDrag}
          onDoubleClick={() => panel.set(null)}
          className="absolute inset-y-0 -end-3 hidden w-2 cursor-col-resize touch-none rounded hover:bg-primary/30 lg:block"
        />
      )}
    </aside>
  )
}

function useMoney(currency: string) {
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  return (value: string | number, signed = true) => {
    const n = Number(value)
    const text = formatCurrency(signed ? n : Math.abs(n), currency, locale)
    return mask(ltrAmount(signed && n > 0 ? `+${text}` : text))
  }
}

/** Every open account once, ticked or not, with the confirmed and projected figures the server gave for the ticked ones. */
function AccountsTable({
  listed,
  data,
  scope,
  loading,
}: {
  /** null = read-only (the Calendar's account comes from its filter). */
  listed: Account[] | null
  data: LedgerResponse | undefined
  scope: AccountScope
  loading: boolean
}) {
  const { t } = useTranslation()
  const { data: all } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list(), enabled: listed === null })
  const rows = listed ?? sortAccountsByDisplayName((all ?? []).filter((a) => !a.is_closed))
  const money = useMoney(data?.currency ?? 'USD')
  const figures = new Map((data?.accounts ?? []).map((a) => [a.account_id, a]))
  const selected = scope.accountIds ? new Set(scope.accountIds) : null
  if (loading && !data) return <Skeleton className="h-32 w-full rounded-lg" />
  return (
    <table className="w-full text-xs" data-testid="context-accounts">
      <thead>
        <tr className="text-muted-foreground">
          <th className="py-1 text-left font-normal"><span className="sr-only">{t('fork.ledger.summary.account')}</span></th>
          <th className="py-1 text-right font-normal">{t('fork.ledger.summary.confirmed')}</th>
          <th className="py-1 text-right font-normal">{t('fork.ledger.summary.projected')}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((account) => {
          const checked = selected ? selected.has(account.id) : true
          const row = figures.get(account.id)
          return (
            <Fragment key={account.id}>
              <tr className={cn(!checked && 'text-muted-foreground')} data-testid="context-account-row">
                <td colSpan={3} className="pt-1.5" title={getAccountName(account)}>
                  <label className={cn('flex min-w-0 items-center gap-1.5', listed && 'cursor-pointer')}>
                    {listed && (
                      <input
                        type="checkbox"
                        className="size-3.5 shrink-0 accent-primary"
                        checked={checked}
                        disabled={!scope.ready || !scope.canSave}
                        onChange={() => scope.toggle(account.id)}
                      />
                    )}
                    <AccountIcon account={account} size="xs" />
                    <span className="truncate">{getAccountName(account)}</span>
                  </label>
                </td>
              </tr>
              <tr className={cn(!checked && 'text-muted-foreground')}>
                <td aria-hidden="true"></td>
                <td className={`whitespace-nowrap pb-1 pl-3 text-right tabular-nums ${amountClass(row?.confirmed)}`}>{row ? money(row.confirmed) : ''}</td>
                <td className={`whitespace-nowrap pb-1 pl-3 text-right tabular-nums ${amountClass(row?.closing_projected)}`}>{row ? money(row.closing_projected) : ''}</td>
              </tr>
            </Fragment>
          )
        })}
      </tbody>
      {data && (
        <tfoot>
          <tr className="border-t font-semibold" data-testid="context-total">
            <td className="py-1.5">{t('fork.ledger.context.total')}</td>
            <td className={`whitespace-nowrap py-1.5 pl-3 text-right tabular-nums ${amountClass(data.confirmed.closing)}`}>{money(data.confirmed.closing)}</td>
            <td className={`whitespace-nowrap py-1.5 pl-3 text-right tabular-nums ${amountClass(data.projected.closing)}`}>{money(data.projected.closing)}</td>
          </tr>
        </tfoot>
      )}
    </table>
  )
}

const RESULT_LINES: { key: keyof LedgerFigures; label: string; strong?: boolean; group?: 'income' | 'expense' }[] = [
  { key: 'income', label: 'received', group: 'income' },
  { key: 'transfers_in', label: 'transfersIn', group: 'income' },
  { key: 'expense', label: 'paid', group: 'expense' },
  { key: 'transfers_out', label: 'transfersOut', group: 'expense' },
  { key: 'net', label: 'result', strong: true },
]
const DETAIL_LINES: { key: keyof LedgerFigures; label: string }[] = [
  { key: 'opening', label: 'opening' },
  { key: 'transfers_internal', label: 'internal' },
  { key: 'other', label: 'other' },
  { key: 'adjustment', label: 'adjustment' },
  { key: 'closing', label: 'closing' },
]

/** Income, Expenses and Result of the period; opening, internal moves and the rest sit behind Details. */
function Results({ data }: { data: LedgerResponse }) {
  const { t } = useTranslation()
  const [details, setDetails] = useState(false)
  const money = useMoney(data.currency)
  // The visible Result is the shown lines only; the rest of the server's net is a labelled line under Details.
  const value = (side: 'confirmed' | 'projected', key: keyof LedgerFigures | 'rest') =>
    key === 'rest' ? hiddenResult(data[side]) : key === 'net' ? visibleResult(data[side]) : data[side][key]
  const line = (key: keyof LedgerFigures | 'rest', label: string, strong?: boolean, signed = false) => (
    <tr key={key} className={cn(strong && 'border-t font-semibold')} data-testid={`ledger-figure-${key}`}>
      <td className={cn('py-1 pr-2', !strong && 'ps-3')}>{t(`fork.ledger.context.${label}`)}</td>
      <td className={`whitespace-nowrap py-1 pl-3 text-right tabular-nums ${amountClass(key === 'net' ? value('confirmed', key) : 0)}`}>{money(value('confirmed', key), signed || key === 'net')}</td>
      <td className={`whitespace-nowrap py-1 pl-3 text-right tabular-nums ${amountClass(key === 'net' ? value('projected', key) : 0)}`}>{money(value('projected', key), signed || key === 'net')}</td>
    </tr>
  )
  const detailVisible = DETAIL_LINES.filter(
    (l) => ['opening', 'closing'].includes(l.key) || Number(data.confirmed[l.key]) !== 0 || Number(data.projected[l.key]) !== 0,
  )
  return (
    <div data-testid="context-results">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-muted-foreground">
            <th className="py-1 text-left font-normal">{t('fork.ledger.context.results')}</th>
            <th className="py-1 text-right font-normal">{t('fork.ledger.summary.confirmed')}</th>
            <th className="py-1 text-right font-normal">{t('fork.ledger.summary.projected')}</th>
          </tr>
        </thead>
        <tbody>
          <tr><td colSpan={3} className="pt-1 font-medium">{t('fork.ledger.context.income')}</td></tr>
          {RESULT_LINES.filter((l) => l.group === 'income').map((l) => line(l.key, l.label))}
          <tr><td colSpan={3} className="pt-1 font-medium">{t('fork.ledger.context.expenses')}</td></tr>
          {RESULT_LINES.filter((l) => l.group === 'expense').map((l) => line(l.key, l.label))}
          {line('net', 'result', true)}
          {details && line('rest', 'rest', false, true)}
          {details && detailVisible.map((l) => line(l.key, l.label, false, true))}
        </tbody>
      </table>
      <button
        type="button"
        className="mt-1 text-xs font-medium text-primary hover:underline"
        aria-expanded={details}
        onClick={() => setDetails((v) => !v)}
        data-testid="context-details-toggle"
      >
        {t(details ? 'fork.ledger.context.hideDetails' : 'fork.ledger.context.details')}
      </button>
    </div>
  )
}
