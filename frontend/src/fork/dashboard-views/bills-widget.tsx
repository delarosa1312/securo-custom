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
import { provisionDescription } from '@/fork/recurring-provision/projected-description'
import type { Transaction } from '@/types'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type Bucket, type Direction, type Upcoming, type UpcomingItem } from './api'
import { SeeAll, ViewBody, ViewCard } from './frame'
import { useFormat, useViewSelection } from './hooks'
import { BILL_ROWS, seeAllLink } from './logic'
import { DASHBOARD_VIEW_IDS } from './view-ids'

const BUCKETS: Bucket[] = ['overdue', 'today', 'tomorrow', 'next_7_days', 'later']

export function BillsWidget({ direction, month, currency, onOpenTransaction }: {
  direction: Direction
  month: string
  currency: string
  onOpenTransaction: (tx: Transaction) => void
}) {
  const { t } = useTranslation()
  const viewId = direction === 'payable' ? DASHBOARD_VIEW_IDS.payables : DASHBOARD_VIEW_IDS.receivables
  const { scope, selection, key, enabled } = useViewSelection(viewId, month, 'available')
  const query = useQuery<Upcoming>({
    queryKey: ['dashboard', 'fork-upcoming', direction, ...key],
    queryFn: () => dashboardViews.upcoming(selection, direction, BILL_ROWS),
    enabled,
  })
  const f = useFormat(query.data?.currency ?? currency)
  const side = direction === 'payable' ? 'payables' : 'receivables'
  const label = `fork.dashboardViews.${side}`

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

  return (
    <ViewCard
      testId={`fork-${side}`}
      title={t(`${label}.title`)}
      subtitle={query.data && t('fork.dashboardViews.rangeLine', { from: f.day(query.data.start), to: f.day(query.data.end) })}
      action={<><AccountScopeSelector scope={scope} /><SeeAll to={seeAllLink(direction, month)} label={t('fork.dashboardViews.seeAll')} /></>}
    >
      <ViewBody scope={scope} query={query}>
        {(d) => {
          const totals = d[side]
          const more = d.item_count - d.items.length
          return (
            <div className="flex flex-1 flex-col gap-3">
              <div>
                <p className="text-2xl font-bold tabular-nums" data-testid={`fork-${side}-total`}>{f.money(totals.total)}</p>
                <p className="text-[11px] text-muted-foreground">{t('fork.dashboardViews.itemCount', { count: totals.count })}</p>
              </div>
              <div className="flex flex-wrap gap-1">
                {BUCKETS.filter((b) => totals.by_bucket[b]).map((b) => (
                  <span
                    key={b}
                    className={cn(
                      'rounded-full px-2 py-0.5 text-[11px] tabular-nums',
                      b === 'overdue' ? 'bg-rose-500/10 text-rose-600 dark:text-rose-400' : 'bg-muted text-muted-foreground',
                    )}
                  >
                    {t(`fork.dashboardViews.bucket.${b}`)} {f.money(totals.by_bucket[b] ?? 0)}
                  </span>
                ))}
              </div>
              {d.items.length === 0 ? (
                <p className="py-4 text-center text-sm text-muted-foreground">{t(`${label}.none`)}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {d.items.map((item, i) => (
                    <BillRow key={`${item.kind}-${item.id ?? item.recurring_id ?? item.invoice_id}-${item.date}-${i}`} item={item} f={f} onOpen={open} />
                  ))}
                </ul>
              )}
              {more > 0 && (
                <p className="text-[11px] text-muted-foreground">{t('fork.dashboardViews.moreItems', { count: more })}</p>
              )}
              {d.unconverted_currencies.length > 0 && (
                <p className="flex items-start gap-1 text-[11px] text-amber-700 dark:text-amber-400">
                  <AlertCircle size={12} className="mt-0.5 shrink-0" />
                  <span>{t('fork.dashboardViews.unconverted', { currencies: d.unconverted_currencies.join(', ') })}</span>
                </p>
              )}
              {d.internal_transfers > 0 && (
                <p className="text-[11px] text-muted-foreground">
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

function BillRow({ item, f, onOpen }: {
  item: UpcomingItem
  f: ReturnType<typeof useFormat>
  onOpen: (item: UpcomingItem) => void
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
      <span className={cn('w-14 shrink-0 text-[11px] tabular-nums', item.bucket === 'overdue' ? 'font-medium text-rose-600 dark:text-rose-400' : 'text-muted-foreground')}>
        {f.day(item.date)}
      </span>
      {item.transfer
        ? <ArrowLeftRight size={14} className="shrink-0 text-muted-foreground" />
        : <CategoryIcon icon={item.category_icon} color={item.category_color} size="sm" />}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm">{provisionDescription(item.description, item.provision_used, t, locale)}</span>
        {detail && <span className="block truncate text-[11px] text-muted-foreground">{detail}</span>}
      </span>
      <span className={cn('shrink-0 text-sm tabular-nums', item.counts ? 'font-semibold' : 'text-muted-foreground')}>
        {f.money(amount, code)}
      </span>
    </>
  )
  const row = 'flex w-full items-center gap-2 py-2 text-start first:pt-0 last:pb-0'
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
