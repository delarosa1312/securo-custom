import { describe, expect, it } from 'vitest'

import type { LedgerFigures } from './types'
import { hiddenResult, visibleResult } from './visible-result'

const figures = (over: Partial<LedgerFigures>): LedgerFigures => ({
  opening: '0', income: '0', expense: '0', transfers_in: '0', transfers_out: '0',
  transfers_internal: '0', other: '0', adjustment: '0', net: '0', closing: '0', ...over,
})

describe('visibleResult', () => {
  it('is the shown income lines minus the shown expense lines', () => {
    const f = figures({ income: '800.00', transfers_in: '10.00', expense: '713.60', transfers_out: '5.00', net: '17564.60' })
    expect(visibleResult(f)).toBe(91.4)
  })
  it('reads expenses as outflows whether stored positive or negative', () => {
    expect(visibleResult(figures({ expense: '-135.40' }))).toBe(-135.4)
    expect(visibleResult(figures({ expense: '135.40' }))).toBe(-135.4)
  })
  it('puts the rest of the net in the hidden part', () => {
    const f = figures({ expense: '135.40', net: '17564.60' })
    expect(hiddenResult(f)).toBe(17700)
    expect(visibleResult(f) + hiddenResult(f)).toBe(17564.6)
  })
})
