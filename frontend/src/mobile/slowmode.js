// SLOW MODE FOR PROJECTIONS RUN BY HAND (operator, 2026-10-22): "there needs
// to be a 2 minute slow mode cooldown for website projections being ran
// manually by users not when clicking on the prop card shortcut".
//
// Only the Projections tab's Run button counts. A prop-card shortcut opens the
// same form pre-filled and runs it through the auto-run path, which never
// checks or starts this; the board pricer and the prop page never touch it.
//
// The clock lives in localStorage so a reload or a second tab cannot reset it,
// and the backend enforces the same window on requests marked X-Proj-Manual
// (main.py, _slow_mode_check) — this is the display of that rule, not the rule.
import { useEffect, useState } from 'react'

const KEY = 'baseline_proj_slowmode_until'
export const SLOW_MODE_MS = 120000

export function slowRemaining() {
  try {
    const until = Number(localStorage.getItem(KEY) || 0)
    return Math.max(0, until - Date.now())
  } catch { return 0 }
}

export function slowStart(ms = SLOW_MODE_MS) {
  try { localStorage.setItem(KEY, String(Date.now() + ms)) } catch { /* private mode: the backend still enforces it */ }
}

export function slowClear() {
  try { localStorage.removeItem(KEY) } catch { /* nothing stored */ }
}

// The backend's 429 carries Retry-After; restart the clock from it so a second
// device shows the same wait the server will enforce.
export function slowFromError(e) {
  if (e?.response?.status !== 429) return false
  const s = Number(e.response.headers?.['retry-after'])
  slowStart(Number.isFinite(s) && s > 0 ? s * 1000 : SLOW_MODE_MS)
  return true
}

export const fmtWait = (sec) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`

// Seconds left, re-rendering once a second while the window is open.
export function useSlowMode() {
  const [left, setLeft] = useState(() => Math.ceil(slowRemaining() / 1000))
  useEffect(() => {
    const t = setInterval(() => setLeft(Math.ceil(slowRemaining() / 1000)), 1000)
    return () => clearInterval(t)
  }, [])
  return left
}
