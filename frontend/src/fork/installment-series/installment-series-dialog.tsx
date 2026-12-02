// Fork #26 (Q42): every parcel of one installment purchase in one list, opened from its n/N badge or from the edit
// dialog. A row opens that parcel's edit dialog where the page can open one.
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { showDate } from '@/fork/recurring-lifecycle/format'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useEffectiveTimezone } from '@/hooks/use-timezone'
import { extractApiError } from '@/lib/api-errors'
import { todayInTimezone } from '@/lib/date-utils'
import { formatCurrency } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Transaction } from '@/types'

import { summarize, useInstallmentSeries } from './use-installment-series'

const KEY = 'fork.installmentSeries'

export type InstallmentSeriesDialogProps = {
  /** The parcel the list was opened from; null keeps the dialog closed. */
  from: Pick<
    Transaction,
    'id' | 'description' | 'currency' | 'total_installments' | 'installment_total_amount'
  > | null
  onClose: () => void
  onOpenParcel?: (tx: Transaction) => void
}

export function InstallmentSeriesDialog({ from, onClose, onOpenParcel }: InstallmentSeriesDialogProps) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { data: rows, isLoading, error } = useInstallmentSeries(from?.id ?? null)
  const money = (value: number, currency: string) => mask(formatCurrency(value, currency, locale))
  const currency = rows?.[0]?.currency ?? from?.currency ?? 'BRL'
  const today = todayInTimezone(useEffectiveTimezone())
  const summary = rows ? summarize(rows, today) : null
  const purchased = rows?.find((row) => row.installment_purchase_date)?.installment_purchase_date
  // The purchase's own figures: a bank purchase keeps the bank's count and total while Securo may hold only some of
  // its parcels, so the rows found are not the purchase.
  const stored = from?.installment_total_amount ?? rows?.find((row) => row.installment_total_amount != null)?.installment_total_amount
  const total = stored != null ? Number(stored) : summary?.total ?? 0
  const count = from?.total_installments ?? rows?.length ?? 0
  const missing = rows && rows.length < count

  return (
    <Dialog open={!!from} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg max-h-[calc(100dvh-2rem)] flex flex-col">
        <DialogHeader>
          <DialogTitle>
            {rows
              ? t(`${KEY}.title`, { description: from?.description ?? '', count })
              : from?.description}
          </DialogTitle>
          {summary && (
            <DialogDescription>
              {purchased
                ? t(`${KEY}.bought`, { date: showDate(purchased, dateLocale, true), total: money(total, currency) })
                : t(`${KEY}.totalOnly`, { total: money(total, currency) })}
              {missing && <span className="block">{t(`${KEY}.recorded`, { count: rows.length, total: count })}</span>}
            </DialogDescription>
          )}
        </DialogHeader>
        {isLoading && <p className="text-sm text-muted-foreground">{t('common.loading')}</p>}
        {error && <p className="text-sm text-destructive">{extractApiError(error)}</p>}
        {summary && rows && (
          <>
            <div className="flex gap-6 text-sm" data-testid="installment-series-summary">
              <div>
                <div className="text-muted-foreground">{t('transactions.statusPosted')}</div>
                <div className="font-semibold tabular-nums">
                  {t(`${KEY}.countAmount`, { count: summary.posted, amount: money(summary.postedTotal, currency) })}
                </div>
              </div>
              <div>
                <div className="text-muted-foreground">{t(`${KEY}.pendingDue`)}</div>
                <div className="font-semibold tabular-nums">
                  {t(`${KEY}.countAmount`, { count: summary.due, amount: money(summary.dueTotal, currency) })}
                </div>
              </div>
              <div>
                <div className="text-muted-foreground">{t(`${KEY}.pendingToCome`)}</div>
                <div className="font-semibold tabular-nums">
                  {t(`${KEY}.countAmount`, { count: summary.ahead, amount: money(summary.aheadTotal, currency) })}
                </div>
              </div>
            </div>
            <ul className="min-h-0 overflow-y-auto rounded-md border text-sm" aria-label={t(`${KEY}.listLabel`)}>
              {rows.map((row) => {
                const posted = row.status === 'posted'
                const content = (
                  <>
                    <span className="w-12 shrink-0 tabular-nums text-muted-foreground">
                      {row.installment_number}/{row.total_installments}
                    </span>
                    <span className="flex-1">{showDate(row.date, dateLocale, true)}</span>
                    <span
                      className={cn(
                        'rounded-full px-2 py-0.5 text-[11px]',
                        posted
                          ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300'
                          : 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300',
                      )}
                    >
                      {t(posted ? 'transactions.statusPosted' : 'transactions.statusPending')}
                    </span>
                    <span className="w-28 shrink-0 text-end tabular-nums">{money(Number(row.amount), row.currency)}</span>
                  </>
                )
                const current = row.id === from?.id
                return (
                  <li key={row.id} className={cn('border-t first:border-t-0', current && 'bg-muted/60')}>
                    {onOpenParcel && !row.is_shared ? (
                      <button
                        type="button"
                        className="flex w-full items-center gap-3 px-3 py-2 text-start hover:bg-muted"
                        aria-current={current ? 'true' : undefined}
                        onClick={() => onOpenParcel(row)}
                      >
                        {content}
                      </button>
                    ) : (
                      <div className="flex items-center gap-3 px-3 py-2">{content}</div>
                    )}
                  </li>
                )
              })}
            </ul>
          </>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
