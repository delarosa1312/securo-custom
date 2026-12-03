import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'
import { showDate } from '@/fork/recurring-lifecycle/format'

import { parcelRange, showMonth } from './format'
import { PurchaseTotalField } from './purchase-total'
import type { ApplyOptions } from './api'
import type { Candidate, CombineOffer } from './types'

const KEY = 'fork.installmentRecognition'

/** One candidate purchase: the count the export names, what is recorded, what comes after the last recorded parcel
 * and what it adds up to, kept apart (Matheus, #28). Apply asks once more before it writes. Another candidate of the
 * same purchase that split off on its amount can be combined with it (#86), also after one more question. */
export function CandidateCard({
  candidate, asOf, canWrite, busy, onApply,
}: {
  candidate: Candidate; asOf: string; canWrite: boolean; busy: boolean
  onApply: (options: ApplyOptions) => void
}) {
  const { t, i18n } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [picked, setPicked] = useState<CombineOffer | null>(null)
  const [purchaseTotal, setPurchaseTotal] = useState('')
  // After a refusal the list reloads: an offer no longer in it closes its confirmation.
  const offerKey = (offer: CombineOffer) => offer.apply_body.transaction_ids.join()
  const combining = picked ? candidate.combine_with.find((offer) => offerKey(offer) === offerKey(picked)) ?? null : null
  const c = candidate
  const money = (value: string) => mask(formatCurrency(Number(value), c.currency, locale))
  const ids = c.apply_body?.transaction_ids ?? []
  const lastPassed = c.remaining_count > 0 && c.last_expected < asOf
  const recordedRange = parcelRange(c.recorded_numbers, t, i18n.language)
  const ownRange = parcelRange(c.numbers, t, i18n.language)
  const joining = c.extends_series_id !== null

  return (
    <li className="rounded-lg border p-3 space-y-2" data-testid="recognition-candidate">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-medium truncate">{c.description}</div>
          <div className="text-xs text-muted-foreground">
            {[c.account, t(c.type === 'credit' ? `${KEY}.credit` : `${KEY}.debit`)].filter(Boolean).join(' · ')}
          </div>
        </div>
        {canWrite && !c.refusal && !confirming && !combining && (
          <Button
            size="sm"
            onClick={() => setConfirming(true)}
            disabled={busy}
            aria-label={t(`${KEY}.applyLabel`, { description: c.description })}
          >
            {t(`${KEY}.apply`)}
          </Button>
        )}
      </div>

      {joining && (
        <p className="text-xs text-muted-foreground" data-testid="recognition-joins">
          {t(`${KEY}.joins`, { parcels: ownRange, held: parcelRange(c.extends_numbers.filter((n): n is number => n !== null), t, i18n.language) })}
        </p>
      )}

      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted-foreground">{t(`${KEY}.originalCount`)}</dt>
        <dd>{t(`${KEY}.installments`, { count: c.total_installments })}</dd>
        <dt className="text-muted-foreground">{t(`${KEY}.recorded`)}</dt>
        <dd>
          {t(`${KEY}.recordedValue`, { count: c.recorded_count, range: recordedRange, amount: money(c.recorded_amount) })}
          {c.missing_before_last.length > 0 && (
            <div className="text-xs text-muted-foreground">
              {t(`${KEY}.notRecorded`, { count: c.missing_before_last.length, numbers: c.missing_before_last.join(', ') })}
            </div>
          )}
        </dd>
        <dt className="text-muted-foreground">{t(`${KEY}.remaining`)}</dt>
        <dd data-testid="recognition-remaining">
          {c.remaining_count === 0
            ? t(`${KEY}.remainingNone`)
            : t(`${KEY}.remainingValue`, {
              count: c.remaining_count, last: `${c.last_number}/${c.total_installments}`, amount: money(c.remaining_amount),
            })}
          {c.remaining_count > 0 && (
            <div className="text-xs text-muted-foreground">
              {t(lastPassed ? `${KEY}.lastPassed` : `${KEY}.lastExpected`, { month: showMonth(c.last_expected, dateLocale) })}
            </div>
          )}
        </dd>
        <dt className="text-muted-foreground">{t(`${KEY}.total`)}</dt>
        <dd>{c.total_is_estimate ? t(`${KEY}.totalEstimated`, { amount: money(c.estimated_total) }) : money(c.estimated_total)}</dd>
      </dl>

      {!c.refusal && c.combine_with.map((offer) => {
        const parcels = parcelRange(offer.numbers, t, i18n.language)
        return (
          <div key={offerKey(offer)} className="flex items-start justify-between gap-3" data-testid="recognition-combine">
            <p className="text-xs text-muted-foreground">
              {t(offer.cross_account ? `${KEY}.combineAcrossHint` : `${KEY}.combineHint`, {
                count: offer.numbers.length, parcels, amount: money(offer.others_amount),
              })}
            </p>
            {canWrite && !confirming && !combining && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setPicked(offer)}
                disabled={busy}
                aria-label={t(`${KEY}.combineLabel`, { description: c.description, parcels })}
              >
                {t(offer.cross_account ? `${KEY}.combineAcross` : `${KEY}.combine`)}
              </Button>
            )}
          </div>
        )
      })}

      {c.twin && !c.refusal && (
        <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="recognition-twin">{t(`${KEY}.twin`)}</p>
      )}
      {c.duplicates.map((d) => (
        <p key={`${d.id}-${d.existing_id}`} className="text-xs text-amber-700 dark:text-amber-300" data-testid="recognition-duplicate">
          {t(`${KEY}.duplicate`, {
            parcel: `${d.installment_number}/${c.total_installments}`,
            description: d.existing_description,
            date: showDate(d.existing_date, dateLocale, true),
          })}
        </p>
      ))}

      <button
        type="button"
        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        {t(`${KEY}.rows`, { count: c.parcels.length })}
      </button>
      {open && (
        <ul className="text-xs space-y-0.5" aria-label={t(`${KEY}.rowsLabel`)}>
          {c.parcels.map((p) => (
            <li key={p.id} className="flex justify-between gap-3">
              <span className="truncate">
                {`${p.installment_number}/${c.total_installments} · ${showDate(p.date, dateLocale, true)} · ${p.description}`}
              </span>
              <span className="tabular-nums shrink-0">{money(p.amount)}</span>
            </li>
          ))}
        </ul>
      )}

      {combining && (
        <div className="rounded-md bg-muted/50 p-2 text-sm space-y-2" data-testid="recognition-confirm-combine">
          <p>
            {t(`${KEY}.confirmCombine`, {
              range: parcelRange(combining.recorded_numbers, t, i18n.language),
              total: c.total_installments,
              amount: combining.total_is_estimate
                ? t(`${KEY}.estimatedSuffix`, { amount: money(combining.estimated_total) })
                : money(combining.estimated_total),
            })}
          </p>
          <PurchaseTotalField
            value={purchaseTotal} onChange={setPurchaseTotal} suggested={combining.suggested_total} money={money} disabled={busy}
          />
          <div className="flex gap-2 justify-end">
            <Button size="sm" variant="outline" onClick={() => setPicked(null)} disabled={busy}>{t(`${KEY}.cancel`)}</Button>
            <Button
              size="sm"
              autoFocus
              onClick={() => onApply({
                ids: combining.apply_body.transaction_ids, total: combining.estimated_total, combine: true,
                crossAccount: Boolean(combining.cross_account), purchaseTotal: Number(purchaseTotal) > 0 ? purchaseTotal : undefined,
              })}
              disabled={busy}
            >
              {t(`${KEY}.confirmCombineButton`)}
            </Button>
          </div>
        </div>
      )}

      {confirming && (
        <div className="rounded-md bg-muted/50 p-2 text-sm space-y-2" data-testid="recognition-confirm">
          <p>
            {joining
              ? t(`${KEY}.confirmJoin`, { count: ids.length, range: ownRange, total: c.total_installments })
              : t(`${KEY}.confirm`, { count: ids.length, range: ownRange, total: c.total_installments })}
          </p>
          <PurchaseTotalField
            value={purchaseTotal} onChange={setPurchaseTotal} suggested={c.suggested_total} money={money} disabled={busy}
          />
          <div className="flex gap-2 justify-end">
            <Button size="sm" variant="outline" onClick={() => setConfirming(false)} disabled={busy}>{t(`${KEY}.cancel`)}</Button>
            <Button
              size="sm"
              autoFocus
              onClick={() => onApply({ ids, total: c.estimated_total, combine: false, purchaseTotal: Number(purchaseTotal) > 0 ? purchaseTotal : undefined })}
              disabled={busy}
            >
              {t(`${KEY}.confirmApply`)}
            </Button>
          </div>
        </div>
      )}
    </li>
  )
}
