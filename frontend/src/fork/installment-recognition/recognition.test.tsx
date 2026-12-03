import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'

import { i18n, renderWithProviders, t } from '@/test/utils'

import { RecognizeInstallmentsButton } from './recognize-button'
import type { Candidate, Recognition } from './types'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
const workspace = vi.hoisted(() => ({ canWrite: true }))
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock('@/lib/api', () => ({ default: http }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => workspace }))
vi.mock('sonner', () => ({ toast }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const KEY = 'fork.installmentRecognition'

// The issue's example: "Synthetic Store PARC 03/10" for 45.00 on three statements in a row.
const store: Candidate = {
  account_id: 'card', account: 'Synthetic Card', description: 'Synthetic Store PARC 03/10', type: 'debit', currency: 'USD',
  total_installments: 10, recorded_count: 3, recorded_numbers: [3, 4, 5], numbers: [3, 4, 5], recorded_amount: '135.00', first_number: 3, last_number: 5,
  missing_before_last: [1, 2], remaining_count: 5, parcel_amount: '45.00', remaining_amount: '225.00',
  last_expected: '2025-10-08', estimated_total: '450.00', total_is_estimate: true,
  parcels: [3, 4, 5].map((n, i) => ({
    id: `r${n}`, date: `2025-0${3 + i}-08`, description: `Synthetic Store PARC 0${n}/10`, amount: '45.00',
    status: 'posted', source: 'ofx', installment_number: n, marker: 'description' as const,
  })),
  extends_series_id: null, extends_numbers: [], twin: false,
  duplicates: [], refusal: null, apply_body: { transaction_ids: ['r3', 'r4', 'r5'] }, combine_with: [],
}

const shop: Candidate = {
  ...store, description: 'Synthetic Shop PARC 02/04', total_installments: 4, recorded_count: 1, recorded_numbers: [2], numbers: [2], first_number: 2,
  last_number: 2, missing_before_last: [1], remaining_count: 2, recorded_amount: '45.00', remaining_amount: '90.00',
  estimated_total: '180.00', last_expected: '2027-01-08',
  parcels: [{ ...store.parcels[0], id: 's2', description: 'Synthetic Shop PARC 02/04', installment_number: 2 }],
  duplicates: [{ id: 's2', installment_number: 2, existing_id: 'x2', existing_date: '2025-03-06', existing_description: 'Synthetic Shop' }],
  refusal: 'A parcel here is already in an installment purchase in Securo', apply_body: { transaction_ids: ['s2'] },
}

const preview: Recognition = {
  candidates: [store, shop],
  recognized: [{
    series_id: 'ser1', account: 'Synthetic Card', description: 'Synthetic Gym', currency: 'USD', total_installments: 6,
    installment_total_amount: '360.00', total_is_estimate: true, recorded_count: 2, numbers: [1, 3], can_undo: true, last_number: 3,
    remaining_count: 3, remaining_amount: '180.00', recognized_at: '2026-12-01T10:00:00Z',
  }],
  apply_endpoint: '/api/installments/recognition/apply',
  as_of: '2026-12-02',
}

// The settlement list (#121) is its own request: empty here.
const serve = (value: { data: unknown }) =>
  http.get.mockImplementation((url: string) => Promise.resolve(url === '/installments/settlement' ? { data: [] } : value))

async function open() {
  const view = renderWithProviders(<RecognizeInstallmentsButton />)
  await view.user.click(screen.getByRole('button', { name: t(`${KEY}.open`) }))
  await screen.findByRole('dialog', { name: t(`${KEY}.title`) })
  await screen.findAllByTestId('recognition-candidate')
  return view
}

beforeEach(() => {
  vi.clearAllMocks()
  workspace.canWrite = true
  serve({ data: preview })
  http.post.mockResolvedValue({ data: { series_id: 'new', transaction_ids: [] } })
})

afterEach(async () => {
  await i18n.changeLanguage('en')
})

describe('Recognize installments', () => {
  it('keeps the original count, the parcels still to come and the obligation apart, and writes nothing on open', async () => {
    await open()
    const card = screen.getAllByTestId('recognition-candidate')[0]
    expect(http.get).toHaveBeenCalledWith('/installments/recognition')
    expect(within(card).getByText('10 installments')).toBeInTheDocument()
    expect(within(card).getByText(/3 parcels \(3 to 5\), \$135\.00/)).toBeInTheDocument()
    expect(within(card).getByText('Not in Securo: parcels 1, 2')).toBeInTheDocument()
    expect(within(card).getByTestId('recognition-remaining')).toHaveTextContent('5 parcels after 5/10, $225.00')
    // The last parcel was due before today: say it may be paid and not imported.
    expect(within(card).getByText(/The last parcel was due in Oct 2025/)).toBeInTheDocument()
    expect(within(card).getByText(/\$450\.00, estimated/)).toBeInTheDocument()
    expect(http.post).not.toHaveBeenCalled()
  })

  it('applies one purchase only after a second confirmation, with exactly its rows', async () => {
    const { user } = await open()
    const card = screen.getAllByTestId('recognition-candidate')[0]
    await user.click(within(card).getByRole('button', { name: 'Apply Synthetic Store PARC 03/10' }))
    expect(http.post).not.toHaveBeenCalled()
    const confirm = within(card).getByTestId('recognition-confirm')
    expect(confirm).toHaveTextContent('Mark these 3 rows as installments 3 to 5 of 10?')
    expect(within(confirm).getByRole('button', { name: t(`${KEY}.confirmApply`) })).toHaveFocus()
    await user.click(within(confirm).getByRole('button', { name: t(`${KEY}.confirmApply`) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/installments/recognition/apply', {
      transaction_ids: ['r3', 'r4', 'r5'], estimated_total: '450.00', combine: false,
    }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(t(`${KEY}.applied`)))
    await waitFor(() => expect(http.get.mock.calls.filter(([url]) => url === '/installments/recognition')).toHaveLength(2))
  })

  it('shows a purchase that repeats a parcel already in Securo, with no Apply', async () => {
    await open()
    const card = screen.getAllByTestId('recognition-candidate')[1]
    expect(within(card).getByTestId('recognition-duplicate')).toHaveTextContent('Parcel 2/4 is already in an installment purchase in Securo (Synthetic Shop')
    expect(within(card).queryByRole('button', { name: /^Apply / })).toBeNull()
  })

  it('says the rows changed when the server refuses an apply', async () => {
    http.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: { code: 'changed' } } } })
    http.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: { code: 'duplicate' } } } })
    const { user } = await open()
    for (const expected of ['changed', 'duplicateRefused']) {
      const card = screen.getAllByTestId('recognition-candidate')[0]
      await user.click(within(card).getByRole('button', { name: /^Apply / }))
      await user.click(within(card).getByRole('button', { name: t(`${KEY}.confirmApply`) }))
      await waitFor(() => expect(toast.error).toHaveBeenCalledWith(t(`${KEY}.${expected}`)))
      await user.click(within(card).getByRole('button', { name: t(`${KEY}.cancel`) }))
    }
  })

  it('undoes a recognized series after a second confirmation', async () => {
    const { user } = await open()
    const row = screen.getByTestId('recognized-series')
    expect(row).toHaveTextContent('2 of 6 parcels in Securo, $360.00 total (estimated)')
    expect(within(row).getByTestId('recognized-remaining')).toHaveTextContent('3 parcels after 3/6, $180.00')
    await user.click(within(row).getByRole('button', { name: 'Undo Synthetic Gym' }))
    expect(row).toHaveTextContent('Turn these 2 rows back into plain transactions?')
    await user.click(within(row).getByRole('button', { name: t(`${KEY}.confirmUndoButton`) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/installments/recognition/ser1/undo'))
  })

  it('offers no Undo for a purchase paid off after it was recognized (#86)', async () => {
    serve({ data: { ...preview, recognized: [{ ...preview.recognized[0], can_undo: false }] } })
    await open()
    const row = screen.getByTestId('recognized-series')
    expect(within(row).getByTestId('recognized-not-undoable')).toHaveTextContent(t(`${KEY}.notUndoable`))
    expect(within(row).queryByRole('button', { name: /^Undo / })).toBeNull()
  })

  it('lets a viewer read the list but not apply or undo', async () => {
    workspace.canWrite = false
    await open()
    expect(screen.queryByRole('button', { name: /^Apply / })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Undo / })).toBeNull()
  })

  it('says when a purchase joins one recognized before, lists parcels with gaps, and flags a twin', async () => {
    serve({
      data: {
        ...preview,
        candidates: [{
          ...store, numbers: [6, 8], recorded_count: 5, recorded_numbers: [3, 4, 5, 6, 8], extends_series_id: 'ser0', extends_numbers: [3, 4, 5],
          twin: true, apply_body: { transaction_ids: ['r6', 'r8'] },
        }],
      },
    })
    const { user } = await open()
    const card = screen.getByTestId('recognition-candidate')
    expect(within(card).getByTestId('recognition-joins')).toHaveTextContent('Parcels 6 and 8 continue a purchase recognized before (parcels 3 to 5)')
    expect(within(card).getByText(/5 parcels \(3, 4, 5, 6, and 8\)/)).toBeInTheDocument()
    expect(within(card).getByTestId('recognition-twin')).toBeInTheDocument()
    await user.click(within(card).getByRole('button', { name: /^Apply / }))
    expect(within(card).getByTestId('recognition-confirm')).toHaveTextContent('Add these 2 rows to the recognized purchase as installments 6 and 8 of 10?')
  })

  it('combines two candidates of one purchase only after a second confirmation (#86)', async () => {
    // 1/10 at 110.00 (a fee on the first parcel) and 2..10 at 100.00: listed apart, offered together.
    const first: Candidate = {
      ...store, description: 'Synthetic Bike PARC 01/10', numbers: [1], recorded_numbers: [1], recorded_count: 1,
      first_number: 1, last_number: 1, apply_body: { transaction_ids: ['b1'] },
      combine_with: [{
        description: 'Synthetic Bike PARC 02/10', numbers: [2, 3, 4, 5, 6, 7, 8, 9, 10], others_amount: '900.00',
        recorded_numbers: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], recorded_amount: '1010.00', missing_before_last: [],
        remaining_count: 0, remaining_amount: '0.00', estimated_total: '1010.00', total_is_estimate: false,
        apply_body: { transaction_ids: ['b1', 'b2', 'b3', 'b4', 'b5', 'b6', 'b7', 'b8', 'b9', 'b10'], combine: true },
      }],
    }
    serve({ data: { ...preview, candidates: [first] } })
    http.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: { code: 'not_combinable' } } } })
    const { user } = await open()
    const card = screen.getByTestId('recognition-candidate')
    expect(within(card).getByTestId('recognition-combine')).toHaveTextContent(
      'Parcels 2 to 10 ($900.00 in all) may belong to this purchase')
    const combine = within(card).getByRole('button', { name: 'Combine Synthetic Bike PARC 01/10 with parcels 2 to 10' })
    await user.click(combine)
    expect(http.post).not.toHaveBeenCalled()
    const confirm = within(card).getByTestId('recognition-confirm-combine')
    expect(confirm).toHaveTextContent('Make these rows one purchase: installments 1 to 10 of 10, total $1,010.00?')
    await user.click(within(confirm).getByRole('button', { name: t(`${KEY}.confirmCombineButton`) }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(t(`${KEY}.notCombinable`)))
    await user.click(within(confirm).getByRole('button', { name: t(`${KEY}.confirmCombineButton`) }))
    await waitFor(() => expect(http.post).toHaveBeenLastCalledWith('/installments/recognition/apply', {
      transaction_ids: first.combine_with[0].apply_body.transaction_ids, estimated_total: '1010.00', combine: true,
    }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(t(`${KEY}.combined`)))
  })

  it('says what is never listed when nothing is found', async () => {
    serve({ data: { ...preview, candidates: [], recognized: [] } })
    const view = renderWithProviders(<RecognizeInstallmentsButton />)
    await view.user.click(screen.getByRole('button', { name: t(`${KEY}.open`) }))
    expect(await screen.findByTestId('recognition-empty')).toHaveTextContent(t(`${KEY}.empty`))
  })

  it('reads in Portuguese', async () => {
    await i18n.changeLanguage('pt-BR')
    await open()
    const card = screen.getAllByTestId('recognition-candidate')[0]
    expect(within(card).getByText('Total de parcelas')).toBeInTheDocument()
    expect(within(card).getByText('10 parcelas')).toBeInTheDocument()
    expect(within(card).getByTestId('recognition-remaining')).toHaveTextContent('5 parcelas depois da 5/10')
    expect(within(card).getByText('Depois da última registrada')).toBeInTheDocument()
    expect(within(card).getByText('Não estão no Securo: parcelas 1, 2')).toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Reconhecer parcelas' })).toBeInTheDocument()
    expect(t(`${KEY}.combine`)).toBe('Juntar')
  })

  it('offers the suggested total but applies a purchase total only when the user takes it (#121)', async () => {
    const lump = { ...store, suggested_total: '450.00' }
    serve({ data: { ...preview, candidates: [lump] } })
    const { user } = await open()
    const card = screen.getByTestId('recognition-candidate')
    await user.click(within(card).getByRole('button', { name: 'Apply Synthetic Store PARC 03/10' }))
    await user.click(within(card).getByRole('button', { name: t(`${KEY}.useSuggested`, { amount: '$450.00' }) }))
    await user.click(within(card).getByRole('button', { name: t(`${KEY}.confirmApply`) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/installments/recognition/apply', {
      transaction_ids: ['r3', 'r4', 'r5'], estimated_total: '450.00', combine: false, purchase_total: '450.00',
    }))
  })

  it('combines across accounts only with the flag the offer carries (#121)', async () => {
    const offer = {
      description: 'Synthetic Store PARC 04/10', numbers: [4], others_amount: '45.00', recorded_numbers: [3, 4, 5],
      recorded_amount: '135.00', missing_before_last: [], remaining_count: 5, remaining_amount: '225.00',
      estimated_total: '450.00', total_is_estimate: true, cross_account: true,
      apply_body: { transaction_ids: ['r3', 'r4', 'r5'], combine: true as const, cross_account: true as const },
    }
    serve({ data: { ...preview, candidates: [{ ...store, combine_with: [offer] }] } })
    const { user } = await open()
    const card = screen.getByTestId('recognition-candidate')
    await user.click(within(card).getByRole('button', { name: /Combine Synthetic Store PARC 03\/10 with parcels 4/ }))
    await user.click(within(card).getByRole('button', { name: t(`${KEY}.confirmCombineButton`) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith('/installments/recognition/apply', {
      transaction_ids: ['r3', 'r4', 'r5'], estimated_total: '450.00', combine: true, cross_account: true,
    }))
  })

  it('lists stale pending parcels and cancels them only after a second confirmation (#121)', async () => {
    http.get.mockImplementation((url: string) => Promise.resolve(url === '/installments/settlement'
      ? { data: [{
        series_id: 'ser1', settled: true, settled_at: '2026-12-02T10:00:00Z', known_total: '360.00', paid_amount: '360.00',
        reason: 'settled', cancel_body: { transaction_ids: ['p5', 'p6'] },
        stale: [
          { id: 'p5', installment_number: 5, date: '2027-01-05', amount: '60.00', description: 'Synthetic Gym 5/6' },
          { id: 'p6', installment_number: 6, date: '2027-02-05', amount: '60.00', description: 'Synthetic Gym 6/6' },
        ],
      }] }
      : { data: { ...preview, recognized: [{ ...preview.recognized[0], settled_at: '2026-12-02T10:00:00Z', known_total: '360.00' }] } }))
    const { user } = await open()
    const panel = await screen.findByTestId('stale-parcels')
    expect(screen.getByTestId('series-settled')).toBeInTheDocument()
    await user.click(within(panel).getByRole('button', { name: t(`${KEY}.staleCancel`, { count: 2 }) }))
    expect(http.post).not.toHaveBeenCalled()
    await user.click(within(panel).getByRole('button', { name: t(`${KEY}.staleConfirmButton`) }))
    await waitFor(() => expect(http.post).toHaveBeenCalledWith(
      '/installments/recognition/ser1/cancel-stale', { transaction_ids: ['p5', 'p6'] },
    ))
  })
})
