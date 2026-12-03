import { type ReactNode, useMemo, useState } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, ArrowLeftRight, CircleDashed, Clock, Info, Repeat, SkipForward } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useIsMobile } from '@/hooks/use-mobile'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency, ltrAmount } from '@/lib/format'
import { extractApiError } from '@/lib/api-errors'
import { cn } from '@/lib/utils'
import { showDate } from '@/fork/recurring-lifecycle/format'
import { provisionDescription } from '@/fork/recurring-provision/projected-description'

import { ledgerApi, optionParams } from './api'
import type { LedgerAction } from './actions'
import { LedgerRowMenu } from './ledger-actions'
import { useLedgerActions, type PageHandlers } from './use-ledger-actions'
import { LedgerSummary } from './ledger-summary'
import { AccountMark } from '@/fork/account-appearance/account-mark' // fork #119
import type { LedgerOptions, LedgerParams, LedgerResponse, LedgerRow } from './types'

const PAGE = 200

export interface LedgerScreenProps {
  from: string
  to: string
  /** The page's account filter; empty = every open account. */
  accountIds: string[]
  /** The page's visibility filters: they hide rows, the balances stay those of the accounts. */
  filters: Pick<LedgerParams, 'q' | 'category_ids' | 'tags' | 'payee_id' | 'type' | 'status' | 'min_amount' | 'max_amount'>
  canWrite: boolean
  page: PageHandlers
  /** False while the selected accounts are not known yet. */
  enabled?: boolean
  /** Drawn above the summary with the per-account balances of the last answer (the account selector). */
  toolbar?: (data: LedgerResponse | undefined) => ReactNode
}

/**
 * Fork #97 (L1 to L6): the Transactions page as a ledger. The opening balance, then every row of the range in
 * date order with the balance after it, future occurrences included; every figure comes from
 * `GET /api/transactions/ledger`. Viewing writes nothing.
 */
export function LedgerScreen({ from, to, accountIds, filters, canWrite, page, enabled = true, toolbar }: LedgerScreenProps) {
  const { t } = useTranslation()
  const [options, setOptions] = useState<LedgerOptions>({ show: 'all', recurring: null, installments: null, transfers: null })
  const params: LedgerParams = useMemo(() => ({
    from,
    to,
    account_ids: accountIds.length ? accountIds : undefined,
    ...filters,
    ...optionParams(options),
    limit: PAGE,
  }), [from, to, accountIds, filters, options])
  const query = useInfiniteQuery({
    queryKey: ['transactions', 'ledger', params],
    queryFn: ({ pageParam }) => ledgerApi.get({ ...params, cursor: pageParam ?? undefined }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled,
  })
  const first = query.data?.pages[0]
  const rows = query.data?.pages.flatMap((p) => p.rows) ?? []
  const actions = useLedgerActions({ canWrite, today: first?.today ?? new Date().toISOString().slice(0, 10), page })

  return (
    <div className="grid gap-3 px-4 sm:px-5" data-testid="ledger-view">
      {toolbar?.(first)}
      {first ? <LedgerSummary data={first} /> : !query.isError && <Skeleton className="h-40 w-full rounded-xl" />}
      <LedgerOptionsBar options={options} onChange={setOptions} hidden={first?.hidden_rows ?? 0} />
      <div className="overflow-hidden rounded-xl border bg-card">
        {query.isError && !first ? (
          <p className="p-4 text-sm text-destructive" role="alert" data-testid="ledger-error">
            {extractApiError(query.error, t('common.error'))}
          </p>
        ) : query.isLoading || !first ? (
          <div className="grid gap-2 p-4">
            {[0, 1, 2, 3].map((n) => <Skeleton key={n} className="h-8 w-full" />)}
          </div>
        ) : (
          <LedgerTable data={first} rows={rows} canWrite={canWrite} onAction={actions.handle} />
        )}
        {query.hasNextPage && (
          <div className="border-t p-3 text-center">
            <Button variant="outline" size="sm" onClick={() => query.fetchNextPage()} disabled={query.isFetchingNextPage} data-testid="ledger-more">
              {t('fork.ledger.more')}
            </Button>
          </div>
        )}
      </div>
      {actions.dialogs}
    </div>
  )
}

function LedgerOptionsBar({ options, onChange, hidden }: { options: LedgerOptions; onChange: (o: LedgerOptions) => void; hidden: number }) {
  const { t } = useTranslation()
  const tri = (value: boolean | null) => (value === null ? 'any' : value ? 'yes' : 'no')
  const fromTri = (value: string) => (value === 'any' ? null : value === 'yes')
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="ledger-options">
      <Select value={options.show} onValueChange={(v) => onChange({ ...options, show: v as LedgerOptions['show'] })}>
        <SelectTrigger className="h-8 w-auto min-w-36" aria-label={t('fork.ledger.options.show')} data-testid="ledger-show"><SelectValue /></SelectTrigger>
        <SelectContent>
          {(['all', 'confirmed', 'pending', 'projected', 'overdue'] as const).map((v) => (
            <SelectItem key={v} value={v}>{t(`fork.ledger.options.shows.${v}`)}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select value={tri(options.recurring)} onValueChange={(v) => onChange({ ...options, recurring: fromTri(v) })}>
        <SelectTrigger className="h-8 w-auto min-w-32" aria-label={t('fork.ledger.options.recurring')}><SelectValue /></SelectTrigger>
        <SelectContent>
          {(['any', 'yes', 'no'] as const).map((v) => <SelectItem key={v} value={v}>{t(`fork.ledger.options.recurringValues.${v}`)}</SelectItem>)}
        </SelectContent>
      </Select>
      <Select value={tri(options.installments)} onValueChange={(v) => onChange({ ...options, installments: fromTri(v) })}>
        <SelectTrigger className="h-8 w-auto min-w-32" aria-label={t('fork.ledger.options.installments')}><SelectValue /></SelectTrigger>
        <SelectContent>
          {(['any', 'yes', 'no'] as const).map((v) => <SelectItem key={v} value={v}>{t(`fork.ledger.options.installmentValues.${v}`)}</SelectItem>)}
        </SelectContent>
      </Select>
      <Select value={options.transfers ?? 'any'} onValueChange={(v) => onChange({ ...options, transfers: v === 'any' ? null : (v as LedgerOptions['transfers']) })}>
        <SelectTrigger className="h-8 w-auto min-w-32" aria-label={t('fork.ledger.options.transfers')}><SelectValue /></SelectTrigger>
        <SelectContent>
          {(['any', 'in', 'out', 'internal'] as const).map((v) => <SelectItem key={v} value={v}>{t(`fork.ledger.options.transferValues.${v}`)}</SelectItem>)}
        </SelectContent>
      </Select>
      {hidden > 0 && (
        <span className="flex items-center gap-1 text-xs text-muted-foreground" data-testid="ledger-hidden-note">
          <Info size={13} />
          {t('fork.ledger.hiddenNote', { count: hidden })}
        </span>
      )}
    </div>
  )
}

function useMoney(currency: string) {
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  return (value: string | number, signed = false, own = currency) => {
    const n = Number(value)
    const text = formatCurrency(signed ? n : Math.abs(n), own, locale)
    return mask(ltrAmount(signed && n > 0 ? `+${text}` : text))
  }
}

const MUTED_STATES = new Set(['projected_recurring', 'invoice_expected', 'skipped', 'adjustment'])

function LedgerTable({ data, rows, canWrite, onAction }: {
  data: LedgerResponse
  rows: LedgerRow[]
  canWrite: boolean
  onAction: (row: LedgerRow, action: LedgerAction) => void
}) {
  const { t } = useTranslation()
  const isMobile = useIsMobile()
  const dateLocale = useDateLocale()
  const locale = useDisplayLocale()
  // #99: a provision's row is what its month has left; say what was spent.
  const describe = (row: LedgerRow) => provisionDescription(
    row.description, row.provision_used == null ? null : Number(row.provision_used), t, locale,
  )
  const money = useMoney(data.currency)
  const openingLabel = t('fork.ledger.opening', { date: showDate(data.from_date, dateLocale, true) })

  if (isMobile) {
    return (
      <ul className="divide-y" data-testid="ledger-rows">
        <li className="flex items-center justify-between px-3 py-2 text-sm font-medium" data-testid="ledger-opening">
          <span>{openingLabel}</span>
          <span className="tabular-nums">{money(data.projected.opening, true)}</span>
        </li>
        {rows.map((row) => (
          <li key={row.key} className={cn('flex gap-2 px-3 py-2', MUTED_STATES.has(row.state) && 'text-muted-foreground')} data-testid="ledger-row" data-state={row.state}>
            <div className="min-w-0 flex-1">
              <p className={cn('truncate text-sm', row.state === 'skipped' && 'line-through')}>{describe(row)}</p>
              <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
                <span className="tabular-nums">{showDate(row.date, dateLocale)}</span>
                {row.due_date && <span className="text-amber-700 dark:text-amber-400">{t('fork.ledger.due', { date: showDate(row.due_date, dateLocale) })}</span>}
                {row.account_name && <span className="flex min-w-0 items-center gap-1"><AccountMark accountId={row.account_id} /><span className="truncate">{row.account_name}</span></span>}
                <RowBadges row={row} />
              </p>
            </div>
            <div className="shrink-0 text-right">
              <p className={cn('text-sm font-medium tabular-nums', row.type === 'credit' && !row.counterpart && 'text-emerald-600 dark:text-emerald-400')}>
                {money(row.type === 'credit' ? row.amount : `-${row.amount}`, true, row.currency)}
              </p>
              <p className="text-xs tabular-nums text-muted-foreground" data-testid="ledger-running">{money(row.running_projected, true)}</p>
            </div>
            <LedgerRowMenu row={row} canWrite={canWrite} onAction={(a) => onAction(row, a)} />
          </li>
        ))}
        {!rows.length && <li className="px-3 py-6 text-center text-sm text-muted-foreground">{t('fork.ledger.empty')}</li>}
      </ul>
    )
  }

  return (
    <table className="w-full text-sm" data-testid="ledger-rows">
      <thead className="border-b bg-muted/40 text-xs text-muted-foreground">
        <tr>
          <th className="px-3 py-2 text-left font-medium">{t('fork.ledger.columns.date')}</th>
          <th className="px-3 py-2 text-left font-medium">{t('fork.ledger.columns.description')}</th>
          <th className="px-3 py-2 text-left font-medium">{t('fork.ledger.columns.account')}</th>
          <th className="px-3 py-2 text-left font-medium">{t('fork.ledger.columns.category')}</th>
          <th className="px-3 py-2 text-right font-medium">{t('fork.ledger.columns.amount')}</th>
          <th className="px-3 py-2 text-right font-medium">{t('fork.ledger.columns.balance')}</th>
          <th className="w-8"><span className="sr-only">{t('fork.ledger.columns.actions')}</span></th>
        </tr>
      </thead>
      <tbody className="divide-y">
        {data.order === 'asc' && (
          <tr className="font-medium" data-testid="ledger-opening">
            <td className="px-3 py-2" colSpan={5}>{openingLabel}</td>
            <td className="px-3 py-2 text-right tabular-nums">{money(data.projected.opening, true)}</td>
            <td aria-label={t('fork.ledger.summary.none')} />
          </tr>
        )}
        {rows.map((row) => (
          <tr key={row.key} className={cn('align-top', MUTED_STATES.has(row.state) && 'text-muted-foreground')} data-testid="ledger-row" data-state={row.state}>
            <td className="whitespace-nowrap px-3 py-2 tabular-nums">
              {showDate(row.date, dateLocale)}
              {row.due_date && <span className="block text-[11px] text-amber-700 dark:text-amber-400">{t('fork.ledger.due', { date: showDate(row.due_date, dateLocale) })}</span>}
            </td>
            <td className="max-w-0 px-3 py-2">
              <span className={cn('block truncate', row.state === 'skipped' && 'line-through')}>{row.kind === 'adjustment' ? t('fork.ledger.adjustment') : describe(row)}</span>
              <span className="mt-0.5 flex flex-wrap gap-1"><RowBadges row={row} /></span>
            </td>
            <td className="max-w-40 px-3 py-2"><span className="flex min-w-0 items-center gap-1.5"><AccountMark accountId={row.account_id} /><span className="truncate">{row.account_name ?? ''}</span></span></td>
            <td className="max-w-40 truncate px-3 py-2">{row.category_name ?? ''}</td>
            <td className={cn('whitespace-nowrap px-3 py-2 text-right tabular-nums', row.type === 'credit' && !row.counterpart && 'text-emerald-600 dark:text-emerald-400')}>
              {money(row.type === 'credit' ? row.amount : `-${row.amount}`, true, row.currency)}
            </td>
            <td className="whitespace-nowrap px-3 py-2 text-right font-medium tabular-nums" data-testid="ledger-running">{money(row.running_projected, true)}</td>
            <td className="px-1 py-1"><LedgerRowMenu row={row} canWrite={canWrite} onAction={(a) => onAction(row, a)} /></td>
          </tr>
        ))}
        {!rows.length && (
          <tr><td colSpan={7} className="px-3 py-6 text-center text-muted-foreground">{t('fork.ledger.empty')}</td></tr>
        )}
      </tbody>
    </table>
  )
}

/** Compact indicators (L4): state, recurrence, n/N, transfer direction and the other account. */
function RowBadges({ row }: { row: LedgerRow }) {
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const chip = 'inline-flex items-center gap-1 rounded border px-1.5 py-0 text-[11px] leading-5'
  const out = []
  if (row.state === 'pending_overdue' || row.state === 'overdue_occurrence') {
    out.push(
      <span key="overdue" className={cn(chip, 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300')} data-testid="ledger-badge-overdue">
        <AlertTriangle size={11} />
        {row.counts_from
          ? t('fork.ledger.badges.countsFrom', { date: showDate(row.counts_from, dateLocale) })
          : row.state === 'overdue_occurrence' && Number(row.effect) === 0 && !row.is_ignored
            ? t('fork.ledger.badges.notCounted')
            : t('fork.ledger.badges.overdue')}
      </span>,
    )
  } else if (row.state === 'pending_future') {
    out.push(<span key="pending" className={chip}><Clock size={11} />{t('fork.ledger.badges.pending')}</span>)
  } else if (row.state === 'projected_recurring') {
    out.push(<span key="projected" className={chip}><CircleDashed size={11} />{t('fork.ledger.badges.projected')}</span>)
  } else if (row.state === 'skipped') {
    out.push(<span key="skipped" className={chip}><SkipForward size={11} />{t('fork.ledger.badges.skipped')}</span>)
  } else if (row.state === 'invoice_expected') {
    out.push(<span key="invoice" className={chip}>{t('fork.ledger.badges.invoice')}</span>)
  } else if (row.state === 'adjustment') {
    out.push(<span key="adjustment" className={chip} title={t('fork.ledger.adjustmentHelp')}><Info size={11} />{t('fork.ledger.badges.adjustment')}</span>)
  }
  if (row.recurring_id) out.push(<span key="recurring" className={chip} title={t('fork.ledger.badges.recurring')}><Repeat size={11} /></span>)
  if ((row.total_installments ?? 0) > 1) {
    out.push(<span key="parcel" className={cn(chip, 'tabular-nums')}>{`${row.installment_number}/${row.total_installments}`}</span>)
  }
  if (row.direction) {
    out.push(
      <span key="transfer" className={chip} data-testid="ledger-badge-transfer">
        <ArrowLeftRight size={11} />
        {t(`fork.ledger.badges.transfer_${row.direction}`, { account: row.counterpart?.account_name ?? '' })}
      </span>,
    )
  }
  return <>{out}</>
}
