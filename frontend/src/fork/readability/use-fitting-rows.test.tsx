import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { useFittingRows } from './use-fitting-rows'

// jsdom has no layout: a box is 100 px tall and each row is 40 px, so two rows fit and three overflow.
const heights = { clientHeight: Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientHeight'), scrollHeight: Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollHeight') }
beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 100 })
  Object.defineProperty(HTMLElement.prototype, 'scrollHeight', { configurable: true, get() { return (this as HTMLElement).children.length * 40 } })
})
afterEach(() => {
  for (const [key, d] of Object.entries(heights)) {
    if (d) Object.defineProperty(HTMLElement.prototype, key, d)
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[key]
  }
})

function Box({ max, enabled = true }: { max: number; enabled?: boolean }) {
  const { ref, limit } = useFittingRows<HTMLDivElement>(max, 'k', enabled)
  return <div ref={ref} data-testid="box">{Array.from({ length: limit }, (_, i) => <p key={i}>row</p>)}</div>
}

describe('useFittingRows', () => {
  it('keeps all rows when they fit', () => {
    render(<Box max={2} />)
    expect(screen.getByTestId('box').children).toHaveLength(2)
  })
  it('drops rows until the box stops overflowing', () => {
    render(<Box max={3} />)
    expect(screen.getByTestId('box').children).toHaveLength(2)
  })
  it('returns the maximum when off', () => {
    render(<Box max={3} enabled={false} />)
    expect(screen.getByTestId('box').children).toHaveLength(3)
  })
})
