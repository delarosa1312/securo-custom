// Fork #27 (Q43, Q44): pay off the rest of an installment purchase from one pending parcel. The parcel is posted with
// the amount paid and the parcels after it that are still to come are removed; the preview lists both before Pay off.
import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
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
import { formatCurrency } from '@/lib/format'
import type { Transaction } from '@/types'

import { payOffInstallments } from './api'
import type { PayOffPreview } from './types'

const KEY = 'fork.installmentPayoff'
const LISTS = 'fork.transactionDelete.proposal'
const TYPING_PAUSE_MS = 400

type Parcel = Pick<Transaction, 'id' | 'description' | 'currency' | 'installment_number' | 'total_installments'>

/** "2", "2 to 5" or "1, 3 and 4": the parcel numbers a sentence names. */
function useNumbers() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  return (numbers: number[]) => {
    const sorted = [...numbers].sort((a, b) => a - b)
    const runs = sorted.every((n, i) => i === 0 || n === sorted[i - 1] + 1)
    if (sorted.length > 2 && runs) return t(`${KEY}.range`, { from: sorted[0], to: sorted[sorted.length - 1] })
    return new Intl.ListFormat(locale, { type: 'conjunction' }).format(sorted.map(String))
  }
}

function amountOrNull(text: string): string | null {
  const value = Number(text.replace(',', '.'))
  return text.trim() && Number.isFinite(value) && value > 0 ? value.toFixed(2) : null
}

export function PayOffDialog({ parcel, onClose, onDone }: { parcel: Parcel; onClose: () => void; onDone?: () => void }) {
  const { t, i18n } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const refresh = useRefreshAfterLifecycle()
  const id = useId()
  // null: today as the server sees it, which the preview returns as the payment date.
  const [paidOn, setPaidOn] = useState<string | null>(null)
  // What the user typed (null: the default) and what the preview was asked for, a pause after typing.
  const [typed, setTyped] = useState<string | null>(null)
  const [asked, setAsked] = useState<string | null>(null)
  const valid = typed === null || amountOrNull(typed) !== null
  useEffect(() => {
    // An amount being typed that is not valid yet keeps the last preview.
    const next = typed === null ? null : amountOrNull(typed)
    if (typed !== null && next === null) return
    const timer = setTimeout(() => setAsked(next), TYPING_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [typed])

  const preview = useQuery({
    queryKey: ['installment-payoff-preview', parcel.id, paidOn, asked],
    queryFn: () => payOffInstallments(parcel.id, { preview: true, ...(paidOn ? { paid_on: paidOn } : {}), ...(asked ? { amount: asked } : {}) }),
    retry: false,
    gcTime: 0,
    placeholderData: (previous) => previous,
  })
  const data: PayOffPreview | undefined = preview.data
  const settled = valid && !preview.isFetching && (typed === null || amountOrNull(typed) === asked)

  const apply = useMutation({
    mutationFn: () => {
      const body = data?.apply_body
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

  return (
    <Dialog open onOpenChange={(next) => !next && !apply.isPending && onClose()}>
      <DialogContent className="sm:max-w-lg max-h-[calc(100dvh-2rem)] flex flex-col">
        <DialogHeader>
          <DialogTitle>{t(`${KEY}.title`)}</DialogTitle>
          <DialogDescription>
            {account
              ? t(`${KEY}.description`, { description: parcel.description, account, parcel: label })
              : t(`${KEY}.descriptionNoAccount`, { description: parcel.description, parcel: label })}
            {data && data.removed.length === 0 && ` ${t(`${KEY}.nothingRemoved`)}`}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 overflow-y-auto space-y-3 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label id={`${id}-paid-on`}>{t(`${KEY}.paidOn`)}</Label>
              <DatePickerInput value={paidOn ?? data?.payment.date ?? ''} onChange={setPaidOn} labelledBy={`${id}-paid-on`} className="h-9" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor={`${id}-amount`}>{t(`${KEY}.amount`)}</Label>
              <Input
                id={`${id}-amount`}
                inputMode="decimal"
                className="h-9 tabular-nums"
                value={typed ?? (data ? Number(data.default_amount).toFixed(2) : '')}
                onChange={(event) => setTyped(event.target.value)}
                aria-invalid={!valid}
              />
            </div>
          </div>
          {!valid && <p className="text-xs text-destructive">{t(`${KEY}.invalidAmount`)}</p>}
          {data && (
            <p className="text-xs text-muted-foreground" data-testid="payoff-hint">
              {t(`${KEY}.hint`, { count: paying.length, parcels: numbers(paying), total: money(data.default_amount) })}
            </p>
          )}
          {warnings.map((warning) => (
            <p key={warning} className="text-xs text-amber-700 dark:text-amber-300">{warning}</p>
          ))}
          {preview.error && <p className="text-sm text-destructive">{extractApiError(preview.error)}</p>}
          {data && (data.removed.length > 0 || (data.kept ?? []).length > 0) && (
            <div className="text-[13px] border rounded px-3 py-2 space-y-2">
              {data.removed.length > 0 && <DeletionSection title={t(`${KEY}.removed`)} rows={data.removed} />}
              {(data.kept ?? []).length > 0 && (
                <DeletionSection title={t(`${LISTS}.stays`)} rows={data.kept ?? []} muted />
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
          <Button onClick={() => apply.mutate()} disabled={!data || !!preview.error || !settled || apply.isPending}>
            {apply.isPending ? t('common.loading') : t(`${KEY}.confirm`)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
