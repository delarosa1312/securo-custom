import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { currencies } from '@/lib/api'
import { RecurringForm } from '@/pages/recurring'
import { renderWithProviders, t } from '@/test/utils'
import type { RecurringTransaction } from '@/types'

import { frequencyText } from './interval'

// The form waits for the display locale; the upstream form test mocks it the same way.
vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-US',
  useDisplayLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'USD' } } }),
}))

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  currencies: { list: vi.fn() },
}))

const account = { id: 'acct-1', name: 'Synthetic Checking' }

const licence: RecurringTransaction = {
  id: 'rec-1', user_id: 'user-1', account_id: account.id, category_id: null, description: 'Synthetic Licence',
  amount: 300, currency: 'USD', type: 'debit', frequency: 'yearly', interval: 2, weekend_adjustment: 'none', business_day: null, count_saturdays: false,
    holiday_calendar: null, grace_days: 0, match_keywords: null, amount_tolerance_percent: 0,
  day_of_month: 15, start_date: '2027-03-15', end_date: null, is_active: true, auto_generate: true,
  next_occurrence: '2027-03-15', amount_primary: null, fx_rate_used: null,
}

function renderForm(seed: RecurringTransaction | null) {
  const onSave = vi.fn()
  const result = renderWithProviders(
    <RecurringForm
      recurring={seed}
      categories={[]}
      categoryGroups={[]}
      currentCategory={undefined}
      accounts={[account]}
      onSave={onSave}
      onCancel={vi.fn()}
      loading={false}
    />,
  )
  return { ...result, onSave }
}

beforeEach(() => {
  vi.mocked(currencies.list).mockResolvedValue([])
})

describe('Repeat every (#88)', () => {
  it('saves every period by default', async () => {
    const { user, onSave } = renderForm(null)
    expect(await screen.findByTestId('recurring-interval')).toHaveValue(1)
    await user.type(screen.getByLabelText(t('recurring.description')), 'Synthetic Gym')
    await user.type(screen.getByLabelText(t('recurring.amount')), '40')
    await user.click(screen.getByRole('combobox', { name: t('recurring.account') }))
    await user.click(await screen.findByRole('option', { name: account.name }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0].interval).toBe(1)
  })

  it('shows the saved interval and sends the new one', async () => {
    const { user, onSave } = renderForm(licence)
    const field = await screen.findByLabelText(t('fork.recurringInterval.label'))
    expect(field).toHaveValue(2)
    expect(screen.getByText(t('fork.recurringInterval.unit.year', { count: 2 }))).toBeInTheDocument()
    await user.clear(field)
    await user.type(field, '3')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0].interval).toBe(3)
  })

  it('keeps the value between 1 and 24', async () => {
    const { user } = renderForm(licence)
    const field = await screen.findByTestId('recurring-interval')
    await user.clear(field)
    await user.type(field, '99')
    expect(field).toHaveValue(24)
  })

  it('labels the list with the interval only when it is more than one', () => {
    const tf = t as unknown as Parameters<typeof frequencyText>[0]
    expect(frequencyText(tf, 'yearly', 2, 'Yearly')).toBe('Every 2 years')
    expect(frequencyText(tf, 'monthly', 3, 'Monthly')).toBe('Every 3 months')
    expect(frequencyText(tf, 'yearly', 1, 'Yearly')).toBe('Yearly')
    expect(frequencyText(tf, 'yearly', undefined, 'Yearly')).toBe('Yearly')
    expect(frequencyText(tf, 'yearly', 2, 'yearly', true)).toBe('every 2 years')
    // Upstream's multi-year frequencies multiply by the interval.
    expect(frequencyText(tf, 'biennial', 2, 'Every 2 years')).toBe('Every 4 years')
    expect(frequencyText(tf, 'fourweekly', 1, 'Every 4 weeks')).toBe('Every 4 weeks')
  })
})
