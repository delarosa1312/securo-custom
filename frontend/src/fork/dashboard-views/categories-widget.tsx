// Fork #98: income or expenses by category for the month, a refund netted in its own category.
// Fork #120: the one category breakdown: side, bars or donut, confirmed or projected, and the budget beside it.
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Cell, Pie, PieChart, ResponsiveContainer } from 'recharts'

import { budgets } from '@/lib/api'
import { CategoryIcon } from '@/components/category-icon'
import { cn } from '@/lib/utils'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type CategoryBreakdown } from './api'
import { CATEGORY_BASES, CATEGORY_FORMS, CATEGORY_SIDES, categoriesConfig, type WidgetConfig } from './config'
import { Segmented, ViewBody, ViewCard } from './frame'
import { MissingRateNotice } from './missing-rate-notice'
import { useFormat, useViewSelection } from './hooks'
import { categorySlices } from './logic'
import { DASHBOARD_VIEW_IDS } from './view-ids'

export function CategoriesWidget({ month, currency, config, onConfig }: {
  month: string
  currency: string
  config?: WidgetConfig
  onConfig?: (patch: WidgetConfig) => void
}) {
  const { t } = useTranslation()
  const { side, form, basis, budget } = categoriesConfig(config)
  const { scope, selection, key, enabled } = useViewSelection(DASHBOARD_VIEW_IDS.categories, month, 'all')
  const query = useQuery<CategoryBreakdown>({
    queryKey: ['dashboard', 'fork-categories', ...key],
    queryFn: () => dashboardViews.categories(selection),
    enabled,
  })
  // The budget is the month's plan per category, so it sits beside expenses only.
  // The plan covers every account, so it is offered only while this widget shows every account.
  const allAccounts = scope.queryIds === undefined
  const withBudget = budget && side === 'expenses' && allAccounts
  const plan = useQuery({
    queryKey: ['budgets', 'comparison', month],
    queryFn: () => budgets.comparison(`${month}-01`),
    enabled: withBudget,
  })
  const planned = new Map((plan.data ?? []).filter((b) => b.budget_amount != null).map((b) => [b.category_id, Number(b.budget_amount)]))
  const f = useFormat(query.data?.currency ?? currency)
  const label = (group: string, v: string) => t(`fork.dashboardViews.categories.${group}.${v}`)
  const controls = (
    <>
      <Segmented testId="fork-categories-side" label={t('fork.dashboardViews.categories.title')} value={side} onChange={(v) => onConfig?.({ side: v })}
        options={CATEGORY_SIDES.map((v) => ({ value: v, label: t(`fork.dashboardViews.categories.${v}`) }))} />
      <Segmented testId="fork-categories-form" label={t('fork.dashboardViews.categories.form')} value={form} onChange={(v) => onConfig?.({ form: v })}
        options={CATEGORY_FORMS.map((v) => ({ value: v, label: label('forms', v) }))} />
      <Segmented testId="fork-categories-basis" label={t('fork.dashboardViews.categories.basis')} value={basis} onChange={(v) => onConfig?.({ basis: v })}
        options={CATEGORY_BASES.map((v) => ({ value: v, label: label('bases', v) }))} />
      {side === 'expenses' && allAccounts && (
        <button
          type="button"
          data-testid="fork-categories-budget"
          aria-pressed={budget}
          onClick={() => onConfig?.({ budget: !budget })}
          className={cn('rounded-md border border-border px-2 py-1 text-xs', budget ? 'bg-muted font-medium text-foreground' : 'text-muted-foreground')}
        >
          {t('fork.dashboardViews.categories.budget')}
        </button>
      )}
    </>
  )

  return (
    <ViewCard testId="fork-categories" title={t('fork.dashboardViews.categories.title')} action={<AccountScopeSelector scope={scope} />}>
      <div className="mb-3 flex flex-wrap gap-2">{controls}</div>
      <ViewBody scope={scope} query={query}>
        {(d) => {
          const lines = d[side]
          const total = side === 'income' ? d.income_total : d.expenses_total
          const value = (l: (typeof lines)[number]) => l[basis]
          const top = Math.max(...lines.map(value), 1)
          if (lines.length === 0) {
            return <p className="py-6 text-center text-sm text-muted-foreground">{t(`fork.dashboardViews.categories.none.${side}`)}</p>
          }
          const slices = categorySlices(lines, basis, t('fork.dashboardViews.categories.other'))
          const sum = slices.reduce((acc, s) => acc + s.value, 0)
          return (
            <div className="flex flex-1 flex-col gap-2">
              <p className="text-xs text-muted-foreground">
                {t('fork.dashboardViews.categories.total', { confirmed: f.money(total.confirmed), projected: f.money(total.projected) })}
              </p>
              {form === 'donut' && (
                <div className="relative mx-auto size-36 shrink-0" data-testid="fork-categories-donut">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie data={slices} dataKey="value" nameKey="name" innerRadius="70%" outerRadius="100%" stroke="none" paddingAngle={1.5} isAnimationActive={false}>
                        {slices.map((s) => <Cell key={s.key} fill={s.color ?? 'var(--chart-muted)'} />)}
                      </Pie>
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                    <span className="text-xs text-muted-foreground">{label('bases', basis)}</span>
                    <span className="text-base font-bold tabular-nums">{f.money(sum)}</span>
                  </div>
                </div>
              )}
              <ul className="space-y-1.5">
                {lines.map((line) => {
                  const cap = withBudget && line.category_id ? planned.get(line.category_id) : undefined
                  return (
                    <li key={line.category_id ?? 'none'} className="text-sm">
                      <div className="flex items-center gap-2">
                        <CategoryIcon icon={line.icon} color={line.color} size="sm" />
                        <span className="min-w-0 flex-1 truncate">{line.name ?? t('fork.dashboardViews.categories.uncategorized')}</span>
                        {form === 'donut' && sum > 0 && value(line) > 0 && (
                          <span className="rounded-full bg-muted px-1.5 text-xs tabular-nums text-muted-foreground">{Math.round((value(line) / sum) * 100)}%</span>
                        )}
                        <span className="w-24 text-end font-semibold tabular-nums">{f.money(value(line))}</span>
                      </div>
                      {form === 'bars' && (
                        <div className="ms-7 mt-1 h-1 rounded bg-muted">
                          <div className="h-1 rounded" style={{ width: `${(value(line) / top) * 100}%`, background: line.color ?? 'var(--color-primary)' }} />
                        </div>
                      )}
                      {withBudget && (
                        <p className={cn('ms-7 text-xs tabular-nums', cap != null && value(line) > cap ? 'font-medium text-amount-negative' : 'text-muted-foreground')}>
                          {cap == null
                            ? t('fork.dashboardViews.categories.noBudget')
                            : value(line) > cap
                              ? t('fork.dashboardViews.categories.overBudget', { budget: f.money(cap), amount: f.money(value(line) - cap) })
                              : t('fork.dashboardViews.categories.ofBudget', { budget: f.money(cap) })}
                        </p>
                      )}
                    </li>
                  )
                })}
              </ul>
              <MissingRateNotice currencies={d.unconverted_currencies} />
            </div>
          )
        }}
      </ViewBody>
    </ViewCard>
  )
}
