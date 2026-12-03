import { useLayoutEffect, useRef, useState } from 'react'

/**
 * How many rows of a short list fit in a scrolling box without being cut: starts at `max` and drops one row at a
 * time while the box overflows, so a bigger Text size or a shorter window shows "+N more" instead of a half row.
 * `resetKey` restarts the search (window height, text size, item count). Off (`enabled` false) it returns `max`.
 */
export function useFittingRows<T extends HTMLElement>(max: number, resetKey: string, enabled = true) {
  const ref = useRef<T>(null)
  const [limit, setLimit] = useState(max)
  const lastKey = useRef(resetKey)
  // A restart that lands on the same limit would not render again, so it bumps this to measure the new content.
  const [restarts, setRestarts] = useState(0)

  useLayoutEffect(() => {
    if (!enabled) return
    if (lastKey.current !== resetKey) {
      lastKey.current = resetKey
      // eslint-disable-next-line react-hooks/set-state-in-effect -- restart of a DOM measurement
      setLimit(max)
      setRestarts((n) => n + 1)
      return
    }
    const el = ref.current
    if (el && limit > 0 && el.scrollHeight > el.clientHeight + 1) setLimit(limit - 1)
  }, [enabled, resetKey, limit, max, restarts])

  return { ref, limit: enabled ? limit : max }
}
