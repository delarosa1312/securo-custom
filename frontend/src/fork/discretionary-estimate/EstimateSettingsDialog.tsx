import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import '@/fork/i18n'
import { CurrencySelect } from '@/components/currency-select'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { categories as categoriesApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency } from '@/lib/format'
import { monthLabel } from '@/lib/month-utils'

import {
  forecastSettingsKey,
  getForecastSettings,
  previewCashFlowEstimate,
  setTransactionExclusion,
  updateForecastSettings,
} from './api'
import {
  ESTIMATE_METHODS,
  MAX_LOOKBACK_MONTHS,
  MIN_LOOKBACK_MONTHS,
  type EstimateMethod,
  type ForecastSettings,
} from './types'

const LOOKBACK_CHOICES = [3, 6, 12, 24].filter((n) => n >= MIN_LOOKBACK_MONTHS && n <= MAX_LOOKBACK_MONTHS)
const HISTORY_METHODS: EstimateMethod[] = ['mean', 'median', 'trimmed_mean']

interface Props {
  open: boolean
  onClose: () => void
  /** The Cash Flow's own horizon and options, so the preview is the number the chart will show. */
  months: number
  budgetForecast: boolean
  accountIds?: string[]
  defaultCurrency: string
}

/** Fork F-003: how this workspace estimates ordinary spending, with a live preview. */
export function EstimateSettingsDialog({ open, onClose, ...rest }: Props) {
  const settings = useQuery({ queryKey: forecastSettingsKey, queryFn: getForecastSettings, enabled: open })
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose() }}>
      <DialogContent className="sm:max-w-xl max-h-[90vh] overflow-y-auto" data-testid="estimate-settings-dialog">
        {settings.data && <SettingsForm key={JSON.stringify(settings.data)} saved={settings.data} onClose={onClose} {...rest} />}
      </DialogContent>
    </Dialog>
  )
}

function SettingsForm({
  saved, onClose, months, budgetForecast, accountIds, defaultCurrency,
}: Omit<Props, 'open'> & { saved: ForecastSettings }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const queryClient = useQueryClient()
  const [method, setMethod] = useState<EstimateMethod>(saved.method)
  const [lookback, setLookback] = useState(saved.lookback_months)
  const [fixedAmount, setFixedAmount] = useState(saved.fixed_amount ?? '')
  const [fixedCurrency, setFixedCurrency] = useState(saved.fixed_currency ?? defaultCurrency)
  const [excludedCategories, setExcludedCategories] = useState<string[]>(saved.excluded_category_ids)
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const { data: categoryList = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })
  const fixedValid = method !== 'fixed' || (fixedAmount !== '' && Number(fixedAmount) >= 0)

  const preview = useQuery({
    queryKey: ['fork', 'estimate-preview', months, budgetForecast, accountIds, method, lookback, fixedAmount,
      fixedCurrency, excludedCategories, marks],
    queryFn: () => previewCashFlowEstimate({
      months, budgetForecast, accountIds, method, lookbackMonths: lookback,
      fixedAmount: method === 'fixed' ? fixedAmount : undefined,
      fixedCurrency: method === 'fixed' ? fixedCurrency : undefined,
      excludedCategoryIds: excludedCategories,
      marks,
    }),
    placeholderData: keepPreviousData,
    enabled: fixedValid,
    retry: false,
  })

  const save = useMutation({
    mutationFn: async () => {
      await updateForecastSettings({
        method,
        lookback_months: lookback,
        excluded_category_ids: excludedCategories,
        ...(method === 'fixed' ? { fixed_amount: fixedAmount, fixed_currency: fixedCurrency } : {}),
      })
      for (const [id, excluded] of Object.entries(marks)) await setTransactionExclusion(id, excluded)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['fork'] })
      queryClient.invalidateQueries({ queryKey: ['reports'] })
      toast.success(t('fork.discretionaryEstimate.settings.saved'))
      onClose()
    },
    onError: (err) => toast.error(extractApiError(err, t('common.error'))),
  })

  const money = (value: string | number, currency: string) => mask(formatCurrency(Number(value), currency, locale))
  const day = (iso: string) =>
    new Date(iso + 'T00:00:00').toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  const nameOf = (id: string) => categoryList.find((c) => c.id === id)?.name ?? id
  const addable = categoryList.filter((c) => !c.is_ignored && !c.treat_as_transfer && !excludedCategories.includes(c.id))
  const explanation = preview.data
  const largest = explanation?.largest_expenses ?? []
  const isMarked = (id: string, current: boolean) => marks[id] ?? current
  const monthly = explanation?.months[0]?.estimate

  return (
    <div className="space-y-4">
      <DialogHeader>
        <DialogTitle>{t('fork.discretionaryEstimate.settings.title')}</DialogTitle>
        <DialogDescription>{t('fork.discretionaryEstimate.settings.intro')}</DialogDescription>
      </DialogHeader>

      <fieldset className="space-y-2">
        <legend className="text-sm font-medium mb-1">{t('fork.discretionaryEstimate.settings.method')}</legend>
        {ESTIMATE_METHODS.map((value) => (
          <label key={value} className="flex items-start gap-2 cursor-pointer">
            <input
              type="radio"
              name="estimate-method"
              className="mt-1"
              checked={method === value}
              onChange={() => setMethod(value)}
            />
            <span className="text-sm">
              <span className="font-medium">{t(`fork.discretionaryEstimate.method.${value}`)}</span>
              <span className="block text-xs text-muted-foreground">
                {t(`fork.discretionaryEstimate.settings.methodHelp.${value}`)}
              </span>
            </span>
          </label>
        ))}
      </fieldset>

      {method === 'fixed' && (
        <div className="flex items-center gap-2">
          <Input
            type="number"
            min="0"
            step="0.01"
            inputMode="decimal"
            value={fixedAmount}
            onChange={(e) => setFixedAmount(e.target.value)}
            aria-label={t('fork.discretionaryEstimate.settings.fixedAmount')}
            placeholder={t('fork.discretionaryEstimate.settings.fixedAmount')}
            className="h-9 max-w-40"
          />
          <CurrencySelect value={fixedCurrency} onChange={setFixedCurrency} className="h-9 w-28" />
        </div>
      )}

      {HISTORY_METHODS.includes(method) && (
        <div className="flex items-center gap-3">
          <span className="text-sm font-medium">{t('fork.discretionaryEstimate.settings.period')}</span>
          <Select value={String(lookback)} onValueChange={(v) => setLookback(Number(v))}>
            <SelectTrigger className="h-9 w-56" aria-label={t('fork.discretionaryEstimate.settings.period')}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[...new Set([...LOOKBACK_CHOICES, lookback])].sort((a, b) => a - b).map((n) => (
                <SelectItem key={n} value={String(n)}>
                  {t('fork.discretionaryEstimate.settings.lastMonths', { count: n })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}

      {method !== 'budgets' && (
        <div className="space-y-2">
          <p className="text-sm font-medium">{t('fork.discretionaryEstimate.settings.categories')}</p>
          <div className="flex flex-wrap items-center gap-2">
            {excludedCategories.map((id) => (
              <span key={id} className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-xs">
                {nameOf(id)}
                <button
                  type="button"
                  aria-label={t('fork.discretionaryEstimate.settings.removeCategory', { name: nameOf(id) })}
                  onClick={() => setExcludedCategories((prev) => prev.filter((c) => c !== id))}
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            <Select value="" onValueChange={(id) => setExcludedCategories((prev) => [...prev, id])}>
              <SelectTrigger className="h-7 w-44 text-xs" aria-label={t('fork.discretionaryEstimate.settings.addCategory')}>
                <SelectValue placeholder={t('fork.discretionaryEstimate.settings.addCategory')} />
              </SelectTrigger>
              <SelectContent>
                {addable.map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        </div>
      )}

      {method !== 'budgets' && largest.length > 0 && (
        <div className="space-y-1" data-testid="estimate-largest-expenses">
          <p className="text-sm font-medium">
            {t('fork.discretionaryEstimate.settings.largest', {
              from: monthLabel(explanation?.window_from ?? '', dateLocale),
              to: monthLabel(explanation?.window_to ?? '', dateLocale),
            })}
          </p>
          <table className="w-full text-xs tabular-nums">
            <tbody>
              {largest.map((tx) => (
                <tr key={tx.transaction_id} className="border-t border-border/60">
                  <td className="py-1 pe-2">
                    <input
                      type="checkbox"
                      checked={isMarked(tx.transaction_id, tx.left_out)}
                      onChange={(e) => setMarks((prev) => ({ ...prev, [tx.transaction_id]: e.target.checked }))}
                      aria-label={t('fork.discretionaryEstimate.settings.markLabel', { description: tx.description })}
                    />
                  </td>
                  <td className="py-1 pe-2 whitespace-nowrap">{day(tx.date)}</td>
                  <td className="py-1 pe-2">{tx.description}</td>
                  <td className="py-1 pe-2 text-muted-foreground">{tx.category_name ?? ''}</td>
                  <td className="py-1 text-end whitespace-nowrap">{money(tx.amount, explanation?.currency ?? defaultCurrency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-xs text-muted-foreground">
            {t('fork.discretionaryEstimate.settings.largestHelp', { count: saved.excluded_transaction_count })}
          </p>
        </div>
      )}

      <p className="rounded-lg border border-border bg-muted/40 p-3 text-sm" data-testid="estimate-settings-preview">
        {method === 'securo'
          ? t('fork.discretionaryEstimate.settings.previewSecuro')
          : method === 'budgets'
            ? t('fork.discretionaryEstimate.settings.previewBudgets')
            : preview.isError
              ? extractApiError(preview.error, t('common.error'))
              : monthly !== undefined && explanation
                ? t('fork.discretionaryEstimate.settings.preview', { amount: money(monthly, explanation.currency) })
                : t('common.loading')}
      </p>

      <DialogFooter>
        <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
        <Button onClick={() => save.mutate()} disabled={!fixedValid || save.isPending}>{t('common.save')}</Button>
      </DialogFooter>
    </div>
  )
}
