// Fork #27 (Q43, Q44): pay off the rest of an installment purchase from one pending parcel. The parcel is posted with
// the amount paid and the parcels after it that are still to come are removed; the preview lists both before Pay off.
import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Eye, EyeClosed } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useRefreshAfterLifecycle } from '@/fork/recurring-lifecycle/format'
import { DeletionSection } from '@/fork/transaction-delete/preview-list'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { extractApiError } from '@/lib/api-errors'
import { formatAmountInput, formatCurrency } from '@/lib/format'
import type { Transaction } from '@/types'

import { amountOrNull } from './amount'
import { payOffInstallments } from './api'
import type { PayOffPreview } from './types'

const KEY = 'fork.installmentPayoff'
const LISTS = 'fork.transactionDelete.proposal'
const TYPING_PAUSE_MS = 400

type Parcel = Pick<
  Transaction,
  'id' | 'description' | 'currency' | 'installment_number' | 'total_installments' | 'installment_purchase_date'
>

/** "2", "2 to 5" or "1, 3 and 4": the parcel numbers a sentence names, in the app's language. */
function useNumbers() {
  const { t, i18n } = useTranslation()
  return (numbers: number[]) => {
    const sorted = [...numbers].sort((a, b) => a - b)
    const runs = sorted.every((n, i) => i === 0 || n === sorted[i - 1] + 1)
    if (sorted.length > 2 && runs) return t(`${KEY}.range`, { from: sorted[0], to: sorted[sorted.length - 1] })
    return new Intl.ListFormat(i18n.resolvedLanguage ?? i18n.language, { type: 'conjunction' }).format(sorted.map(String))
  }
}

export function PayOffDialog({ parcel, onClose, onDone }: { parcel: Parcel; onClose: () => void; onDone?: () => void }) {
  const { t, i18n } = useTranslation()
  const locale = useDisplayLocale()
  const { mask, privacyMode, MASK } = usePrivacyMode()
  const refresh = useRefreshAfterLifecycle()
  const id = useId()
  // null: today as the server sees it, which the first preview returns as the payment date.
  const [paidOn, setPaidOn] = useState<string | null>(null)
  const [serverToday, setServerToday] = useState<string | null>(null)
  // What the user typed (null: the default) and what the preview was asked for, a pause after typing.
  const [typed, setTyped] = useState<string | null>(null)
  const [asked, setAsked] = useState<string | null>(null)
  const [revealed, setRevealed] = useState(false)
  const valid = typed === null || amountOrNull(typed, locale) !== null
  useEffect(() => {
    // An amount being typed that is not valid yet keeps the last preview.
    const next = typed === null ? null : amountOrNull(typed, locale)
    if (typed !== null && next === null) return
    const timer = setTimeout(() => setAsked(next), TYPING_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [typed, locale])
  // The server refuses these too; checked here so the dialog says why in the app's language and keeps the preview.
  const purchased = parcel.installment_purchase_date
  const dateError =
    paidOn && serverToday && paidOn > serverToday
      ? t(`${KEY}.futureDate`)
      : paidOn && purchased && paidOn < purchased
        ? t(`${KEY}.beforePurchase`)
        : null

  const preview = useQuery({
    queryKey: ['installment-payoff-preview', parcel.id, paidOn, asked],
    queryFn: () =>
      payOffInstallments(parcel.id, { preview: true, ...(paidOn ? { paid_on: paidOn } : {}), ...(asked ? { amount: asked } : {}) }),
    enabled: !dateError,
    retry: false,
    gcTime: 0,
    placeholderData: (previous) => previous,
  })
  // After a refusal the last preview stays on screen (Pay off stays off), so the fields do not go blank.
  const [lastShown, setLastShown] = useState<PayOffPreview | undefined>(undefined)
  if (preview.data && preview.data !== lastShown) setLastShown(preview.data)
  const data: PayOffPreview | undefined = preview.data ?? lastShown
  if (!serverToday && paidOn === null && preview.data) setServerToday(preview.data.payment.date)
  // Pay off sends what the screen shows: the preview for exactly this date and amount, fetched, not a placeholder
  // kept while another request waits (offline) or runs.
  const settled =
    valid &&
    !dateError &&
    preview.isSuccess &&
    !preview.isPlaceholderData &&
    !preview.isPaused &&
    !preview.isFetching &&
    (typed === null || amountOrNull(typed, locale) === asked)

  const apply = useMutation({
    mutationFn: () => {
      const body = preview.data?.apply_body
      if (!body) throw new Error(t('common.error'))
      return payOffInstallments(parcel.id, { ...body, amount: String(body.amount), preview: false })
    },
    onSuccess: () => {
      refresh()
      toast.success(t(`${KEY}.done`))
      onClose()
      onDone?.()
    },
    onError: (err) => {
      toast.error(extractApiError(err, t('common.error')))
      void preview.refetch()
    },
  })

  const money = (value: number | string) => mask(formatCurrency(Number(value), parcel.currency, locale))
  const numbers = useNumbers()
  const number = parcel.installment_number ?? 0
  const label = data?.payment.parcel ?? `${number}/${parcel.total_installments}`
  const paying = data ? [number, ...data.removed.map((row) => Number(row.parcel?.split('/')[0]))] : []
  const before = data?.series_after.numbers?.filter((n) => n < number) ?? []
  const warnings = (data?.payment.warning_codes ?? []).map((code, i) => {
    const key = `${KEY}.paymentWarning.${code}`
    return i18n.exists(key) ? t(key) : (data?.payment.warnings?.[i] ?? code)
  })
  const account = data?.payment.account
  const hidden = privacyMode && !revealed
  const error = dateError ?? (preview.error ? extractApiError(preview.error, t('common.error')) : null)

  return (
    <Dialog open onOpenChange={(next) => !next && !apply.isPending && onClose()}>
      <DialogContent className="sm:max-w-lg max-h-[calc(100dvh-2rem)] flex flex-col">
        <DialogHeader>
          <DialogTitle>{t(`${KEY}.title`)}</DialogTitle>
          <DialogDescription>
            {account
              ? t(`${KEY}.lead`, { description: parcel.description, account })
              : t(`${KEY}.leadNoAccount`, { description: parcel.description })}{' '}
            {t(data && data.removed.length === 0 ? `${KEY}.bodyNothingRemoved` : `${KEY}.body`, { parcel: label })}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 overflow-y-auto space-y-3 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label id={`${id}-paid-on`}>{t(`${KEY}.paidOn`)}</Label>
              <DatePickerInput value={paidOn ?? data?.payment.date ?? ''} onChange={setPaidOn} labelledBy={`${id}-paid-on`} className="h-9" />
            </div>
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label htmlFor={`${id}-amount`}>{t(`${KEY}.amount`)}</Label>
                {privacyMode && (
                  <button
                    type="button"
                    onClick={() => setRevealed((v) => !v)}
                    className="text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
                    aria-label={revealed ? t('privacy.hide') : t('privacy.show')}
                    title={revealed ? t('privacy.hide') : t('privacy.show')}
                  >
                    {revealed ? <EyeClosed size={14} /> : <Eye size={14} />}
                  </button>
                )}
              </div>
              {hidden ? (
                <Input id={`${id}-amount`} value={MASK} readOnly tabIndex={-1} className="h-9 bg-muted/40 text-muted-foreground" />
              ) : (
                <Input
                  id={`${id}-amount`}
                  inputMode="decimal"
                  className="h-9 tabular-nums"
                  value={typed ?? (data ? formatAmountInput(Number(data.default_amount), locale, 2, 2) : '')}
                  onChange={(event) => setTyped(event.target.value)}
                  aria-invalid={!valid}
                  aria-describedby={valid ? undefined : `${id}-amount-error`}
                />
              )}
            </div>
          </div>
          {!valid && (
            <p id={`${id}-amount-error`} role="alert" className="text-xs text-destructive">
              {t(`${KEY}.invalidAmount`)}
            </p>
          )}
          {data && (
            <p className="text-xs text-muted-foreground" data-testid="payoff-hint">
              {t(`${KEY}.hint`, { count: paying.length, parcels: numbers(paying), total: money(data.default_amount) })}
            </p>
          )}
          {warnings.map((warning) => (
            <p key={warning} className="text-xs text-amber-700 dark:text-amber-300">{warning}</p>
          ))}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          {data && (data.removed.length > 0 || (data.kept ?? []).length > 0) && (
            <div className="text-[0.8125rem] border rounded px-3 py-2 space-y-2">
              {data.removed.length > 0 && <DeletionSection title={t(`${KEY}.removed`)} rows={data.removed} />}
              {(data.kept ?? []).length > 0 && (
                <DeletionSection title={t(`${LISTS}.stays`)} rows={data.kept ?? []} muted heldKey={`${KEY}.held`} />
              )}
            </div>
          )}
          {data && (
            <p data-testid="payoff-after">
              {t(`${KEY}.after`, {
                description: parcel.description,
                parcel: `${number}/${data.series_after.parcels}`,
                count: data.series_after.parcels,
                total: money(data.series_after.total),
              })}
              {before.length > 0 && ` ${t(`${KEY}.before`, { count: before.length, parcels: numbers(before) })}`}
            </p>
          )}
        </div>
        <DialogFooter className="gap-2">
          <Button variant="outline" onClick={onClose} disabled={apply.isPending}>
            {t('common.cancel')}
          </Button>
          <Button onClick={() => apply.mutate()} disabled={!settled || apply.isPending}>
            {apply.isPending ? t('common.loading') : t(`${KEY}.confirm`)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
