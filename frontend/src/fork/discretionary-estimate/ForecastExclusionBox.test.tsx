import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { renderWithProviders, t } from '@/test/utils'

import { ForecastExclusionBox } from './ForecastExclusionBox'
import { useForecastExclusion } from './use-forecast-exclusion'

const api = vi.hoisted(() => ({ getTransactionExclusion: vi.fn(), setTransactionExclusion: vi.fn() }))
vi.mock('./api', () => api)

function Harness({ id }: { id: string }) {
  const state = useForecastExclusion(id)
  return (
    <>
      <ForecastExclusionBox id="tx" state={state} />
      <button type="button" onClick={state.commit}>save</button>
    </>
  )
}

const box = () => screen.getByRole('checkbox', { name: new RegExp(t('fork.discretionaryEstimate.mark.label')) })

beforeEach(() => {
  vi.clearAllMocks()
  api.setTransactionExclusion.mockResolvedValue(true)
})

describe('Leave out of forecasts (F-003)', () => {
  it('shows the saved mark and saves a change only with the dialog', async () => {
    api.getTransactionExclusion.mockResolvedValue(false)
    const { user } = renderWithProviders(<Harness id="t1" />)
    await waitFor(() => expect(api.getTransactionExclusion).toHaveBeenCalledWith('t1'))
    expect(box()).not.toBeChecked()
    await user.click(box())
    expect(api.setTransactionExclusion).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'save' }))
    expect(api.setTransactionExclusion).toHaveBeenCalledWith('t1', true)
  })

  it('sends nothing when the box is unchanged', async () => {
    api.getTransactionExclusion.mockResolvedValue(true)
    const { user } = renderWithProviders(<Harness id="t1" />)
    await waitFor(() => expect(box()).toBeChecked())
    await user.click(screen.getByRole('button', { name: 'save' }))
    expect(api.setTransactionExclusion).not.toHaveBeenCalled()
  })
})
