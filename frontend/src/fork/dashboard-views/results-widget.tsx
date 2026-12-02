// Fork #98: the month's results, confirmed to today and projected to the month's end. The projected column adds up:
// opening + income - expenses + transfers in - transfers out + other + exchange rate adjustment = closing.
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type MonthFlow } from './api'
import { ViewBody, ViewCard } from './frame'
import { signedClass, useFormat, useViewSelection } from './hooks'
import { resultLines } from './logic'
import { DASHBOARD_VIEW_IDS } from './view-ids'

export function ResultsWidget({ month, currency }: { month: string; currency: string }) {
  const { t } = useTranslation()
  const { scope, selection, key, enabled } = useViewSelection(DASHBOARD_VIEW_IDS.results, month, 'available')
  const query = useQuery<MonthFlow>({
    queryKey: ['dashboard', 'fork-month-flow', ...key],
    queryFn: () => dashboardViews.monthFlow(selection),
    enabled,
  })
  const f = useFormat(query.data?.currency ?? currency)

  return (
    <ViewCard testId="fork-results" title={t('fork.dashboardViews.results.title')} action={<AccountScopeSelector scope={scope} />}>
      <ViewBody scope={scope} query={query}>
        {(d) => {
          const closed = d.confirmed_on >= (d.days.at(-1)?.date ?? d.confirmed_on)
          // A month not started yet has nothing confirmed in it: one column, to its end.
          const started = d.confirmed_on >= (d.days[0]?.date ?? d.confirmed_on)
          const toDate = started && !closed
          return (
            <table className="w-full text-xs tabular-nums">
              <thead>
                <tr className="text-[11px] text-muted-foreground">
                  <th className="sr-only">{t('fork.dashboardViews.results.title')}</th>
                  {toDate && <th className="pb-1 text-end font-medium">{t('fork.dashboardViews.results.toDate', { date: f.day(d.confirmed_on) })}</th>}
                  <th className="pb-1 text-end font-medium">
                    {t(closed ? 'fork.dashboardViews.results.closed' : 'fork.dashboardViews.results.toEnd', { date: f.day(d.days.at(-1)?.date ?? d.month) })}
                  </th>
                </tr>
              </thead>
              <tbody>
                {resultLines(d).map((line) => (
                  <tr key={line.key} data-testid={`fork-results-${line.key}`} className={cn(line.strong && 'border-t border-border font-semibold')}>
                    <td className="py-1 pe-2">{t(`fork.dashboardViews.results.${line.key}`)}</td>
                    {toDate && <td className={cn('py-1 text-end', line.confirmed != null && signedClass(line.confirmed))}>{line.confirmed == null ? '' : f.money(line.confirmed)}</td>}
                    <td className={cn('py-1 text-end', signedClass(line.projected))}>{f.money(line.projected)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        }}
      </ViewBody>
    </ViewCard>
  )
}
