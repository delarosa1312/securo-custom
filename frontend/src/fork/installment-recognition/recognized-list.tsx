import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'

import { SettlementPanel } from './settlement-panel'
import type { RecognizedSeries, SettlementEntry } from './types'

const KEY = 'fork.installmentRecognition'

/** Series applied here, each with an Undo that asks once more. */
export function RecognizedList({
  series, canWrite, busy, settlement, onUndo, onSettle, onUnsettle, onCancelStale,
}: {
  series: RecognizedSeries[]; canWrite: boolean; busy: boolean; settlement: SettlementEntry[]
  onUndo: (seriesId: string) => void
  onSettle: (seriesId: string, purchaseTotal?: string) => void
  onUnsettle: (seriesId: string) => void
  onCancelStale: (seriesId: string, ids: string[]) => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const [confirming, setConfirming] = useState<string | null>(null)
  const money = (s: RecognizedSeries, value: string | null) => mask(formatCurrency(Number(value), s.currency, locale))
  if (!series.length) return null
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-medium">{t(`${KEY}.recognizedTitle`)}</h3>
      <ul className="space-y-1.5">
        {series.map((s) => (
          <li key={s.series_id} className="rounded-md border px-3 py-2 text-sm" data-testid="recognized-series">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="truncate">{s.description}</div>
                <div className="text-xs text-muted-foreground">
                  {[
                    s.account,
                    t(s.total_is_estimate ? `${KEY}.recognizedEstimate` : `${KEY}.recognizedValue`, {
                      count: s.recorded_count,
                      total: s.total_installments,
                      amount: money(s, s.installment_total_amount),
                    }),
                  ].filter(Boolean).join(' · ')}
                </div>
                <div className="text-xs text-muted-foreground" data-testid="recognized-remaining">
                  {s.remaining_count === 0
                    ? t(`${KEY}.remainingNone`)
                    : t(`${KEY}.remainingValue`, {
                      count: s.remaining_count,
                      last: `${s.last_number}/${s.total_installments}`,
                      amount: money(s, s.remaining_amount),
                    })}
                </div>
                {!s.can_undo && (
                  <div className="text-xs text-muted-foreground" data-testid="recognized-not-undoable">{t(`${KEY}.notUndoable`)}</div>
                )}
                <SettlementPanel
                  series={s}
                  entry={settlement.find((e) => e.series_id === s.series_id)}
                  canWrite={canWrite}
                  busy={busy}
                  money={(value) => money(s, value)}
                  onSettle={onSettle}
                  onUnsettle={onUnsettle}
                  onCancelStale={onCancelStale}
                />
              </div>
              {canWrite && s.can_undo && confirming !== s.series_id && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setConfirming(s.series_id)}
                  disabled={busy}
                  aria-label={t(`${KEY}.undoLabel`, { description: s.description })}
                >
                  {t(`${KEY}.undo`)}
                </Button>
              )}
            </div>
            {confirming === s.series_id && (
              <div className="mt-2 rounded-md bg-muted/50 p-2 space-y-2">
                <p>{t(`${KEY}.confirmUndo`, { count: s.recorded_count })}</p>
                <div className="flex gap-2 justify-end">
                  <Button size="sm" variant="outline" onClick={() => setConfirming(null)} disabled={busy}>{t(`${KEY}.cancel`)}</Button>
                  <Button size="sm" autoFocus onClick={() => { onUndo(s.series_id); setConfirming(null) }} disabled={busy}>
                    {t(`${KEY}.confirmUndoButton`)}
                  </Button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
