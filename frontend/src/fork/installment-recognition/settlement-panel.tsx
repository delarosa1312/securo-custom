import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { useDateLocale } from '@/hooks/use-display-locale'
import { showDate } from '@/fork/recurring-lifecycle/format'

import { PurchaseTotalField } from './purchase-total'
import type { RecognizedSeries, SettlementEntry } from './types'

const KEY = 'fork.installmentRecognition'

/** #121: under a recognized purchase: mark it settled (with the total the user knows), and the pending parcels that
 * are still to come although it is paid: listed, cancelled only after one more question. Posted parcels never. */
export function SettlementPanel({
  series, entry, canWrite, busy, money, onSettle, onUnsettle, onCancelStale,
}: {
  series: RecognizedSeries; entry: SettlementEntry | undefined; canWrite: boolean; busy: boolean
  money: (value: string | null) => string
  onSettle: (seriesId: string, purchaseTotal?: string) => void
  onUnsettle: (seriesId: string) => void
  onCancelStale: (seriesId: string, ids: string[]) => void
}) {
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const [settling, setSettling] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [total, setTotal] = useState('')
  const settled = Boolean(series.settled_at)
  const stale = entry?.stale ?? []
  return (
    <div className="mt-1 space-y-1" data-testid="settlement-panel">
      {series.known_total && (
        <div className="text-xs text-muted-foreground">{t(`${KEY}.knownTotal`, { amount: money(series.known_total) })}</div>
      )}
      {settled && <div className="text-xs font-medium" data-testid="series-settled">{t(`${KEY}.settledBadge`)}</div>}
      {stale.length > 0 && (
        <div className="rounded-md border border-amber-500/40 p-2 text-xs space-y-1" data-testid="stale-parcels">
          <p>{t(`${KEY}.staleHint`, { count: stale.length, reason: t(`${KEY}.reason.${entry?.reason ?? 'settled'}`) })}</p>
          <ul className="space-y-0.5">
            {stale.map((p) => (
              <li key={p.id} className="flex justify-between gap-3">
                <span className="truncate">{`${p.installment_number ?? ''} · ${showDate(p.date, dateLocale, true)} · ${p.description}`}</span>
                <span className="tabular-nums shrink-0">{money(p.amount)}</span>
              </li>
            ))}
          </ul>
          {canWrite && !cancelling && (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setCancelling(true)}>
              {t(`${KEY}.staleCancel`, { count: stale.length })}
            </Button>
          )}
          {cancelling && (
            <div className="space-y-2">
              <p>{t(`${KEY}.staleConfirm`, { count: stale.length })}</p>
              <div className="flex gap-2 justify-end">
                <Button size="sm" variant="outline" onClick={() => setCancelling(false)} disabled={busy}>{t(`${KEY}.cancel`)}</Button>
                <Button
                  size="sm"
                  autoFocus
                  disabled={busy}
                  onClick={() => { onCancelStale(series.series_id, stale.map((p) => p.id)); setCancelling(false) }}
                >
                  {t(`${KEY}.staleConfirmButton`)}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
      {canWrite && !settling && (
        <Button size="sm" variant="outline" disabled={busy} onClick={() => (settled ? onUnsettle(series.series_id) : setSettling(true))}>
          {t(settled ? `${KEY}.unsettle` : `${KEY}.settle`)}
        </Button>
      )}
      {settling && (
        <div className="rounded-md bg-muted/50 p-2 text-sm space-y-2">
          <p>{t(`${KEY}.settleConfirm`)}</p>
          <PurchaseTotalField value={total} onChange={setTotal} money={(v) => money(v)} disabled={busy} />
          <div className="flex gap-2 justify-end">
            <Button size="sm" variant="outline" onClick={() => setSettling(false)} disabled={busy}>{t(`${KEY}.cancel`)}</Button>
            <Button
              size="sm"
              autoFocus
              disabled={busy}
              onClick={() => { onSettle(series.series_id, Number(total) > 0 ? total : undefined); setSettling(false) }}
            >
              {t(`${KEY}.settleButton`)}
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
