import { useTranslation } from 'react-i18next'

import '@/fork/i18n'
import { formatCurrency } from '@/lib/format'
import { monthLabel } from '@/lib/month-utils'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'

import type { DiscretionaryEstimateExplanation, EstimateHistoryMonth } from './types'

interface Props {
  explanation: DiscretionaryEstimateExplanation
  locale: string
  dateLocale: string
  onOpenSettings?: () => void
}

const HISTORY_METHODS = new Set(['mean', 'median', 'trimmed_mean'])

const leftOut = (m: EstimateHistoryMonth) =>
  Number(m.left_out_transactions) + Number(m.left_out_categories) + Number(m.budgeted)

/** How the Cash Flow's spending estimate was made: method, period, each history month and what was left out. */
export function EstimatePanel({ explanation, locale, dateLocale, onOpenSettings }: Props) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const money = (value: string | number) => mask(formatCurrency(Number(value), explanation.currency, locale))
  const day = (iso: string) =>
    new Date(iso + 'T00:00:00').toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  const month = (label: string) => monthLabel(label, dateLocale)
  const [current, ...later] = explanation.months
  const monthly = current?.estimate ?? '0'
  const fromHistory = HISTORY_METHODS.has(explanation.method)
  const showRefunds = explanation.history.some((m) => Number(m.refunds) !== 0)

  let intro: string
  if (explanation.method === 'securo') {
    intro = t('fork.discretionaryEstimate.introSecuro', { days: explanation.lookback_days ?? 0 })
  } else if (explanation.method === 'fixed') {
    intro = t('fork.discretionaryEstimate.introFixed', { amount: money(monthly) })
  } else if (explanation.method === 'budgets') {
    intro = t('fork.discretionaryEstimate.introBudgets')
  } else if (explanation.months_used === 0) {
    intro = t('fork.discretionaryEstimate.introNoHistory', { method: t(`fork.discretionaryEstimate.method.${explanation.method}`) })
  } else {
    intro = t('fork.discretionaryEstimate.introHistory', {
      method: t(`fork.discretionaryEstimate.method.${explanation.method}`),
      count: explanation.months_used,
      from: month(explanation.window_from ?? ''),
      to: month(explanation.window_to ?? ''),
      amount: money(monthly),
    })
  }

  const excluded = [
    ...explanation.excluded_categories.map((c) => t('fork.discretionaryEstimate.leftOutCategory', { name: c.name })),
    ...explanation.excluded_transactions.map((tx) =>
      t('fork.discretionaryEstimate.leftOutTransaction', {
        description: tx.description, date: day(tx.date), amount: mask(formatCurrency(Number(tx.amount), tx.currency, locale)),
      }),
    ),
  ]

  return (
    <div className="bg-card rounded-xl border border-border shadow-sm mb-5" data-testid="cash-flow-estimate-panel">
      <div className="px-5 pt-5 pb-3">
        <div className="flex items-start gap-3">
          <p className="text-sm font-semibold text-foreground">{t('fork.discretionaryEstimate.panelTitle')}</p>
          {onOpenSettings && (
            <button
              type="button"
              onClick={onOpenSettings}
              className="ms-auto shrink-0 text-xs font-semibold text-primary hover:underline"
            >
              {t('fork.discretionaryEstimate.openSettings')}
            </button>
          )}
        </div>
        <p className="text-xs text-muted-foreground mt-1">{intro}</p>
        {explanation.method !== 'securo' && explanation.method !== 'budgets' && (
          <p className="text-xs text-muted-foreground mt-1">{t('fork.discretionaryEstimate.layers')}</p>
        )}
        {explanation.placement === 'apart' && (
          <p className="text-xs text-muted-foreground mt-1" data-testid="cash-flow-estimate-apart">
            {t('fork.discretionaryEstimate.apartFixed')}
          </p>
        )}
        {current && explanation.method !== 'securo' && explanation.method !== 'budgets' && (
          <p className="text-xs text-muted-foreground mt-1" data-testid="cash-flow-estimate-current">
            {current.days > 0 && current.spread_from && current.spread_to
              ? t(Number(current.scheduled ?? 0) > 0
                ? 'fork.discretionaryEstimate.currentMonthScheduled'
                : 'fork.discretionaryEstimate.currentMonth', {
                amount: money(current.estimate),
                spent: money(current.spent_so_far),
                scheduled: money(current.scheduled ?? 0),
                rest: money(current.forecast),
                from: day(current.spread_from),
                to: day(current.spread_to),
              })
              : t('fork.discretionaryEstimate.noDaysLeft')}
          </p>
        )}
      </div>
      {fromHistory && explanation.history.length > 0 && (
        <div className="px-5 pb-3 overflow-x-auto">
          <table className="w-full text-xs tabular-nums">
            <thead>
              <tr className="text-muted-foreground">
                <th className="py-1 pe-3 text-start font-medium">{t('fork.discretionaryEstimate.month')}</th>
                <th className="py-1 ps-3 text-end font-medium whitespace-nowrap">{t('fork.discretionaryEstimate.spending')}</th>
                <th className="py-1 ps-3 text-end font-medium whitespace-nowrap">{t('fork.discretionaryEstimate.scheduled')}</th>
                <th className="py-1 ps-3 text-end font-medium whitespace-nowrap">{t('fork.discretionaryEstimate.leftOut')}</th>
                {showRefunds && (
                  <th className="py-1 ps-3 text-end font-medium whitespace-nowrap">{t('fork.discretionaryEstimate.refunds')}</th>
                )}
                <th className="py-1 ps-3 text-end font-medium whitespace-nowrap">{t('fork.discretionaryEstimate.counted')}</th>
              </tr>
            </thead>
            <tbody>
              {explanation.history.map((m) => (
                <tr key={m.month} className="border-t border-border/60">
                  <td className="py-1.5 pe-3 capitalize whitespace-nowrap">{month(m.month)}</td>
                  <td className="py-1.5 ps-3 text-end whitespace-nowrap">{money(m.spending)}</td>
                  <td className="py-1.5 ps-3 text-end whitespace-nowrap">{money(m.scheduled)}</td>
                  <td className="py-1.5 ps-3 text-end whitespace-nowrap">{money(leftOut(m))}</td>
                  {showRefunds && <td className="py-1.5 ps-3 text-end whitespace-nowrap">{money(m.refunds)}</td>}
                  <td className="py-1.5 ps-3 text-end whitespace-nowrap font-semibold">{money(m.counted)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="px-5 pb-5 space-y-1 text-xs text-muted-foreground">
        {excluded.length > 0 && (
          <p data-testid="cash-flow-estimate-left-out">
            {t('fork.discretionaryEstimate.leftOutList', { items: excluded.join('; ') })}
          </p>
        )}
        {showRefunds && <p>{t('fork.discretionaryEstimate.refundRule')}</p>}
        {explanation.method !== 'securo' && later.length > 0 && (
          <p>
            {t('fork.discretionaryEstimate.nextMonths', {
              items: later.map((m) => `${month(m.month)} ${money(m.forecast)}`).join(', '),
            })}
          </p>
        )}
      </div>
    </div>
  )
}
