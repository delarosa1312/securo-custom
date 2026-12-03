import { describe, expect, it } from 'vitest'
import { applyTextSize, readTextSize, TEXT_SIZE_PERCENT } from './text-size'

describe('text size', () => {
  it('defaults to large when nothing or something unknown is saved', () => {
    expect(readTextSize(undefined)).toBe('large')
    expect(readTextSize({ text_size: 'huge' })).toBe('large')
  })
  it('reads a saved size', () => {
    expect(readTextSize({ text_size: 'normal' })).toBe('normal')
    expect(readTextSize({ text_size: 'larger' })).toBe('larger')
  })
  it('sets the root font size', () => {
    applyTextSize('larger')
    expect(document.documentElement.style.fontSize).toBe(`${TEXT_SIZE_PERCENT.larger}%`)
    applyTextSize('normal')
    expect(document.documentElement.style.fontSize).toBe('100%')
  })
})
