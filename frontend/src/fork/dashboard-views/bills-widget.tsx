// Fork #98: bills to pay or to receive this month, with totals over every item (not only the rows shown).
import { useRef } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertCircle, ArrowLeftRight } from 'lucide-react'
import { toast } from 'sonner'

import { transactions as transactionsApi } from '@/lib/api'
import { CategoryIcon } from '@/components/category-icon'
import { cn } from '@/lib/utils'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { currentMonth, shiftMonth } from '@/lib/month-utils'
import { provisionDescription } from '@/fork/recurring-provision/projected-description'
import type { Transaction } from '@/types'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type Bucket, type Direction, type Upcoming, type UpcomingItem } from './api'
import { BILL_DIRECTIONS, BILL_WINDOWS, billsConfig, type WidgetConfig } from './config'
import { Segmented, SeeAll, ViewBody, ViewCard } from './frame'
import { useFormat, useViewSelection } from './hooks'
import { BILL_ROWS, itemsOf, ROLLING_DAYS, rollingUpcoming, seeAllLink } from './logic'
import { DASHBOARD_VIEW_IDS } from './view-ids'

const BUCKETS: Bucket[] = ['overdue', 'today', 'tomorrow', 'next_7_days', 'later']

export function BillsWidget({ direction, month, currency, config, onConfig, onOpenTransaction }: {
  /** The side this widget starts on; its saved mode can show the other, or both (the old Upcoming). */
  direction: Direction
  month: string
  currency: string
  config?: WidgetConfig
  onConfig?: (patch: WidgetConfig) => void
  onOpenTransaction: (tx: Transaction) => void
}) {
  const { t } = useTranslation()
  const viewId = direction === 'payable' ? DASHBOARD_VIEW_IDS.payables : DASHBOARD_VIEW_IDS.receivables
  const mode = billsConfig(config, direction)
  const shown = mode.direction
  const rolling = mode.window === 'rolling'
  const { scope, selection, key, enabled } = useViewSelection(viewId, month, 'available')
  // The window's own days come from the server's today; the browser's month only picks which two months to read.
  const here = currentMonth()
  const query = useQuery<Upcoming>({
    queryKey: ['dashboard', 'fork-upcoming', shown, mode.window, rolling ? here : month, ...key],
    queryFn: async () => {
      const side = shown === 'both' ? undefined : shown
      if (!rolling) return dashboardViews.upcoming(selection, side, BILL_ROWS)
      // The next 30 days can reach into the following month: read both, then cut.
      const parts = await Promise.all(
        [here, shiftMonth(here, 1)].map((m) => dashboardViews.upcoming({ ...selection, month: m }, side, 500)),
      )
      return rollingUpcoming(parts)
    },
    enabled,
  })
  const f = useFormat(query.data?.currency ?? currency)
  const host = direction === 'payable' ? 'payables' : 'receivables'
  const label = shown === 'both' ? 'widgets.upcoming' : `fork.dashboardViews.${shown === 'payable' ? 'payables' : 'receivables'}`

  // Only the latest click opens its row, and a failed load says so.
  const latest = useRef<string | null>(null)
  const open = async (item: UpcomingItem) => {
    if (!item.id) return
    latest.current = item.id
    try {
      const tx = await transactionsApi.get(item.id)
      if (latest.current === item.id) onOpenTransaction(tx)
    } catch {
      if (latest.current === item.id) toast.error(t('widgets.loadFailed'))
    }
  }
  const modes = (
    <>
      <Segmented
        testId={`fork-${host}-direction`}
        label={t('fork.dashboardViews.bills.direction')}
        value={shown}
        onChange={(v) => onConfig?.({ direction: v })}
        options={BILL_DIRECTIONS.map((v) => ({ value: v, label: t(`fork.dashboardViews.bills.directions.${v}`) }))}
      />
      <Segmented
        testId={`fork-${host}-window`}
        label={t('fork.dashboardViews.bills.window')}
        value={mode.window}
        onChange={(v) => onConfig?.({ window: v })}
        options={BILL_WINDOWS.map((v) => ({ value: v, label: t(`fork.dashboardViews.bills.windows.${v}`) }))}
      />
    </>
  )

  return (
    <ViewCard
      testId={`fork-${host}`}
      title={t(`${label}.title`)}
      subtitle={query.data && t('fork.dashboardViews.rangeLine', { from: f.day(query.data.start), to: f.day(query.data.end) })}
      action={<><AccountScopeSelector scope={scope} />{shown !== 'both' && !rolling && <SeeAll to={seeAllLink(shown, month)} label={t('fork.dashboardViews.seeAll')} />}</>}
    >
      <div className="mb-3 flex flex-wrap gap-2">{modes}</div>
      <ViewBody scope={scope} query={query}>
        {(d) => {
          const items = itemsOf(d.items, shown).slice(0, BILL_ROWS)
          const more = rolling ? d.item_count - items.length : d.item_count - d.items.length
          const sides = shown === 'both' ? (['payables', 'receivables'] as const) : ([shown === 'payable' ? 'payables' : 'receivables'] as const)
          const buckets = sides.length === 1 ? d[sides[0]].by_bucket : {}
          return (
            <div className="flex flex-1 flex-col gap-2">
              <div className="flex flex-wrap items-end gap-x-6 gap-y-1">
                {sides.map((s) => (
                  <div key={s}>
                    <p className="text-3xl font-bold leading-tight tabular-nums" data-testid={`fork-${s}-total`}>{f.money(d[s].total)}</p>
                    <p className="text-xs text-muted-foreground">
                      {shown === 'both' && `${t(`fork.dashboardViews.${s}.title`)} · `}{t('fork.dashboardViews.itemCount', { count: d[s].count })}
                    </p>
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap gap-1">
                {BUCKETS.filter((b) => buckets[b]).map((b) => (
                  <span
                    key={b}
                    className={cn(
                      'rounded-full px-2 py-0.5 text-xs tabular-nums',
                      b === 'overdue' ? 'bg-rose-500/10 text-rose-600 dark:text-rose-400' : 'bg-muted text-muted-foreground',
                    )}
                  >
                    {b === 'overdue' && <AlertCircle size={11} className="me-1 inline" aria-hidden />}
                    {t(`fork.dashboardViews.bucket.${b}`)} {f.money(buckets[b] ?? 0)}
                  </span>
                ))}
              </div>
              {items.length === 0 ? (
                <p className="py-3 text-center text-sm text-muted-foreground">
                  {shown === 'both' ? t('widgets.upcoming.none', { days: ROLLING_DAYS }) : t(`${label}.none`)}
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {items.map((item, i) => (
                    <BillRow key={`${item.kind}-${item.id ?? item.recurring_id ?? item.invoice_id}-${item.date}-${i}`} item={item} f={f} onOpen={open} signed={shown === 'both'} />
                  ))}
                </ul>
              )}
              {more > 0 && (
                <p className="text-xs text-muted-foreground">{t('fork.dashboardViews.moreItems', { count: more })}</p>
              )}
              {d.unconverted_currencies.length > 0 && (
                <p className="flex items-start gap-1 text-xs text-amber-700 dark:text-amber-400">
                  <AlertCircle size={12} className="mt-0.5 shrink-0" />
                  <span>{t('fork.dashboardViews.unconverted', { currencies: d.unconverted_currencies.join(', ') })}</span>
                </p>
              )}
              {d.internal_transfers > 0 && (
                <p className="text-xs text-muted-foreground">
                  {t('fork.dashboardViews.internalTransfers', { amount: f.money(d.internal_transfers) })}
                </p>
              )}
            </div>
          )
        }}
      </ViewBody>
    </ViewCard>
  )
}

function BillRow({ item, f, onOpen, signed }: {
  item: UpcomingItem
  f: ReturnType<typeof useFormat>
  onOpen: (item: UpcomingItem) => void
  /** Both sides in one list: a plus or minus says which way the money goes. */
  signed: boolean
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const amount = item.amount_primary ?? item.amount
  const code = item.amount_primary != null ? undefined : item.currency
  const detail = [
    item.transfer && item.counterpart_account_name
      ? t(`fork.dashboardViews.transfer.${item.transfer}`, { account: item.counterpart_account_name })
      : item.account_name,
    item.total_installments ? `${item.installment_number}/${item.total_installments}` : null,
    !item.counts ? t('fork.dashboardViews.notCounted') : null,
  ].filter(Boolean).join(' · ')
  const body = (
    <>
      <span className={cn('w-14 shrink-0 text-xs tabular-nums', item.bucket === 'overdue' ? 'font-medium text-rose-600 dark:text-rose-400' : 'text-muted-foreground')}>
        {item.bucket === 'overdue' && <AlertCircle size={11} className="me-0.5 inline" aria-label={t('fork.dashboardViews.bucket.overdue')} />}
        {f.day(item.date)}
      </span>
      {item.transfer
        ? <ArrowLeftRight size={14} className="shrink-0 text-muted-foreground" />
        : <CategoryIcon icon={item.category_icon} color={item.category_color} size="sm" />}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm">{provisionDescription(item.description, item.provision_used, t, locale)}</span>
        {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
      </span>
      <span className={cn('w-24 shrink-0 text-end text-sm tabular-nums', item.counts ? 'font-semibold' : 'text-muted-foreground', signed && item.direction === 'receivable' && 'text-emerald-600 dark:text-emerald-400')}>
        {signed && (item.direction === 'receivable' ? '+' : '-')}{f.money(amount, code)}
      </span>
    </>
  )
  const row = 'flex w-full items-center gap-2 py-1.5 text-start first:pt-0 last:pb-0'
  return (
    <li>
      {item.id ? (
        <button type="button" className={cn(row, 'hover:bg-muted/40')} onClick={() => onOpen(item)}>{body}</button>
      ) : item.invoice_id ? (
        <Link to={`/invoices/${item.invoice_id}`} className={cn(row, 'hover:bg-muted/40')}>{body}</Link>
      ) : item.recurring_id ? (
        <Link to="/recurring" className={cn(row, 'hover:bg-muted/40')}>{body}</Link>
      ) : (
        <div className={row}>{body}</div>
      )}
    </li>
  )
}
