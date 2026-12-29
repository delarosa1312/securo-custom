// Fork #26 (Q42): the n/N badge and the edit dialog's link open the list of every parcel of one purchase.
// "Synthetic Desk", 5 x 100.00, two posted and three pending. Synthetic data.
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n, renderWithProviders } from '@/test/utils'
import type { Transaction } from '@/types'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('@/lib/api', () => ({ default: { get }, api: { get } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => undefined }))
// Today between parcel 3 (Dec 05) and parcel 4 (Jan 05): one pending parcel is due, two are still to come.
vi.mock('@/lib/date-utils', async (original) => ({
  ...(await original<typeof import('@/lib/date-utils')>()),
  todayInTimezone: () => '2026-12-20',
}))

import { InstallmentBadge } from './installment-badge'
import { InstallmentSeriesLink } from './series-link'

const parcel = (n: number): Transaction =>
  ({
    id: `tx-${n}`,
    description: 'Synthetic Desk',
    amount: '100.00',
    currency: 'USD',
    date: `2026-${String(9 + n).padStart(2, '0')}-05`,
    status: n <= 2 ? 'posted' : 'pending',
    installment_number: n,
    total_installments: 5,
    installment_total_amount: '500.00',
    installment_purchase_date: '2026-10-05',
  }) as unknown as Transaction

const desk = [5, 3, 1, 4, 2].map(parcel) // the API order does not matter: the list sorts by number

beforeEach(() => {
  vi.clearAllMocks()
  get.mockResolvedValue({ data: { items: desk, total: 5 } })
})

describe('the n/N badge', () => {
  it('opens the list of the purchase and not the row it sits on', async () => {
    const onRow = vi.fn()
    const onOpenParcel = vi.fn()
    const { user } = renderWithProviders(
      <div role="row" onClick={onRow}>
        <InstallmentBadge tx={parcel(2)} onOpenParcel={onOpenParcel} />
      </div>,
    )
    await user.click(screen.getByRole('button', { name: '2/5, see all 5 installments of this purchase' }))
    expect(onRow).not.toHaveBeenCalled()

    const dialog = await screen.findByRole('dialog', { name: 'Synthetic Desk: 5 installments' })
    expect(get).toHaveBeenCalledWith('/transactions', {
      params: { installments_of: 'tx-2', limit: 500, sort_by: 'date', sort_dir: 'asc' },
    })
    expect(within(dialog).getByText(/Bought Oct 05, 2026 · \$500\.00 in total/)).toBeInTheDocument()
    const summary = within(dialog).getByTestId('installment-series-summary')
    expect(summary).toHaveTextContent('Posted2 · $200.00')
    expect(summary).toHaveTextContent('Due or overdue1 · $100.00')
    expect(summary).toHaveTextContent('Still to come2 · $200.00')

    const rows = within(within(dialog).getByRole('list', { name: 'Installments' })).getAllByRole('button')
    expect(rows.map((row) => row.textContent?.slice(0, 3))).toEqual(['1/5', '2/5', '3/5', '4/5', '5/5'])
    expect(rows[1]).toHaveAttribute('aria-current', 'true')

    await user.click(rows[3])
    expect(onOpenParcel).toHaveBeenCalledWith(expect.objectContaining({ id: 'tx-4' }))
    expect(onRow).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('lists the parcels without opening them where the page cannot open one', async () => {
    const { user } = renderWithProviders(<InstallmentBadge tx={parcel(1)} />)
    await user.click(screen.getByRole('button', { name: '1/5, see all 5 installments of this purchase' }))
    const list = await screen.findByRole('list', { name: 'Installments' })
    await waitFor(() => expect(within(list).getAllByRole('listitem')).toHaveLength(5))
    expect(within(list).queryByRole('button')).not.toBeInTheDocument()
  })

  it('keeps a right-click or a press in the list away from the row behind it', async () => {
    const onRow = vi.fn()
    const { user } = renderWithProviders(
      <div role="row" onClick={onRow} onContextMenu={onRow} onPointerDown={onRow}>
        <InstallmentBadge tx={parcel(2)} onOpenParcel={vi.fn()} />
      </div>,
    )
    await user.click(screen.getByRole('button', { name: '2/5, see all 5 installments of this purchase' }))
    onRow.mockClear()
    const list = await screen.findByRole('list', { name: 'Installments' })
    await waitFor(() => expect(within(list).getAllByRole('button')).toHaveLength(5))
    await user.pointer({ keys: '[MouseRight]', target: within(list).getAllByRole('button')[4] })
    expect(onRow).not.toHaveBeenCalled()
  })

  it('shows the purchase as the bank reports it when Securo holds only some parcels', async () => {
    const bank = (n: number) => ({ ...parcel(n), id: `bank-${n}`, total_installments: 10, installment_total_amount: 1000, status: 'posted' }) as Transaction
    get.mockResolvedValue({ data: { items: [bank(5), bank(4), bank(6)], total: 3 } })
    const { user } = renderWithProviders(<InstallmentBadge tx={bank(5)} />)
    await user.click(screen.getByRole('button', { name: '5/10, see all 10 installments of this purchase' }))
    const dialog = await screen.findByRole('dialog', { name: 'Synthetic Desk: 10 installments' })
    expect(within(dialog).getByText(/\$1,000\.00 in total/)).toBeInTheDocument()
    expect(within(dialog).getByText('3 of 10 installments recorded in Securo.')).toBeInTheDocument()
  })

  it('does not open a parcel shared from another workspace', async () => {
    get.mockResolvedValue({ data: { items: [{ ...parcel(1), is_shared: true }, parcel(2)], total: 2 } })
    const { user } = renderWithProviders(<InstallmentBadge tx={parcel(2)} onOpenParcel={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: '2/5, see all 5 installments of this purchase' }))
    const list = await screen.findByRole('list', { name: 'Installments' })
    await waitFor(() => expect(within(list).getAllByRole('listitem')).toHaveLength(2))
    expect(within(list).getAllByRole('button')).toHaveLength(1)
  })

  it('shows nothing on a row that is not a parcel', () => {
    const { container } = renderWithProviders(
      <InstallmentBadge tx={{ ...parcel(1), installment_number: null, total_installments: null }} />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})

describe('the edit dialog link', () => {
  it('says where the parcel sits and opens the list', async () => {
    const onOpenParcel = vi.fn()
    const { user } = renderWithProviders(<InstallmentSeriesLink transaction={parcel(3)} onOpenParcel={onOpenParcel} />)
    expect(screen.getByText(/Installment 3 of 5 · \$500\.00 total/)).toBeInTheDocument()
    expect(get).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'See all 5 installments' }))
    const list = await screen.findByRole('list', { name: 'Installments' })
    await waitFor(() => expect(within(list).getAllByRole('button')).toHaveLength(5))
    await user.click(within(list).getAllByRole('button')[0])
    expect(onOpenParcel).toHaveBeenCalledWith(expect.objectContaining({ id: 'tx-1' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('is absent on a new transaction and on a row that is not a parcel', () => {
    const { container, rerender } = renderWithProviders(<InstallmentSeriesLink transaction={null} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<InstallmentSeriesLink transaction={{ ...parcel(1), installment_number: null }} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('in Brazilian Portuguese', () => {
  it('reads as parcelas', async () => {
    await i18n.changeLanguage('pt-BR')
    try {
      const { user } = renderWithProviders(<InstallmentSeriesLink transaction={parcel(3)} />)
      expect(screen.getByText(/Parcela 3 de 5 · \$500\.00 no total/)).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Ver as 5 parcelas' }))
      const dialog = await screen.findByRole('dialog', { name: 'Synthetic Desk: 5 parcelas' })
      expect(within(dialog).getByText(/Comprado em .* · \$500\.00 no total/)).toBeInTheDocument()
      expect(within(dialog).getByRole('list', { name: 'Parcelas' })).toBeInTheDocument()
      // The dialog's own corner button is translated upstream too.
      expect(within(dialog).getAllByRole('button', { name: 'Fechar' })).toHaveLength(2)

      renderWithProviders(<InstallmentBadge tx={parcel(1)} />)
      expect(screen.getByRole('button', { name: '1/5, ver as 5 parcelas desta compra' })).toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})
