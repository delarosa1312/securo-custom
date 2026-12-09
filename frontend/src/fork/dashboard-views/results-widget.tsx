// Fork #98: the month's results, confirmed to today and projected to the month's end. The projected column adds up:
// opening + income - expenses + transfers in - transfers out + other + exchange rate adjustment = closing.
// Fork #120: one widget with three presentations of the same figures (table, summary, income vs expenses chart).
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { cn } from '@/lib/utils'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type MonthFlow } from './api'
import { RESULTS_VIEWS, resultsView, type WidgetConfig } from './config'
import { Segmented, ViewBody, ViewCard } from './frame'
import { MissingRateNotice } from './missing-rate-notice'
import { signedClass, useFormat, useViewSelection } from './hooks'
import { resultBars, resultLines } from './logic'
import { DASHBOARD_VIEW_IDS } from './view-ids'

export function ResultsWidget({ month, currency, config, onConfig }: {
  month: string
  currency: string
  config?: WidgetConfig
  onConfig?: (patch: WidgetConfig) => void
}) {
  const { t } = useTranslation()
  const view = resultsView(config)
  const { scope, selection, key, enabled } = useViewSelection(DASHBOARD_VIEW_IDS.results, month, 'available')
  const query = useQuery<MonthFlow>({
    queryKey: ['dashboard', 'fork-month-flow', ...key],
    queryFn: () => dashboardViews.monthFlow(selection),
    enabled,
  })
  const f = useFormat(query.data?.currency ?? currency)
  const modes = (
    <Segmented
      testId="fork-results-mode"
      label={t('fork.dashboardViews.results.mode')}
      value={view}
      options={RESULTS_VIEWS.map((v) => ({ value: v, label: t(`fork.dashboardViews.results.modes.${v}`) }))}
      onChange={(v) => onConfig?.({ view: v })}
    />
  )

  return (
    <ViewCard testId="fork-results" title={t('fork.dashboardViews.results.title')} action={<>{modes}<AccountScopeSelector scope={scope} /></>}>
      <ViewBody scope={scope} query={query}>
        {(d) => {
          const closed = d.confirmed_on >= (d.days.at(-1)?.date ?? d.confirmed_on)
          // A month not started yet has nothing confirmed in it: one column, to its end.
          const started = d.confirmed_on >= (d.days[0]?.date ?? d.confirmed_on)
          const toDate = started && !closed
          const endDate = f.day(d.days.at(-1)?.date ?? d.month)

          if (view === 'summary') {
            return (
              <div className="flex flex-1 flex-col justify-between gap-3" data-testid="fork-results-summary">
                <div>
                  <p className="text-xs text-muted-foreground">{t('fork.dashboardViews.results.netTo', { date: endDate })}</p>
                  <p className={cn('text-3xl font-bold tabular-nums', signedClass(d.projected.net))}>
                    <span dir="ltr">{d.projected.net > 0 ? '+' : ''}{f.money(d.projected.net)}</span>
                  </p>
                  {toDate && (
                    <p className="text-xs tabular-nums text-muted-foreground">
                      {t('fork.dashboardViews.results.netConfirmed', { date: f.day(d.confirmed_on), amount: f.money(d.confirmed.net) })}
                    </p>
                  )}
                </div>
                <dl className="grid grid-cols-2 gap-3">
                  <div>
                    <dt className="text-xs text-muted-foreground">{t('fork.dashboardViews.results.income')}</dt>
                    <dd className="text-base font-semibold tabular-nums text-amount-positive"><span dir="ltr">+{f.money(d.projected.income)}</span></dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">{t('fork.dashboardViews.results.expenses')}</dt>
                    <dd className="text-base font-semibold tabular-nums text-amount-negative"><span dir="ltr">-{f.money(d.projected.expenses)}</span></dd>
                  </div>
                </dl>
              </div>
            )
          }

          if (view === 'chart') {
            const bars = resultBars(d).map((b) => ({ ...b, label: t(`fork.dashboardViews.results.${b.key}`) }))
            return (
              <div className="flex flex-1 flex-col gap-1" data-testid="fork-results-chart">
                <div className="h-48 shrink-0">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={bars} margin={{ top: 4, right: 4, bottom: 0, left: 0 }} barGap={2}>
                    <CartesianGrid vertical={false} stroke="var(--color-border)" />
                    <XAxis dataKey="label" tickLine={false} axisLine={false} tick={{ fontSize: '0.75rem', fill: 'var(--muted-foreground)' }} />
                    <YAxis hide />
                    <Tooltip
                      cursor={{ fill: 'var(--color-muted)', opacity: 0.4 }}
                      content={({ active, payload }) => {
                        const row = payload?.[0]?.payload as (typeof bars)[number] | undefined
                        if (!active || !row) return null
                        return (
                          <div className="rounded-lg border border-border bg-popover p-2 text-xs shadow-md">
                            <p className="font-semibold">{row.label}</p>
                            <p className="tabular-nums">{t('fork.dashboardViews.confirmedShort')} {f.money(row.confirmed)}</p>
                            <p className="tabular-nums">{t('fork.dashboardViews.projected')} {f.money(row.projected)}</p>
                          </div>
                        )
                      }}
                    />
                    <Bar dataKey="confirmed" radius={[3, 3, 0, 0]} isAnimationActive={false}>
                      {bars.map((b) => <Cell key={b.key} fill={b.color} />)}
                    </Bar>
                    <Bar dataKey="projected" radius={[3, 3, 0, 0]} isAnimationActive={false}>
                      {bars.map((b) => <Cell key={b.key} fill={b.color} fillOpacity={0.4} stroke={b.color} strokeDasharray="3 2" />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
                </div>
                <p className="text-xs text-muted-foreground">{t('fork.dashboardViews.results.chartLegend')}</p>
              </div>
            )
          }

          return (
            <>
            <table className="w-full text-sm tabular-nums">
              <thead>
                <tr className="text-xs text-muted-foreground">
                  <th className="sr-only">{t('fork.dashboardViews.results.title')}</th>
                  {toDate && <th className="pb-1 text-end font-medium">{t('fork.dashboardViews.results.toDate', { date: f.day(d.confirmed_on) })}</th>}
                  <th className="pb-1 text-end font-medium">
                    {t(closed ? 'fork.dashboardViews.results.closed' : 'fork.dashboardViews.results.toEnd', { date: endDate })}
                  </th>
                </tr>
              </thead>
              <tbody>
                {resultLines(d).map((line) => (
                  <tr key={line.key} data-testid={`fork-results-${line.key}`} className={cn(line.strong && 'border-t border-border font-semibold')}>
                    <td className="py-0.5 pe-2">{t(`fork.dashboardViews.results.${line.key}`)}</td>
                    {toDate && <td className={cn('py-0.5 text-end', line.confirmed != null && signedClass(line.confirmed))}>{line.confirmed == null ? '' : f.money(line.confirmed)}</td>}
                    <td className={cn('py-0.5 text-end', signedClass(line.projected))}>{f.money(line.projected)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <MissingRateNotice currencies={d.unconverted_currencies} />
            </>
          )
        }}
      </ViewBody>
    </ViewCard>
  )
}
