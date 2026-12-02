// Fork #27 (Q43, Q44, Q46): "Pay off remaining" in a pending parcel's edit dialog. "Synthetic Desk", 5 x 100.00 on
// "Synthetic Card", paid off from 2/5. Synthetic data.
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n, renderWithProviders, t } from '@/test/utils'
import type { Transaction } from '@/types'

const { post } = vi.hoisted(() => ({ post: vi.fn() }))
const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api', () => ({ default: { post }, api: { post } }))
vi.mock('sonner', () => ({ toast }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
const privacy = vi.hoisted(() => ({ on: false }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({
    privacyMode: privacy.on, MASK: '•••••', mask: (value: string) => (privacy.on ? '•••••' : value),
  }),
}))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))

import { PayOffInstallmentsAction } from './pay-off-action'
import { amountOrNull } from './amount'
import type { PayOffPreview } from './types'

const parcel = (over: Partial<Transaction> = {}): Transaction =>
  ({
    id: 'tx-2',
    description: 'Synthetic Desk',
    amount: '100.00',
    currency: 'USD',
    date: '2099-01-15',
    status: 'pending',
    source: 'manual',
    is_paid: false,
    installment_series_id: 'series-1',
    installment_number: 2,
    total_installments: 5,
    ...over,
  }) as unknown as Transaction

const row = (n: number, date: string, status = 'pending') => ({
  id: `tx-${n}`, date, description: 'Synthetic Desk', amount: 100, currency: 'USD', type: 'debit', status,
  account: 'Synthetic Card', parcel: `${n}/5`,
})

const preview = (amount = 400, over: Partial<PayOffPreview> = {}): PayOffPreview => ({
  kind: 'pay_off_installments',
  payment: { ...row(2, '2026-11-30', 'posted'), amount, was: { date: '2099-01-15', amount: 100, status: 'pending' } },
  default_amount: 400,
  removed: [row(3, '2099-02-15'), row(4, '2099-03-15'), row(5, '2099-04-15')],
  kept: [],
  series_after: { parcels: 2, total: 100 + amount, reads: '', numbers: [1, 2] },
  apply_body: { paid_on: '2026-11-30', amount, transaction_ids: ['tx-3', 'tx-4', 'tx-5'] },
  ...over,
})

function renderAction(tx: Transaction, onDone = vi.fn(), isPaid = false) {
  return renderWithProviders(
    <PayOffInstallmentsAction transaction={tx} isPaid={isPaid} onDone={onDone}>
      {(label, open) => (
        <button type="button" aria-label={label} onClick={open}>
          $
        </button>
      )}
    </PayOffInstallmentsAction>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  privacy.on = false
})

describe('where the action shows', () => {
  it('on a pending parcel still to come of a purchase made in Securo', () => {
    renderAction(parcel())
    expect(screen.getByRole('button', { name: 'Pay off remaining' })).toBeInTheDocument()
  })

  it.each([
    ['posted', parcel({ status: 'posted' }), false],
    ['marked paid', parcel(), true],
    ['dated today or earlier (Q46)', parcel({ date: '2020-01-15' }), false],
    ['from a bank', parcel({ source: 'sync' }), false],
    ['not a series', parcel({ installment_series_id: null }), false],
  ])('not on a parcel %s', (_, tx, isPaid) => {
    renderAction(tx, vi.fn(), isPaid)
    expect(screen.queryByRole('button', { name: 'Pay off remaining' })).not.toBeInTheDocument()
  })
})

describe('the pay-off dialog', () => {
  it('previews the default, then applies what the preview lists', async () => {
    post.mockResolvedValueOnce({ data: preview() })
    post.mockResolvedValueOnce({ data: { ...preview(), applied: true } })
    const onDone = vi.fn()
    const { user } = renderAction(parcel(), onDone)
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))

    const dialog = await screen.findByRole('dialog', { name: 'Pay off remaining installments' })
    expect(post).toHaveBeenCalledWith('/transactions/tx-2/pay-off', { preview: true })
    expect(within(dialog).getByText(/Synthetic Desk on Synthetic Card\. Installment 2\/5 is posted with the amount paid; the installments after it that are still to come are removed\./)).toBeInTheDocument()
    expect(await within(dialog).findByLabelText('Amount paid')).toHaveValue('400.00')
    expect(within(dialog).getByTestId('payoff-hint')).toHaveTextContent(
      'Installments 2 to 5 add up to $400.00. Enter less if you got a discount.',
    )
    expect(within(dialog).getByText('Removed')).toBeInTheDocument()
    expect(within(dialog).getByText(/^3\/5 · /)).toBeInTheDocument()
    expect(within(dialog).getByTestId('payoff-after')).toHaveTextContent(
      'After: Synthetic Desk 2/2, 2 charges totaling $500.00. Installment 1 does not change.',
    )

    await user.click(within(dialog).getByRole('button', { name: 'Pay off' }))
    await waitFor(() =>
      expect(post).toHaveBeenLastCalledWith('/transactions/tx-2/pay-off', {
        paid_on: '2026-11-30', amount: '400', transaction_ids: ['tx-3', 'tx-4', 'tx-5'], preview: false,
      }),
    )
    expect(toast.success).toHaveBeenCalledWith('Installments paid off')
    expect(onDone).toHaveBeenCalled()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('asks the preview again for a discount and waits for it before Pay off', async () => {
    post.mockResolvedValueOnce({ data: preview() })
    post.mockResolvedValueOnce({ data: preview(350) })
    const { user } = renderAction(parcel())
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))
    const amount = await screen.findByLabelText('Amount paid')
    await waitFor(() => expect(amount).toHaveValue('400.00'))

    await user.clear(amount)
    expect(screen.getByRole('alert')).toHaveTextContent('Enter an amount greater than zero, with at most two decimals.')
    expect(screen.getByRole('button', { name: 'Pay off' })).toBeDisabled()
    await user.type(amount, '350')
    await waitFor(() =>
      expect(post).toHaveBeenLastCalledWith('/transactions/tx-2/pay-off', { preview: true, amount: '350.00' }),
    )
    expect(post).toHaveBeenCalledTimes(2)
    await waitFor(() =>
      expect(screen.getByTestId('payoff-after')).toHaveTextContent('2 charges totaling $450.00'),
    )
    expect(screen.getByRole('button', { name: 'Pay off' })).toBeEnabled()
  })

  it('shows the server refusal and keeps Pay off off', async () => {
    post.mockRejectedValueOnce({
      response: { status: 400, data: { detail: 'Dated today or earlier, so it may already be on a bill; pay off from 3/5' } },
    })
    const { user } = renderAction(parcel())
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))
    expect(await screen.findByText(/pay off from 3\/5/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Pay off' })).toBeDisabled()
  })

  it('lists a parcel that stays and says when nothing after it is removed', async () => {
    const stays = { ...row(4, '2026-11-20', 'posted'), note: 'Posted, so it stays.', note_code: 'posted' as const }
    post.mockResolvedValueOnce({
      data: preview(100, {
        default_amount: 100,
        removed: [],
        kept: [stays],
        series_after: { parcels: 4, total: 300, reads: '', numbers: [1, 2, 4] },
      }),
    })
    const { user } = renderAction(parcel())
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/No installment after it is still to come\./)).toBeInTheDocument()
    expect(within(dialog).getByText('Stays')).toBeInTheDocument()
    expect(within(dialog).getByText('Posted, so it stays.')).toBeInTheDocument()
    expect(within(dialog).getByTestId('payoff-hint')).toHaveTextContent('Installment 2 is $100.00.')
    expect(within(dialog).queryByText('Removed')).not.toBeInTheDocument()
  })
})

describe('what Pay off sends', () => {
  it('reads a thousands separator as the edit form does', async () => {
    post.mockResolvedValue({ data: preview() })
    const { user } = renderAction(parcel())
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))
    const amount = await screen.findByLabelText('Amount paid')
    await waitFor(() => expect(amount).toHaveValue('400.00'))
    await user.clear(amount)
    await user.type(amount, '1,500')
    await waitFor(() =>
      expect(post).toHaveBeenLastCalledWith('/transactions/tx-2/pay-off', { preview: true, amount: '1500.00' }),
    )
  })

  it.each([
    ['1.500', 'de-DE', '1500.00'],
    ['1.234,56', 'pt-BR', '1234.56'],
    ['1,234.56', 'en-US', '1234.56'],
    ['0.001', 'en-US', null],
    ['0', 'en-US', null],
    ['abc', 'en-US', null],
  ])('reads %s in %s as %s', (text, locale, expected) => {
    expect(amountOrNull(text, locale)).toBe(expected)
  })

  it('stays off while the preview for the typed amount is on its way', async () => {
    let answer: (value: unknown) => void = () => {}
    post.mockResolvedValueOnce({ data: preview() })
    post.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
    const { user } = renderAction(parcel())
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))
    const amount = await screen.findByLabelText('Amount paid')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Pay off' })).toBeEnabled())
    await user.clear(amount)
    await user.type(amount, '350')
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2))
    // The old preview (400.00) is still on screen; Pay off must not send it.
    expect(screen.getByTestId('payoff-after')).toHaveTextContent('totaling $500.00')
    expect(screen.getByRole('button', { name: 'Pay off' })).toBeDisabled()
    answer({ data: preview(350) })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Pay off' })).toBeEnabled())
    expect(screen.getByTestId('payoff-after')).toHaveTextContent('totaling $450.00')
  })

  it('hides every amount in privacy mode until revealed', async () => {
    privacy.on = true
    post.mockResolvedValueOnce({ data: preview() })
    const { user } = renderAction(parcel())
    await user.click(screen.getByRole('button', { name: 'Pay off remaining' }))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByTestId('payoff-after')).toBeInTheDocument())
    expect(within(dialog).getByLabelText('Amount paid')).toHaveValue('•••••')
    expect(dialog.textContent).not.toMatch(/\d{2,}\.\d{2}/)
    await user.click(within(dialog).getByRole('button', { name: t('privacy.show') }))
    expect(within(dialog).getByLabelText('Amount paid')).toHaveValue('400.00')
  })
})

describe('in Brazilian Portuguese', () => {
  it('reads as Quitar parcelas restantes', async () => {
    await i18n.changeLanguage('pt-BR')
    try {
      post.mockResolvedValueOnce({ data: preview() })
      const { user } = renderAction(parcel())
      await user.click(screen.getByRole('button', { name: 'Quitar parcelas restantes' }))
      const dialog = await screen.findByRole('dialog', { name: 'Quitar parcelas restantes' })
      expect(within(dialog).getByText(/Synthetic Desk em Synthetic Card\. A parcela 2\/5 é lançada/)).toBeInTheDocument()
      expect(await within(dialog).findByTestId('payoff-hint')).toHaveTextContent(
        'As parcelas 2 a 5 somam $400.00. Informe menos se teve desconto.',
      )
      expect(within(dialog).getByText('Removidas')).toBeInTheDocument()
      expect(within(dialog).getByTestId('payoff-after')).toHaveTextContent(
        'Depois: Synthetic Desk 2/2, 2 cobranças totalizando $500.00. A parcela 1 não muda.',
      )
      expect(within(dialog).getByLabelText('Valor pago')).toBeInTheDocument()
      expect(within(dialog).getByRole('button', { name: 'Quitar' })).toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})
