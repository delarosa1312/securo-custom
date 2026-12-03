import { describe, expect, it } from 'vitest'

import { ACCOUNT_COLORS, DEFAULT_ACCOUNT_COLOR, whiteContrast } from './palette'

describe('account palette', () => {
  it('keeps the white icon readable on every offered colour', () => {
    for (const { hex } of [...ACCOUNT_COLORS, { hex: DEFAULT_ACCOUNT_COLOR }]) expect(whiteContrast(hex), hex).toBeGreaterThanOrEqual(4.5)
  })
})
