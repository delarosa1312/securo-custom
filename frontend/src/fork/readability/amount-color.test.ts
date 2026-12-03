import { describe, expect, it } from 'vitest'
import { amountClass, AMOUNT_NEGATIVE_CLASS, AMOUNT_POSITIVE_CLASS } from './amount-color'

describe('amountClass', () => {
  it('colours positive green and negative red', () => {
    expect(amountClass(10)).toBe(AMOUNT_POSITIVE_CLASS)
    expect(amountClass('-0.01')).toBe(AMOUNT_NEGATIVE_CLASS)
  })
  it('leaves zero and non-numbers neutral', () => {
    expect(amountClass(0)).toBe('')
    expect(amountClass(null)).toBe('')
    expect(amountClass('abc', { neutral: 'text-foreground' })).toBe('text-foreground')
  })
  it('flips for money owed', () => {
    expect(amountClass(50, { owed: true })).toBe(AMOUNT_NEGATIVE_CLASS)
    expect(amountClass(-50, { owed: true })).toBe(AMOUNT_POSITIVE_CLASS)
  })
})
