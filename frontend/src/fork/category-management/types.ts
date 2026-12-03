export interface CategoryUsageItem {
  id: string
  name: string
  unused: boolean
}

export const MOVE_KEYS = [
  'transactions', 'split_transactions', 'budgets', 'recurring', 'provisions', 'recurring_lines', 'rules',
  'forecast_exclusions',
] as const

export type MoveKey = (typeof MOVE_KEYS)[number]

export interface MergePreview {
  source: { id: string; name: string }
  target: { id: string; name: string }
  moves: Record<MoveKey, number>
  archive_source: boolean
  blockers: string[]
  notes: ('flags_differ' | 'exclusion_differs')[]
}

export interface TagMigrationItem {
  id: string
  date: string
  description: string
  add: string[]
  notes_after: string
}

export interface TagMigrationPreview {
  transactions: number
  to_change: number
  already_done: number
  unusable: number
  too_long: number
  new_tags: string[]
  items: TagMigrationItem[]
  truncated: boolean
  apply_body: { transaction_ids: string[] }
}
