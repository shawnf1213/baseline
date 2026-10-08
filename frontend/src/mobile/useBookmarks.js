import { useSyncExternalStore, useCallback } from 'react'

// Bookmarks live entirely in localStorage — no auth, no server. Shared across
// every mounted component via useSyncExternalStore so a heart toggled on the
// Board instantly reflects in My Research.
const KEY = 'baseline_bookmarks'
let cache = load()
const subs = new Set()

function load() { try { return JSON.parse(localStorage.getItem(KEY) || '{}') } catch { return {} } }
function persist(next) {
  cache = next
  try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* quota */ }
  subs.forEach(f => f())
}
function subscribe(f) { subs.add(f); return () => subs.delete(f) }
function snapshot() { return cache }

export const propBookmarkId   = (r) => `prop:${r.player}|${r.propType}|${r.line}`
export const playerBookmarkId = (name) => `player:${name}`

// A saved prop from the NFL or NBA board. Those boards are server-priced, so
// the projection is stored WITH the bookmark rather than re-run on the Saved
// tab the way a tennis prop is; `prop` is the backend's key (rush_yards, pts)
// for a projection handoff and `propType` the label the card prints.
export const boardBookmark = (r, sport) => ({
  id: r.key, kind: 'prop', sport,
  player: r.player, opponent: r.opponent || '', team: r.team || '', tour: r.tour,
  propType: r.propType, prop: r._pick?.prop_type, line: r.line,
  lean: (r._pick?.lean || '').toUpperCase() || null,
  projection: r.projection ?? null, edge: r.edge ?? null,
  confidence: r.confidence ?? null,
})

export function useBookmarks() {
  const map = useSyncExternalStore(subscribe, snapshot, snapshot)
  // Takes the saved object, or a bare id string. The NFL and NBA boards passed
  // their row key as a string, and `item.id` on a string is undefined — so the
  // save landed under the key "undefined", the heart never lit, and the Saved
  // tab never listed it. A string now saves under its own id.
  const toggle = useCallback((item) => {
    const id = typeof item === 'string' ? item : item?.id
    if (!id) return
    const n = { ...cache }
    if (n[id]) delete n[id]
    else n[id] = { ...(typeof item === 'string' ? {} : item), id, savedAt: Date.now() }
    persist(n)
  }, [])
  const remove = useCallback((id) => { const n = { ...cache }; delete n[id]; persist(n) }, [])
  const has = useCallback((id) => !!cache[id], [map])
  const list = Object.values(map).sort((a, b) => (b.savedAt || 0) - (a.savedAt || 0))
  return { map, list, toggle, remove, has }
}
