import { useSyncExternalStore, useCallback } from 'react'

// Recent player searches — localStorage, capped, most-recent-first. Entries
// carry a `sport` (tennis when absent, for entries saved before NFL and NBA
// players could be opened) so each sport's tab lists its own.
const KEY = 'baseline_recent_players'
const CAP = 18
let cache = load()
const subs = new Set()

function load() { try { return JSON.parse(localStorage.getItem(KEY) || '[]') } catch { return [] } }
function persist(next) {
  cache = next
  try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* quota */ }
  subs.forEach(f => f())
}
function subscribe(f) { subs.add(f); return () => subs.delete(f) }
function snapshot() { return cache }

export function useRecentPlayers() {
  const list = useSyncExternalStore(subscribe, snapshot, snapshot)
  const push = useCallback((p) => {
    if (!p?.id && !p?.name) return
    const sport = p.sport || 'tennis'
    const id = `${sport}:${String(p.id ?? p.name)}`
    const entry = { id: p.id, name: p.name, sport, ts: Date.now(),
                    currentRank: p.currentRank ?? null, tour: p.tour || 'ATP',
                    team: p.team || '' }
    const next = [entry,
      ...cache.filter(x => `${x.sport || 'tennis'}:${String(x.id ?? x.name)}` !== id)]
      .slice(0, CAP)
    persist(next)
  }, [])
  const clear = useCallback(() => persist([]), [])
  return { list, push, clear }
}
