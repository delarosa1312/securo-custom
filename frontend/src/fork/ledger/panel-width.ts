// #145: the width of the Transactions context panel. Starts wider on big windows, can be dragged, is remembered
// in this browser (like the column widths) and goes back to the default on a double click.
import { useCallback, useEffect, useState } from 'react'

export const PANEL_WIDTH_KEY = 'securo.transactions.contextPanel.width'
export const PANEL_MIN = 240
export const PANEL_MAX = 640

export function defaultPanelWidth(windowWidth: number): number {
  return windowWidth >= 1700 ? 384 : 288
}

export function clampPanelWidth(width: number): number {
  return Math.max(PANEL_MIN, Math.min(PANEL_MAX, Math.round(width)))
}

function readSaved(): number | null {
  try {
    const n = Number(localStorage.getItem(PANEL_WIDTH_KEY))
    return Number.isFinite(n) && n >= PANEL_MIN && n <= PANEL_MAX ? n : null
  } catch {
    return null
  }
}

export function usePanelWidth() {
  const [saved, setSaved] = useState<number | null>(() => readSaved())
  const [fallback, setFallback] = useState(() => defaultPanelWidth(window.innerWidth))
  useEffect(() => {
    const onResize = () => setFallback(defaultPanelWidth(window.innerWidth))
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  const set = useCallback((width: number | null) => {
    const next = width === null ? null : clampPanelWidth(width)
    setSaved(next)
    try {
      if (next === null) localStorage.removeItem(PANEL_WIDTH_KEY)
      else localStorage.setItem(PANEL_WIDTH_KEY, String(next))
    } catch {
      /* not remembered */
    }
  }, [])
  return { width: saved ?? fallback, set }
}
