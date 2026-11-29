// Fork #53: the in-app new-transaction card shows a row already recorded and asks "Add anyway"; a repeat found only
// at Apply is refused by the server and turns the card into that state. Synthetic data.
import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n, renderWithProviders, t } from '@/test/utils'

const { post } = vi.hoisted(() => ({ post: vi.fn() }))
vi.mock('@/lib/api', () => ({
  default: { post },
  api: { post },
  accounts: {},
  budgets: {},
  categories: {},
  categoryGroups: {},
  goals: {},
  recurring: {},
  rules: {},
  transactions: {},
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDateLocale: () => 'en-GB', useDisplayLocale: () => 'en-US' }))

import { toast } from 'sonner'
import { ProposalCard } from '@/components/agents/proposal-card'

const REFUND = 'Refund Synthetic Appliance 1/4'
const recorded = { id: 'tx-1', date: '2026-11-15', description: REFUND, amount: 75.04, currency: 'USD', status: 'posted' }
const alike = { id: 'tx-2', date: '2026-11-14', description: 'Synthetic store credit', amount: 75.04, currency: 'USD', status: 'posted' }
const proposal = (extra: Record<string, unknown> = {}) => ({
  kind: 'create_transaction',
  proposed: {
    description: REFUND, amount: 75.04, currency: 'USD', type: 'credit', date: '2026-11-15',
    account_id: 'acc-1', account_name: 'Synthetic Card',
  },
  ...extra,
})
const ADD_ANYWAY = 'fork.repeatGuard.addAnyway'
let call = 0

function render(data: Record<string, unknown>) {
  call += 1
  return renderWithProviders(<ProposalCard toolCallId={`call-repeat-${call}`} data={data as never} />)
}

describe('new-transaction card and a repeated transaction', () => {
  beforeEach(() => {
    post.mockReset()
    vi.mocked(toast.error).mockReset()
  })

  it('applies as before when nothing identical is recorded, through the checked create', async () => {
    post.mockResolvedValue({ data: { id: 'new-1' } })
    const { user } = render(proposal({ similar_recorded: [alike] }))
    expect(screen.getByText(t('fork.repeatGuard.similar'))).toBeInTheDocument()
    expect(screen.queryByText(t('fork.repeatGuard.alreadyRecorded'))).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('agents.proposal.apply') }))
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1))
    const [url, body, config] = post.mock.calls[0]
    expect(url).toBe('/transactions/create-checked')
    expect(body).toMatchObject({ description: REFUND, amount: 75.04, type: 'credit', account_id: 'acc-1' })
    expect(config).toEqual({ params: undefined, paramsSerializer: { indexes: null } })
  })

  it('shows the row already recorded and records a second one only on "Add anyway"', async () => {
    post.mockResolvedValue({ data: { id: 'new-2' } })
    const { user } = render(proposal({ already_recorded: [recorded], similar_recorded: [alike] }))
    expect(screen.getByText(t('fork.repeatGuard.alreadyRecorded'))).toBeInTheDocument()
    expect(screen.getByText(`15 Nov 2026 · ${REFUND} · Posted`)).toBeInTheDocument()
    expect(screen.getByText('14 Nov 2026 · Synthetic store credit · Posted')).toBeInTheDocument()
    expect(screen.getByText(t('fork.repeatGuard.addAnywayNote'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('agents.proposal.apply') })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t(ADD_ANYWAY) }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/transactions/create-checked', expect.anything(), { params: { acknowledged: ['tx-1'] }, paramsSerializer: { indexes: null } },
    ))
  })

  it('turns into "Add anyway" when the server finds the repeat only at Apply', async () => {
    post.mockRejectedValueOnce({
      response: { status: 409, data: { detail: { code: 'already_recorded', message: 'Already recorded: ...', already_recorded: [recorded] } } },
    })
    const { user } = render(proposal())
    await user.click(screen.getByRole('button', { name: t('agents.proposal.apply') }))
    expect(await screen.findByRole('button', { name: t(ADD_ANYWAY) })).toBeInTheDocument()
    expect(screen.getByText(`15 Nov 2026 · ${REFUND} · Posted`)).toBeInTheDocument()
    expect(toast.error).not.toHaveBeenCalled()
    post.mockResolvedValueOnce({ data: { id: 'new-3' } })
    await user.click(screen.getByRole('button', { name: t(ADD_ANYWAY) }))
    await waitFor(() => expect(post).toHaveBeenLastCalledWith(
      '/transactions/create-checked', expect.anything(), { params: { acknowledged: ['tx-1'] }, paramsSerializer: { indexes: null } },
    ))
  })

  it('shows any other refusal as before', async () => {
    post.mockRejectedValueOnce({ response: { status: 400, data: { detail: 'Account not found' } } })
    const { user } = render(proposal())
    await user.click(screen.getByRole('button', { name: t('agents.proposal.apply') }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Account not found'))
    expect(screen.queryByRole('button', { name: t(ADD_ANYWAY) })).not.toBeInTheDocument()
  })

  it('reads in Brazilian Portuguese', async () => {
    await i18n.changeLanguage('pt-BR')
    try {
      render(proposal({ already_recorded: [recorded] }))
      expect(screen.getByText('Já registrada')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Adicionar mesmo assim' })).toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('en')
    }
  })
})
