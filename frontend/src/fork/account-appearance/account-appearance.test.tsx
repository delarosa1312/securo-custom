// Fork #119: the tile's fallback chain and the form's fields.
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

import { AccountIcon } from '@/components/account-icon'
import { renderWithProviders } from '@/test/utils'
import { AccountAppearanceFields } from './account-appearance-fields'

describe('AccountIcon fallback chain', () => {
  it('shows the bank logo first, then the own icon and colour, then the type default', () => {
    const { container, rerender } = render(
      <AccountIcon account={{ type: 'checking', institution_logo_url: 'https://logo.example/x.png', icon: 'piggy-bank', color: '#0F766E' }} />,
    )
    expect(container.querySelector('img')).not.toBeNull()
    rerender(<AccountIcon account={{ type: 'checking', icon: 'piggy-bank', color: '#0F766E' }} />)
    expect(container.querySelector('img')).toBeNull()
    expect((container.firstChild as HTMLElement).style.backgroundColor).toBe('rgb(15, 118, 110)')
    rerender(<AccountIcon account={{ type: 'checking', icon: null, color: null }} />)
    expect((container.firstChild as HTMLElement).style.backgroundColor).toBe('')
    expect(container.querySelector('svg')).not.toBeNull()
  })

  it('draws an emoji icon and a colour without an icon (the type icon on that colour)', () => {
    const { container, rerender } = render(<AccountIcon account={{ type: 'wallet', icon: '🐷', color: '#BE123C' }} />)
    expect(container).toHaveTextContent('🐷')
    rerender(<AccountIcon account={{ type: 'wallet', icon: null, color: '#BE123C' }} />)
    expect((container.firstChild as HTMLElement).style.backgroundColor).toBe('rgb(190, 18, 60)')
    expect(container.querySelector('svg')).not.toBeNull()
  })
})

describe('AccountAppearanceFields', () => {
  it('picks a named colour (radio, checked state) and can go back to the default', async () => {
    const onChange = vi.fn()
    const { user } = renderWithProviders(
      <AccountAppearanceFields type="checking" value={{ icon: 'wallet', color: '#0F766E' }} onChange={onChange} />,
    )
    expect(screen.getByRole('radio', { name: 'Teal' })).toBeChecked()
    await user.click(screen.getByRole('radio', { name: 'Rose' }))
    expect(onChange).toHaveBeenLastCalledWith({ icon: 'wallet', color: '#BE123C' })
    await user.click(screen.getByRole('button', { name: /Use the default/ }))
    expect(onChange).toHaveBeenLastCalledWith({ icon: null, color: null })
  })

  it('offers no reset while both are unset', () => {
    renderWithProviders(<AccountAppearanceFields type="checking" value={{ icon: null, color: null }} onChange={vi.fn()} />)
    expect(screen.queryByRole('button', { name: /Use the default/ })).toBeNull()
  })
})


describe('own look', () => {
  it('never looks an inherited property up as an icon', async () => {
    const { ownLook } = await import('./own-look')
    expect(ownLook({ type: 'checking', icon: 'constructor', color: null })).toEqual({ icon: 'building-2', color: null })
    expect(ownLook({ type: 'savings', icon: 'toString', color: '#0F766E' })).toEqual({ icon: 'piggy-bank', color: '#0F766E' })
    expect(ownLook({ type: 'checking', icon: 'wallet', color: null })).toEqual({ icon: 'wallet', color: null })
    expect(ownLook({ type: 'checking', icon: null, color: null })).toBeNull()
  })
})
