// ── PICK VIEWS (operator, 2026-10-25) ────────────────────────────────────────
// "Log an event every time a member views a pick (site, app, Discord
// command)." One event when a prop page opens on a pick, at most once per pick
// per ten minutes so flipping back and forth is one view, not twenty. The
// backend keys the event on the signed-in session and ignores anyone without
// one, so a preview visitor is never logged. Fire-and-forget: a failed post
// is never shown.
import { useEffect } from 'react'
import { api } from '../utils/api'

const SEEN = new Map()
const WINDOW = 10 * 60 * 1000

export function logPickView({ sport, player, prop, line }) {
  if (!player || !prop) return
  const key = [sport, player, prop, line].join('|')
  const now = Date.now()
  if (now - (SEEN.get(key) || 0) < WINDOW) return
  SEEN.set(key, now)
  api.post('/api/events', {
    events: [{ surface: 'site', kind: 'view_pick', sport: sport || '', prop: String(prop),
               player: String(player), ref: line == null ? '' : String(line) }],
  }).catch(() => {})
}

export function usePickView(sport, player, prop, line) {
  useEffect(() => {
    logPickView({ sport, player, prop, line })
  }, [sport, player, prop, line])
}
