// #152: the one notice for a total that left foreign money out. Synthetic data.
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'

import { renderWithProviders } from '@/test/utils'
import { MissingRateNotice } from './missing-rate-notice'

describe('MissingRateNotice', () => {
  it('names the currencies left out', () => {
    renderWithProviders(<MissingRateNotice currencies={['EUR', 'JPY']} />)
    expect(screen.getByTestId('fork-missing-rate-notice').textContent).toContain('EUR, JPY')
  })

  it.each([[[]], [undefined], [null]])('shows nothing without a missing rate (%s)', (currencies) => {
    renderWithProviders(<MissingRateNotice currencies={currencies as string[] | undefined | null} />)
    expect(screen.queryByTestId('fork-missing-rate-notice')).toBeNull()
  })
})
