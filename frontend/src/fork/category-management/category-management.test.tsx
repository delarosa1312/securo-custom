import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { renderWithProviders, t } from '@/test/utils'
import type { Category } from '@/types'

import { MergeCategoryDialog } from './merge-dialog'
import { NormalizeTagsButton } from './normalize-tags'
import type { MergePreview, TagMigrationPreview } from './types'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/lib/api', () => ({ default: http }))
vi.mock('sonner', () => ({ toast }))
vi.mock('@/components/category-select', () => ({
  CategorySelect: ({ value, onChange, categories }: {
    value: string; onChange: (value: string) => void; categories: Category[]
  }) => (
    <select aria-label="target" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">-</option>
      {categories.map((cat) => <option key={cat.id} value={cat.id}>{cat.name}</option>)}
    </select>
  ),
}))

const KEY = 'fork.categoryManagement'
const cat = (id: string, name: string): Category => ({ id, name, icon: 'x', color: '#000000', is_hidden: false } as Category)
const source = cat('a', 'Synthetic Source')
const categories = [source, cat('b', 'Synthetic Target')]

const mergePreview: MergePreview = {
  source: { id: 'a', name: 'Synthetic Source' }, target: { id: 'b', name: 'Synthetic Target' },
  moves: {
    transactions: 3, split_transactions: 0, budgets: 1, recurring: 0, provisions: 1, recurring_lines: 0, rules: 2,
    forecast_exclusions: 1,
  },
  archive_source: true, blockers: [], notes: ['exclusion_differs'],
}

const tagPreview: TagMigrationPreview = {
  transactions: 2, to_change: 2, already_done: 0, unusable: 0, too_long: 0, new_tags: ['#trip-2025'], truncated: false,
  items: [
    { id: 't1', date: '2025-01-05', description: 'Synthetic Dinner', add: ['#trip-2025'], notes_after: 'x' },
    { id: 't2', date: '2025-01-06', description: 'Synthetic Taxi', add: ['#trip-2025'], notes_after: 'y' },
  ],
  apply_body: { transaction_ids: ['t1', 't2'] },
}

beforeEach(() => {
  vi.clearAllMocks()
  http.post.mockResolvedValue({ data: { applied: true, changed: 2, skipped: 0 } })
})

describe('Merge categories', () => {
  it('shows what moves, including exclusions and provisions, and archives by default', async () => {
    http.get.mockResolvedValue({ data: mergePreview })
    const onClose = vi.fn()
    const { user } = renderWithProviders(<MergeCategoryDialog source={source} categories={categories} groups={[]} onClose={onClose} />)
    await user.selectOptions(screen.getByLabelText('target'), 'b')
    await screen.findByText(t(`${KEY}.moves.provisions`))
    expect(screen.getByText(t(`${KEY}.moves.forecast_exclusions`))).toBeInTheDocument()
    expect(http.get).toHaveBeenCalledWith('/categories/merge-preview', { params: { source_id: 'a', target_id: 'b', archive: true } })
    expect(http.post).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: t(`${KEY}.mergeAndArchive`) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/categories/merge', { source_id: 'a', target_id: 'b', archive: true }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('offers delete as an explicit choice and blocks a refused merge', async () => {
    http.get.mockResolvedValue({ data: { ...mergePreview, blockers: ['A provision uses this category'] } })
    const { user } = renderWithProviders(<MergeCategoryDialog source={source} categories={categories} groups={[]} onClose={vi.fn()} />)
    await user.selectOptions(screen.getByLabelText('target'), 'b')
    expect(await screen.findByText('A provision uses this category')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t(`${KEY}.mergeAndArchive`) })).toBeDisabled()
    await user.click(screen.getByRole('radio', { name: new RegExp(t(`${KEY}.delete`)) }))
    expect(http.get).toHaveBeenLastCalledWith('/categories/merge-preview', { params: { source_id: 'a', target_id: 'b', archive: false } })
  })
})

describe('Normalize tags', () => {
  it('previews first and applies exactly the previewed transactions', async () => {
    http.get.mockResolvedValue({ data: tagPreview })
    const { user } = renderWithProviders(<NormalizeTagsButton />)
    await user.click(screen.getByRole('button', { name: new RegExp(t(`${KEY}.tags.open`)) }))
    await screen.findByText('Synthetic Dinner')
    expect(http.post).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: t(`${KEY}.tags.apply`, { count: 2 }) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/tags/migrate-imported', { transaction_ids: ['t1', 't2'] }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(t(`${KEY}.tags.done`, { count: 2 })))
  })

  it('says so when nothing is left to convert', async () => {
    http.get.mockResolvedValue({ data: { ...tagPreview, items: [], to_change: 0, already_done: 4 } })
    const { user } = renderWithProviders(<NormalizeTagsButton />)
    await user.click(screen.getByRole('button', { name: new RegExp(t(`${KEY}.tags.open`)) }))
    expect(await screen.findByText(t(`${KEY}.tags.nothing`, { done: 4 }))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Add tags/ })).not.toBeInTheDocument()
  })
})
