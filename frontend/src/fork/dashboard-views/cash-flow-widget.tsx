// Fork #98: the month's daily balance, confirmed to today and projected after, with its lowest point.
import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Area, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { cn } from '@/lib/utils'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type MonthFlow } from './api'
import { ViewBody, ViewCard } from './frame'
import { MissingRateNotice } from './missing-rate-notice'
import { signedClass, useFormat, useViewSelection } from './hooks'
import { chartPoints, type Point } from './logic'
import { DASHBOARD_VIEW_IDS } from './view-ids'

const TOOLTIP_MOVES = 6

export function CashFlowWidget({ month, currency }: { month: string; currency: string }) {
  const { t } = useTranslation()
  const { scope, selection, key, enabled } = useViewSelection(DASHBOARD_VIEW_IDS.cashFlow, month, 'available')
  const query = useQuery<MonthFlow>({
    queryKey: ['dashboard', 'fork-month-flow', ...key],
    queryFn: () => dashboardViews.monthFlow(selection),
    enabled,
  })
  const f = useFormat(query.data?.currency ?? currency)
  const points = useMemo(() => (query.data ? chartPoints(query.data) : []), [query.data])

  return (
    <ViewCard
      testId="fork-cash-flow"
      title={t('fork.dashboardViews.cashFlow.title')}
      subtitle={query.data && query.data.days.length > 0 && t('fork.dashboardViews.rangeLine', {
        from: f.day(query.data.days[0].date), to: f.day(query.data.days[query.data.days.length - 1].date),
      })}
      action={<AccountScopeSelector scope={scope} />}
    >
      <ViewBody scope={scope} query={query} height="h-56">
        {(d) => (
          <div className="flex flex-1 flex-col gap-3">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs @md:grid-cols-4">
              <Figure label={t('fork.dashboardViews.cashFlow.opening', { date: f.day(d.days[0]?.date ?? d.month) })} value={f.money(d.opening)} tone={d.opening} />
              <Figure label={t('fork.dashboardViews.cashFlow.closing', { date: f.day(d.days.at(-1)?.date ?? d.month) })} value={f.money(d.closing)} tone={d.closing} />
              {d.lowest && (
                <Figure label={t('fork.dashboardViews.cashFlow.lowest', { date: f.day(d.lowest.date) })} value={f.money(d.lowest.balance)} tone={d.lowest.balance} testId="fork-cash-flow-lowest" />
              )}
              {d.first_negative && (
                <div data-testid="fork-cash-flow-negative">
                  <dt className="text-muted-foreground">{t('fork.dashboardViews.cashFlow.firstNegative')}</dt>
                  <dd className="font-semibold text-rose-500">{f.day(d.first_negative)}</dd>
                </div>
              )}
            </dl>
            <div className="h-48 min-h-0 flex-1">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={points} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
                  <XAxis dataKey="day" tickLine={false} axisLine={false} tick={{ fontSize: '0.75rem', fill: 'var(--muted-foreground)' }} interval="preserveStartEnd" />
                  <YAxis hide domain={['auto', 'auto']} />
                  <ReferenceLine y={0} stroke="var(--color-border)" />
                  {d.days.some((day) => day.date === d.today) && (
                    <ReferenceLine x={Number(d.today.slice(8, 10))} stroke="var(--color-muted-foreground)" strokeDasharray="2 2" />
                  )}
                  <Area dataKey="confirmed" type="stepAfter" stroke="var(--color-primary)" fill="var(--color-primary)" fillOpacity={0.08} strokeWidth={2} connectNulls={false} isAnimationActive={false} />
                  <Line dataKey="projected" type="stepAfter" stroke="var(--color-primary)" strokeDasharray="4 3" strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
                  <Tooltip content={<DayTooltip f={f} />} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
            <MissingRateNotice currencies={d.unconverted_currencies} />
          </div>
        )}
      </ViewBody>
    </ViewCard>
  )
}

function Figure({ label, value, tone, testId }: { label: string; value: string; tone: number; testId?: string }) {
  return (
    <div data-testid={testId}>
      <dt className="truncate text-muted-foreground">{label}</dt>
      <dd className={cn('font-semibold tabular-nums', signedClass(tone))}>{value}</dd>
    </div>
  )
}

function DayTooltip({ active, payload, f }: {
  active?: boolean
  payload?: { payload: Point }[]
  f: ReturnType<typeof useFormat>
}) {
  const { t } = useTranslation()
  const point = payload?.[0]?.payload
  if (!active || !point) return null
  const day = point.source
  const moves = day.movements.slice(0, TOOLTIP_MOVES)
  return (
    <div className="max-w-64 rounded-lg border border-border bg-popover p-2 text-xs shadow-md">
      <p className="font-semibold">
        {f.day(day.date)} · {t(day.projected ? 'fork.dashboardViews.projected' : 'fork.dashboardViews.confirmedShort')}
      </p>
      <p className={cn('tabular-nums', signedClass(day.balance))}>{t('fork.dashboardViews.cashFlow.balance')} {f.money(day.balance)}</p>
      {moves.length > 0 && (
        <ul className="mt-1 space-y-0.5 border-t border-border pt-1">
          {moves.map((m, i) => (
            <li key={`${m.id ?? m.recurring_id}-${i}`} className="flex justify-between gap-3">
              <span className="truncate">{m.description}</span>
              <span className={cn('shrink-0 tabular-nums', m.amount < 0 ? 'text-foreground' : 'text-amount-positive')}>{f.money(m.amount)}</span>
            </li>
          ))}
          {day.movements.length > TOOLTIP_MOVES && (
            <li className="text-muted-foreground">{t('fork.dashboardViews.moreItems', { count: day.movements.length - TOOLTIP_MOVES })}</li>
          )}
        </ul>
      )}
    </div>
  )
}
