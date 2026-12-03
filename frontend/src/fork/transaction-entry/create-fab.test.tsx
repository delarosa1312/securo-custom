import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { renderWithProviders, t } from '@/test/utils'
import { CreateFab } from './create-fab'
import { CREATE_TRANSACTION_EVENT, requestCreateTransaction } from './create-events'

describe('CreateFab (#116)', () => {
  it('opens an expense from the main button', async () => {
    const onCreate = vi.fn()
    const { user } = renderWithProviders(<CreateFab onCreate={onCreate} />)
    await user.click(screen.getByTestId('create-fab-main'))
    expect(onCreate).toHaveBeenCalledWith('expense')
  })

  it('offers expense, income and transfer from the menu by keyboard, no hover', async () => {
    const onCreate = vi.fn()
    const { user } = renderWithProviders(<CreateFab onCreate={onCreate} />)
    screen.getByTestId('create-fab-menu').focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('menuitem', { name: t('fork.transactionEntry.kind.expense') })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: t('fork.transactionEntry.kind.transfer') })).toBeInTheDocument()
    await user.click(screen.getByRole('menuitem', { name: t('fork.transactionEntry.kind.income') }))
    expect(onCreate).toHaveBeenCalledWith('income')
  })

  it('closes the menu with Escape without creating', async () => {
    const onCreate = vi.fn()
    const { user } = renderWithProviders(<CreateFab onCreate={onCreate} />)
    await user.click(screen.getByTestId('create-fab-menu'))
    await screen.findByRole('menu')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(onCreate).not.toHaveBeenCalled()
  })

  it('the palette request reaches listeners as an event', () => {
    const seen: string[] = []
    const handler = (e: Event) => seen.push((e as CustomEvent<string>).detail)
    window.addEventListener(CREATE_TRANSACTION_EVENT, handler)
    requestCreateTransaction('income')
    window.removeEventListener(CREATE_TRANSACTION_EVENT, handler)
    expect(seen).toEqual(['income'])
  })
})
