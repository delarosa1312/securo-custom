// #70: End on a series changed from a date, and the list row of a split series. Synthetic data.
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/utils'

const lifecycle = vi.hoisted(() => ({ end: vi.fn() }))
vi.mock('./api', () => ({ recurringLifecycle: lifecycle }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))
// A plain date field, so a test can pick the last date.
vi.mock('@/components/ui/date-picker-input', () => ({
  DatePickerInput: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <input type="date" value={value} aria-label="date" onChange={(event) => onChange(event.target.value)} />
  ),
}))

import type { LifecycleRecurring } from './edit-scope'
import { SeriesActionDialog } from './series-dialogs'
import { seriesView } from './tabs'

const part = (id: string, amount: number, start: string, over: Partial<LifecycleRecurring> = {}) => ({
  id, description: 'Rent', amount, currency: 'USD', type: 'debit', frequency: 'monthly', weekend_adjustment: 'none',
  day_of_month: 10, start_date: start, end_date: null, is_active: true, auto_generate: true, next_occurrence: start,
  account_id: 'acc-1', category_id: null, destination_account_id: null, destination_amount: null, deleted_at: null,
  predecessor_id: null, ...over,
}) as unknown as LifecycleRecurring

const earlier = part('rec-a', 1500, '2098-01-10', { end_date: '2099-01-09' })
const current = part('rec-b', 1600, '2099-01-10', { predecessor_id: 'rec-a' })
const impact = { history: 0, follow: [], removed: [], edited: [], skipped_kept: [], skipped_dropped: [] }

beforeEach(() => {
  vi.clearAllMocks()
  lifecycle.end.mockResolvedValue({ schedule: null, impact, preview: true })
})

describe('End series on a split series', () => {
  it('starts at the current part, so the default never cancels a change to come', async () => {
    renderWithProviders(
      <SeriesActionDialog schedule={current} action="end" partStarts={['2098-01-10', '2099-01-10']} onClose={() => {}} />,
    )
    await waitFor(() => expect(lifecycle.end).toHaveBeenCalledWith('rec-b', { last_date: '2099-01-10', delete_scheduled: false, preview: true }))
    expect(screen.queryByTestId('end-later-values')).not.toBeInTheDocument()
  })

  it('takes a date before the change and names the first values it cancels', async () => {
    renderWithProviders(
      <SeriesActionDialog
        schedule={current}
        action="end"
        partStarts={['2098-01-10', '2098-07-10', '2099-01-10']}
        onClose={() => {}}
      />,
    )
    fireEvent.change(await screen.findByLabelText('date'), { target: { value: '2098-03-20' } })
    await waitFor(() => expect(lifecycle.end).toHaveBeenLastCalledWith('rec-b', { last_date: '2098-03-20', delete_scheduled: false, preview: true }))
    expect(await screen.findByTestId('end-later-values')).toHaveTextContent('The values from Jul 10, 2098 on are cancelled with it.')
  })

  it('refuses a date before the first part', async () => {
    renderWithProviders(
      <SeriesActionDialog schedule={current} action="end" partStarts={['2098-01-10', '2099-01-10']} onClose={() => {}} />,
    )
    await waitFor(() => expect(lifecycle.end).toHaveBeenCalledTimes(1))
    fireEvent.change(await screen.findByLabelText('date'), { target: { value: '2097-12-31' } })
    expect(screen.getByTestId('series-confirm')).toBeDisabled()
    expect(lifecycle.end).toHaveBeenCalledTimes(1)
  })
})

describe('The list row of a split series', () => {
  it('runs while any part runs and shows its earliest next occurrence', () => {
    const view = seriesView(current, [earlier, current])
    expect(view).toMatchObject({ id: 'rec-b', is_active: true, next_occurrence: '2098-01-10', amount: 1600 })
  })

  it('after an End before the change, shows the running part and its amount', () => {
    const ended = part('rec-b', 1600, '2099-01-10', { predecessor_id: 'rec-a', end_date: '2098-03-20', is_active: false })
    const running = part('rec-a', 1500, '2098-01-10', { end_date: '2098-03-20', next_occurrence: '2098-02-10' })
    expect(seriesView(ended, [running, ended])).toMatchObject({
      id: 'rec-b', is_active: true, next_occurrence: '2098-02-10', amount: 1500, end_date: '2098-03-20',
    })
  })

  it('reads paused when every part is, and leaves a series never split alone', () => {
    const paused = [part('rec-a', 1500, '2098-01-10', { end_date: '2099-01-09', is_active: false }), part('rec-b', 1600, '2099-01-10', { predecessor_id: 'rec-a', is_active: false })]
    expect(seriesView(paused[1], paused).is_active).toBe(false)
    const plain = part('rec-c', 90, '2098-01-05')
    expect(seriesView(plain, [plain])).toBe(plain)
  })
})

describe('An ended split series', () => {
  it('shows the values of the last part with occurrences, not the cancelled ones', () => {
    const ended = part('rec-b', 1600, '2099-01-10', { predecessor_id: 'rec-a', end_date: '2098-03-20', is_active: false, frequency: 'yearly' })
    const finished = part('rec-a', 1500, '2098-01-10', { end_date: '2098-03-20', is_active: false, next_occurrence: '2098-04-10' })
    expect(seriesView(ended, [finished, ended])).toMatchObject({
      id: 'rec-b', is_active: false, amount: 1500, frequency: 'monthly', next_occurrence: '2098-04-10',
    })
  })
})
