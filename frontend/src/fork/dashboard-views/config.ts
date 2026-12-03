// Fork #120: what a consolidated widget remembers (the layout item's `config`) and how saved layouts from before the
// consolidation map onto the merged widgets. Pure, tested on its own.
export type WidgetConfig = Record<string, string | number | boolean>

/** Widgets folded into another one: the id they now live under and the mode that reproduces them. */
export const LEGACY_WIDGETS: Record<string, { id: string; config: WidgetConfig }> = {
  'month-result': { id: 'fork-results', config: { view: 'summary' } },
  'spending-distribution': { id: 'fork-categories', config: { side: 'expenses', form: 'donut' } },
  upcoming: { id: 'fork-payables', config: { direction: 'both', window: 'rolling' } },
}

/** A saved config as the widgets may rely on it: scalar values under short names, else nothing. */
export function cleanConfig(config: unknown): WidgetConfig | undefined {
  if (!config || typeof config !== 'object' || Array.isArray(config)) return undefined
  const out: WidgetConfig = {}
  for (const [key, value] of Object.entries(config)) {
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') out[key] = value
  }
  return Object.keys(out).length > 0 ? out : undefined
}

function pick<T extends string>(config: WidgetConfig | undefined, key: string, allowed: readonly T[], fallback: T): T {
  const value = config?.[key]
  return allowed.includes(value as T) ? (value as T) : fallback
}

export const RESULTS_VIEWS = ['table', 'summary', 'chart'] as const
export type ResultsView = (typeof RESULTS_VIEWS)[number]
export const resultsView = (c?: WidgetConfig) => pick(c, 'view', RESULTS_VIEWS, 'table')

export const CATEGORY_SIDES = ['income', 'expenses'] as const
export const CATEGORY_FORMS = ['bars', 'donut'] as const
export const CATEGORY_BASES = ['projected', 'confirmed'] as const
export function categoriesConfig(c?: WidgetConfig) {
  return {
    side: pick(c, 'side', CATEGORY_SIDES, 'income'),
    form: pick(c, 'form', CATEGORY_FORMS, 'bars'),
    basis: pick(c, 'basis', CATEGORY_BASES, 'projected'),
    budget: c?.budget === true,
  }
}

export const BILL_DIRECTIONS = ['payable', 'receivable', 'both'] as const
export const BILL_WINDOWS = ['month', 'rolling'] as const
export type BillDirection = (typeof BILL_DIRECTIONS)[number]
export function billsConfig(c: WidgetConfig | undefined, direction: 'payable' | 'receivable') {
  return {
    direction: pick(c, 'direction', BILL_DIRECTIONS, direction),
    window: pick(c, 'window', BILL_WINDOWS, 'month'),
  }
}
