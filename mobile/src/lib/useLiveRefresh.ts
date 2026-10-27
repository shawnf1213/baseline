// The published boards, kept current in an open app — the website's
// useLiveRefresh (2026-10-23) on the phone. The bot republishes the NBA board
// every 45 minutes and the tennis board prices through the day, but a screen
// read once keeps that hour's lines into the next morning: an app resumed from
// the background is not reloaded.
//
// So a screen re-reads itself every three minutes while its tab is the one on
// screen and the app is in the foreground, and at once when it comes back —
// to the app or to the tab — after at least thirty seconds away. Nothing runs
// while the tab is hidden or the app is in the background. The caller's
// refresh must be quiet and must keep what is on screen when it fails.
import { useEffect, useRef } from 'react'
import { AppState } from 'react-native'
import { useIsFocused } from 'expo-router'

// Two triggers landing together (a resume and an overdue tick) run once.
const DEBOUNCE_MS = 5_000

export function useLiveRefresh(fn: () => void, { every = 180_000, away = 30_000 } = {}) {
  // The newest callback, without restarting the timer on every render.
  const latest = useRef(fn)
  useEffect(() => { latest.current = fn })
  const focused = useIsFocused()
  const blurredAt = useRef(0)
  const lastRun = useRef(0)

  useEffect(() => {
    const run = () => {
      if (Date.now() - lastRun.current < DEBOUNCE_MS) return
      lastRun.current = Date.now()
      latest.current?.()
    }
    if (!focused) { blurredAt.current = Date.now(); return }
    // Back on this tab after time on another one.
    if (blurredAt.current && Date.now() - blurredAt.current >= away) run()
    blurredAt.current = 0

    let hiddenAt = AppState.currentState === 'active' ? 0 : Date.now()
    const tick = setInterval(() => { if (AppState.currentState === 'active') run() }, every)
    const sub = AppState.addEventListener('change', s => {
      if (s !== 'active') { if (!hiddenAt) hiddenAt = Date.now(); return }
      if (hiddenAt && Date.now() - hiddenAt >= away) run()
      hiddenAt = 0
    })
    return () => { clearInterval(tick); sub.remove() }
  }, [focused, every, away])
}
