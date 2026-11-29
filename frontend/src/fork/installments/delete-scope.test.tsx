// Fork F-007: deleting a parcel from the account page or the dashboard asks for the scope. Synthetic data.
import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { renderWithProviders, t } from '@/test/utils'
import type { Transaction } from '@/types'

import { InstallmentDeleteScopeDialog } from './delete-scope'
import { useInstallmentDelete } from './use-installment-delete'

const parcel = {
  id: 'tx-4', description: 'Synthetic Laptop', installment_series_id: 'series-1', installment_number: 4,
  total_installments: 10,
} as unknown as Transaction
const plain = { id: 'tx-9', description: 'Synthetic Bistro', installment_series_id: null } as unknown as Transaction

function Harness({ tx, remove }: { tx: Transaction; remove: (id: string, scope: string) => void }) {
  const seriesDelete = useInstallmentDelete(remove, false)
  return (
    <>
      <button onClick={() => seriesDelete.request(tx)}>delete</button>
      <InstallmentDeleteScopeDialog {...seriesDelete.dialogProps} />
    </>
  )
}

describe('installment delete scope', () => {
  it.each([
    ['transactions.installmentScopeThis', 'this'],
    ['transactions.installmentScopeFuture', 'future'],
    ['transactions.installmentScopeAll', 'all'],
  ])('asks for a series parcel and deletes with %s', async (label, scope) => {
    const remove = vi.fn()
    const { user } = renderWithProviders(<Harness tx={parcel} remove={remove} />)
    await user.click(screen.getByText('delete'))
    expect(screen.getByText(t('transactions.installmentScopeTitle'))).toBeInTheDocument()
    expect(remove).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: t(label) }))
    expect(remove).toHaveBeenCalledWith('tx-4', scope)
  })

  it('deletes any other row at once, as before', async () => {
    const remove = vi.fn()
    const { user } = renderWithProviders(<Harness tx={plain} remove={remove} />)
    await user.click(screen.getByText('delete'))
    expect(remove).toHaveBeenCalledWith('tx-9', 'this')
    expect(screen.queryByText(t('transactions.installmentScopeTitle'))).not.toBeInTheDocument()
  })

  it('closes without deleting', async () => {
    const remove = vi.fn()
    const { user } = renderWithProviders(<Harness tx={parcel} remove={remove} />)
    await user.click(screen.getByText('delete'))
    await user.keyboard('{Escape}')
    expect(remove).not.toHaveBeenCalled()
    expect(screen.queryByText(t('transactions.installmentScopeTitle'))).not.toBeInTheDocument()
  })
})
