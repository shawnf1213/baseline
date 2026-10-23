import { useEffect, useRef } from 'react'

// ── THE PUBLISHED BOARDS, KEPT CURRENT IN AN OPEN APP (2026-10-23) ───────────
// The bot republishes the NBA website board every 45 minutes, but the app read
// it ONCE, when the page loaded (operator: "nba board ... appears to be stuck
// on an old cache"). An installed PWA is resumed from the background, not
// reloaded, so a phone that opened the app in the evening kept that evening's
// lines — and that evening's slate — into the next morning while the backend
// served a fresh board the whole time.
//
// So a board re-reads itself: on an interval while the page is visible, and at
// once when the app comes back after being away. Nothing runs while hidden.
// The caller's refresh must keep what is on screen when it fails.
export default function useLiveRefresh(fn, { every = 180000, away = 30000 } = {}) {
  // The newest callback, without restarting the timer on every render.
  const latest = useRef(fn)
  useEffect(() => { latest.current = fn })
  useEffect(() => {
    const run = () => { latest.current?.() }
    let hiddenAt = document.visibilityState === 'hidden' ? Date.now() : 0
    const tick = setInterval(() => {
      if (document.visibilityState === 'visible') run()
    }, every)
    const onVis = () => {
      if (document.visibilityState === 'hidden') { hiddenAt = Date.now(); return }
      if (hiddenAt && Date.now() - hiddenAt >= away) run()
      hiddenAt = 0
    }
    // A page restored from the back-forward cache fires no visibilitychange.
    const onShow = (e) => { if (e.persisted) run() }
    document.addEventListener('visibilitychange', onVis)
    window.addEventListener('pageshow', onShow)
    return () => {
      clearInterval(tick)
      document.removeEventListener('visibilitychange', onVis)
      window.removeEventListener('pageshow', onShow)
    }
  }, [every, away])
}
