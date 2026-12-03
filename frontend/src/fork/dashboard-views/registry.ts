// Fork #98: the control-center widgets in the dashboard library. Not optional, so a new user's default
// arrangement starts with them; a saved arrangement is left as it is (they are added from the library).
import { ArrowDownToLine, ArrowUpFromLine, ChartArea, Landmark, Shapes, TableProperties } from 'lucide-react'

import type { WidgetEntry } from '@/lib/library'

const k = (name: string) => `fork.dashboardViews.${name}`

export const FORK_DASHBOARD_WIDGETS: WidgetEntry[] = [
  { id: 'fork-account-balances', titleKey: k('accountBalances.title'), descriptionKey: k('accountBalances.hint'), icon: Landmark, span: 4, minSpan: 4 },
  { id: 'fork-cash-flow', titleKey: k('cashFlow.title'), descriptionKey: k('cashFlow.hint'), icon: ChartArea, span: 8, minSpan: 6, tall: true },
  { id: 'fork-payables', titleKey: k('payables.title'), descriptionKey: k('payables.hint'), icon: ArrowUpFromLine, span: 4, minSpan: 4 },
  { id: 'fork-receivables', titleKey: k('receivables.title'), descriptionKey: k('receivables.hint'), icon: ArrowDownToLine, span: 4, minSpan: 4 },
  { id: 'fork-results', titleKey: k('results.title'), descriptionKey: k('results.hint'), icon: TableProperties, span: 4, minSpan: 4 },
  { id: 'fork-categories', titleKey: k('categories.title'), descriptionKey: k('categories.hint'), icon: Shapes, span: 6, minSpan: 4, optional: true },
]
