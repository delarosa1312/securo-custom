import { describe, expect, it } from 'vitest'
import { clampPanelWidth, defaultPanelWidth, PANEL_MAX, PANEL_MIN } from './panel-width'

describe('context panel width', () => {
  it('is wider on big windows and as before on smaller ones', () => {
    expect(defaultPanelWidth(1280)).toBe(288)
    expect(defaultPanelWidth(1920)).toBe(384)
  })
  it('keeps a dragged width inside the limits', () => {
    expect(clampPanelWidth(10)).toBe(PANEL_MIN)
    expect(clampPanelWidth(5000)).toBe(PANEL_MAX)
    expect(clampPanelWidth(400.4)).toBe(400)
  })
})
