// Fork #23: the Occurrences dialog of a split series lists every part's occurrences in date order, each with its own
// amount, a line where the values change, and Skip, Undo skip and Edit acting on the part the occurrence belongs to.
// The row menu no longer repeats upstream's History button. Synthetic data.
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/utils'

const lifecycle = vi.hoisted(() => ({ occurrences: vi.fn(), skip: vi.fn(), unskip: vi.fn() }))
vi.mock('./api', () => ({ recurringLifecycle: lifecycle }))
vi.mock('@/lib/api', () => ({ default: {}, api: {} }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))

import type { LifecycleRecurring } from './edit-scope'
import { RowMenu } from './list-parts'
import { OccurrencesDialog } from './occurrence-dialogs'

const part = (id: string, amount: number, start: string, extra: Record<string, unknown> = {}) => ({
  id, description: 'Synthetic Rent', amount, currency: 'USD', type: 'debit', frequency: 'monthly',
  weekend_adjustment: 'none', day_of_month: 10, start_date: start, end_date: null, is_active: true,
  auto_generate: true, next_occurrence: start, account_id: 'acc-1', category_id: null,
  destination_account_id: null, destination_amount: null, deleted_at: null, predecessor_id: null, ...extra,
}) as unknown as LifecycleRecurring
const earlier = part('rec-a', 1500, '2027-01-10', { end_date: '2027-03-09', is_active: false })
const current = part('rec-b', 1600, '2027-03-10', { predecessor_id: 'rec-a' })
const occurrence = (recurring_id: string, nominal_date: string, amount: string, state: string) => ({
  recurring_id, nominal_date, date: nominal_date, amount, destination_amount: null, state, transaction_id: null,
})

beforeEach(() => {
  vi.clearAllMocks()
  lifecycle.occurrences.mockResolvedValue([
    occurrence('rec-a', '2027-02-10', '1500.00', 'skipped'),
    occurrence('rec-b', '2027-03-10', '1600.00', 'scheduled'),
  ])
  lifecycle.skip.mockResolvedValue(undefined)
  lifecycle.unskip.mockResolvedValue(undefined)
})

describe('Occurrences of a split series', () => {
  it('shows each part amount and acts on its own part', async () => {
    const onRecord = vi.fn()
    const { user } = renderWithProviders(
      <OccurrencesDialog schedule={current} parts={[earlier, current]} canWrite onClose={() => {}} onRecord={onRecord} onLink={() => {}} />,
    )
    const rows = await screen.findAllByTestId('occurrence-row')
    expect(lifecycle.occurrences).toHaveBeenCalledWith('rec-b')
    expect(rows[0]).toHaveTextContent('$1,500.00')
    expect(rows[1]).toHaveTextContent('$1,600.00')

    await user.click(within(rows[0]).getByRole('button', { name: 'Undo skip' }))
    await waitFor(() => expect(lifecycle.unskip).toHaveBeenCalledWith('rec-a', '2027-02-10'))
    await user.click(within(rows[1]).getByRole('button', { name: 'Skip' }))
    await waitFor(() => expect(lifecycle.skip).toHaveBeenCalledWith('rec-b', '2027-03-10'))
    await user.click(within(rows[1]).getByRole('button', { name: 'Edit' }))
    expect(onRecord).toHaveBeenCalledWith(expect.objectContaining({ schedule: current, nominalDate: '2027-03-10' }), true)
  })

  it('reads only in a read-only workspace', async () => {
    renderWithProviders(
      <OccurrencesDialog schedule={current} parts={[earlier, current]} canWrite={false} onClose={() => {}} onRecord={() => {}} onLink={() => {}} />,
    )
    const rows = await screen.findAllByTestId('occurrence-row')
    expect(within(rows[0]).queryByRole('button', { name: 'Undo skip' })).not.toBeInTheDocument()
  })

  it('marks where the values change, once, with the new part values', async () => {
    renderWithProviders(
      <OccurrencesDialog schedule={current} parts={[earlier, current]} canWrite onClose={() => {}} onRecord={() => {}} onLink={() => {}} />,
    )
    await screen.findAllByTestId('occurrence-row')
    const lines = screen.getAllByTestId('occurrence-part-change')
    expect(lines).toHaveLength(1)
    expect(lines[0]).toHaveTextContent(/^Changed from Mar 10, 2027: .*\$1,600\.00 monthly$/)
    const order = [...document.querySelectorAll('[data-testid="occurrence-row"], [data-testid="occurrence-part-change"]')]
    expect(order.map((el) => el.getAttribute('data-testid'))).toEqual(['occurrence-row', 'occurrence-part-change', 'occurrence-row'])
  })

  it('shows no line for a series never split', async () => {
    const alone = part('rec-c', 30, '2027-01-05', { description: 'Synthetic Gym' })
    lifecycle.occurrences.mockResolvedValue([
      occurrence('rec-c', '2027-01-05', '30.00', 'scheduled'),
      occurrence('rec-c', '2027-02-05', '30.00', 'scheduled'),
    ])
    renderWithProviders(
      <OccurrencesDialog schedule={alone} canWrite onClose={() => {}} onRecord={() => {}} onLink={() => {}} />,
    )
    expect(await screen.findAllByTestId('occurrence-row')).toHaveLength(2)
    expect(screen.queryByTestId('occurrence-part-change')).not.toBeInTheDocument()
  })
})

describe('Row menu', () => {
  it('has no Price history item: upstream History button opens it', async () => {
    const { user } = renderWithProviders(<RowMenu rt={current} canWrite onAction={() => {}} />)
    await user.click(screen.getByTestId('recurring-row-menu'))
    const items = await screen.findAllByRole('menuitem')
    expect(items.map((item) => item.textContent)).toEqual(['Edit', 'Occurrences', 'Pause', 'End series...', 'Delete'])
    expect(screen.queryByTestId('recurring-menu-priceHistory')).not.toBeInTheDocument()
  })
})
