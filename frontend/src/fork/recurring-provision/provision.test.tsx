// Fork #99: the Provision switch in the recurring form, its badge and its edit scope. Synthetic data.
import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '@/lib/i18n'
import { currencies } from '@/lib/api'
import { RecurringForm } from '@/pages/recurring'
import { renderWithProviders, t } from '@/test/utils'
import type { Category, RecurringTransaction } from '@/types'
import { planEdit } from '@/fork/recurring-lifecycle/edit-scope'
import type { LifecycleRecurring } from '@/fork/recurring-lifecycle/edit-scope'
import { ProvisionBadge } from './provision-badge'
import { provisionBlock } from './provision'
import { provisionDescription } from './projected-description'
import { actionsFor } from '@/fork/ledger/actions'
import type { LedgerRow } from '@/fork/ledger/types'

vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-GB',
  useDisplayLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  currencies: { list: vi.fn() },
}))

const accounts = [{ id: 'acc-checking', name: 'Synthetic Checking', currency: 'BRL', is_closed: false }]
const leisure = { id: 'cat-leisure', name: 'Leisure', icon: 'circle', color: '#3B82F6' } as unknown as Category

function allowance(overrides: Partial<RecurringTransaction> = {}): RecurringTransaction {
  return {
    id: 'rec-leisure', user_id: 'user-1', account_id: 'acc-checking', category_id: 'cat-leisure',
    description: 'Leisure allowance', amount: 300, currency: 'BRL', type: 'debit', frequency: 'monthly',
    weekend_adjustment: 'none', business_day: null, count_saturdays: false,
    holiday_calendar: null, grace_days: 0, match_keywords: null, amount_tolerance_percent: 0, day_of_month: 1, start_date: '2026-10-01', end_date: null,
    is_active: true, auto_generate: true, next_occurrence: '2026-12-01', amount_primary: null,
    fx_rate_used: null, is_provision: false,
    ...overrides,
  }
}

function renderForm(seed: RecurringTransaction | null) {
  const onSave = vi.fn()
  const result = renderWithProviders(
    <RecurringForm
      recurring={seed}
      categories={[leisure]}
      categoryGroups={[]}
      currentCategory={seed?.category_id ? leisure : undefined}
      accounts={accounts}
      onSave={onSave}
      onCancel={vi.fn()}
      loading={false}
    />,
  )
  return { ...result, onSave }
}

const provisionBox = () => screen.getByRole('checkbox', { name: new RegExp(t('fork.recurringProvision.switch')) })
const autoGenerateBox = () => screen.queryByRole('switch', { name: new RegExp(t('recurring.autoGenerate')) })

beforeEach(() => {
  vi.mocked(currencies.list).mockResolvedValue([])
})

describe('Provision switch', () => {
  it('turns an expense with a category into a provision and hides automatic generation', async () => {
    const { user, onSave } = renderForm(allowance())
    expect(provisionBox()).not.toBeChecked()
    expect(autoGenerateBox()).toBeInTheDocument()
    await user.click(provisionBox())
    expect(autoGenerateBox()).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0]).toMatchObject({ is_provision: true, category_id: 'cat-leisure', type: 'debit' })
  })

  it('switches a provision back to a plain schedule', async () => {
    const { user, onSave } = renderForm(allowance({ is_provision: true }))
    expect(provisionBox()).toBeChecked()
    expect(autoGenerateBox()).not.toBeInTheDocument()
    await user.click(provisionBox())
    expect(autoGenerateBox()).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0]).toMatchObject({ is_provision: false })
  })

  it('is not offered weekly, and says why', () => {
    renderForm(allowance({ frequency: 'weekly' }))
    expect(provisionBox()).toBeDisabled()
    expect(screen.getByText(t('fork.recurringProvision.blocked.severalAMonth'))).toBeInTheDocument()
  })

  it('needs a category first on a new schedule', () => {
    renderForm(null)
    expect(provisionBox()).toBeDisabled()
    expect(screen.getByText(t('fork.recurringProvision.blocked.noCategory'))).toBeInTheDocument()
  })

  it('is not offered when the schedule is made from a transaction', () => {
    renderWithProviders(
      <RecurringForm
        recurring={null}
        initial={{ description: 'Cinema', amount: 120, currency: 'BRL', type: 'debit', category_id: 'cat-leisure', account_id: 'acc-checking' }}
        categories={[leisure]}
        categoryGroups={[]}
        currentCategory={leisure}
        accounts={accounts}
        onSave={vi.fn()}
        onCancel={vi.fn()}
        loading={false}
      />,
    )
    expect(screen.queryByRole('checkbox', { name: new RegExp(t('fork.recurringProvision.switch')) })).toBeNull()
  })

  it('is not shown for income', () => {
    renderForm(allowance({ type: 'credit' }))
    expect(screen.queryByRole('checkbox', { name: new RegExp(t('fork.recurringProvision.switch')) })).toBeNull()
  })
})

describe('provisionBlock', () => {
  it('names the first reason', () => {
    const ok = { isExpense: true, hasCategory: true, isSplit: false, frequency: 'monthly' }
    expect(provisionBlock(ok)).toBeNull()
    expect(provisionBlock({ ...ok, frequency: 'yearly' })).toBeNull()
    expect(provisionBlock({ ...ok, isExpense: false })).toBe('notExpense')
    expect(provisionBlock({ ...ok, isSplit: true, hasCategory: false })).toBe('split')
    expect(provisionBlock({ ...ok, hasCategory: false })).toBe('noCategory')
    expect(provisionBlock({ ...ok, frequency: 'biweekly' })).toBe('severalAMonth')
    expect(provisionBlock({ ...ok, notSpending: true })).toBe('notSpending')
  })
})

describe('ProvisionBadge', () => {
  it('reads Provision in English and Provisão in Portuguese', async () => {
    const { unmount } = renderWithProviders(<ProvisionBadge />)
    expect(screen.getByText('Provision')).toBeInTheDocument()
    unmount()
    await i18n.changeLanguage('pt-BR')
    renderWithProviders(<ProvisionBadge />)
    expect(screen.getByText('Provisão')).toBeInTheDocument()
    await i18n.changeLanguage('en')
  })
})

describe('edit scope', () => {
  it('switching provision alone saves at once (no "from when?")', () => {
    const rt = { ...allowance(), next_occurrence: '2026-12-01', deleted_at: null } as unknown as LifecycleRecurring
    const plan = planEdit(rt, { ...rt, is_provision: true })
    expect(plan.askScope).toBe(false)
    expect(plan.values).toEqual({ is_provision: true })
  })

  it('travels with a change from a date when another value changes too', () => {
    const rt = { ...allowance(), next_occurrence: '2026-12-01', deleted_at: null } as unknown as LifecycleRecurring
    const plan = planEdit(rt, { ...rt, is_provision: true, amount: 350 })
    expect(plan.askScope).toBe(true)
    expect(plan.values).toEqual({ is_provision: true, amount: 350 })
  })
})

describe('provisionDescription', () => {
  it('says what the month has used, in English and pt-BR, and leaves other rows alone', async () => {
    expect(provisionDescription('Leisure allowance', 120, i18n.t, 'en-US')).toBe('Leisure allowance (Provision, 120.00 used)')
    expect(provisionDescription('Rent', null, i18n.t, 'en-US')).toBe('Rent')
    await i18n.changeLanguage('pt-BR')
    expect(provisionDescription('Lazer', 1234.5, i18n.t, 'pt-BR')).toBe('Lazer (Provisão, 1.234,50 usados)')
    await i18n.changeLanguage('en')
  })
})

describe('ledger actions for a provision row', () => {
  it('offers no record, link or skip: only the series actions', () => {
    const row = { kind: 'occurrence', state: 'projected_recurring', counterpart: null, provision_used: '120.00' } as unknown as LedgerRow
    expect(actionsFor(row, true)).toEqual(['changeFrom', 'end'])
    expect(actionsFor({ ...row, provision_used: null }, true)).toEqual(['record', 'skip', 'changeFrom', 'end'])
  })
})
