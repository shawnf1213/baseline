import { useSyncExternalStore, useCallback } from 'react'
import { etDate, etToday, normName, shortProp } from './data'
import { cachedProjection } from './project'

// ── THE SLIP ─────────────────────────────────────────────────────────────────
// The legs a member is putting together from the boards before logging them
// as an entry on the P/L tab (operator, 2026-10-19: "track their P/L based on
// the plays they take"). A DRAFT, so it lives on this device only, the way
// bookmarks do. The logged entry lives on the server (backend src/pl.py),
// and that is the only copy grading or the P/L tab ever reads.
const KEY = 'baseline_slip'
export const MAX_LEGS = 8

const EMPTY = { legs: [], book: 'prizepicks', entryType: 'power', stake: '', mult: null }

function load() {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || 'null')
    return v && Array.isArray(v.legs) ? { ...EMPTY, ...v } : EMPTY
  } catch { return EMPTY }
}
let cache = load()
const subs = new Set()
function persist(next) {
  cache = next
  try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* quota / private */ }
  subs.forEach(f => f())
}
const subscribe = (f) => { subs.add(f); return () => subs.delete(f) }
const snapshot = () => cache

// ONE LEG PER LINE. Not keyed on the book: an entry is placed in one book,
// and the same player, prop and line on both boards is the same bet.
export const legId = (l) =>
  [l.sport, normName(l.player), l.prop_key, l.line, l.slate_date || ''].join('|')

const leanOf = (edge) => (edge > 0 ? 'OVER' : edge < 0 ? 'UNDER' : 'OVER')

// A tennis board row -> a leg. The side is the model's lean, and the member
// can flip it on the slip. prop_key is the board's prop type, which is what
// the priced play that grades the leg was stored under.
export function tennisLeg(r, book) {
  const start = r.startTs || cachedProjection(r)?.start || null
  return {
    sport: 'tennis', book, player: r.player, opponent: r.opponent || '', team: '',
    prop: shortProp(r.propType), prop_key: r.propType,
    line: r.line, side: leanOf(r.edge),
    slate_date: start ? etDate(start * 1000) : etToday(),
    start_ts: start, projection: r.projection ?? null, confidence: r.confidence ?? null,
  }
}

// An NBA or NFL board row -> a leg, from the pick the bot published.
export function teamLeg(r, sport, book) {
  const p = r._pick || {}
  const lean = String(p.lean || '').toUpperCase()
  const t = Date.parse(p.tipoff || p.kickoff || '')
  return {
    sport, book: p.book || book, player: r.player, opponent: p.opponent || '',
    team: p.team || '', prop: r.propType, prop_key: p.prop_type,
    line: r.line, side: lean === 'OVER' || lean === 'UNDER' ? lean : leanOf(r.edge),
    slate_date: p.slate_date || etToday(),
    start_ts: Number.isFinite(t) ? Math.floor(t / 1000) : null,
    projection: r.projection ?? null, confidence: r.confidence ?? null,
  }
}

// ── WHAT AN ENTRY PAYS ───────────────────────────────────────────────────────
// A STARTING POINT ONLY. The books move these, they differ by state, and a
// boost, goblin or demon pays its own number, so the field is the member's
// to correct and the slip says so. Power and Flex are the every-leg-hits
// multiples; a flex that misses a leg goes to review on the P/L tab, where
// the member enters what the app actually paid.
const POWER = { 2: 3, 3: 6, 4: 10, 5: 20, 6: 37.5 }
const FLEX = { 3: 3, 4: 6, 5: 10, 6: 25 }
export const SINGLE_MULT = 1.91           // a -110 straight bet

export function defaultMult(type, n) {
  if (n <= 1 || type === 'single') return SINGLE_MULT
  if (type === 'flex') return FLEX[Math.max(3, Math.min(6, n))]
  return POWER[Math.min(6, n)]
}

// Flex needs three legs, and a single is one.
export function typeFor(type, n) {
  if (n <= 1) return 'single'
  if (type === 'flex' && n < 3) return 'power'
  return type === 'single' ? 'power' : type
}

export function useSlip() {
  const slip = useSyncExternalStore(subscribe, snapshot, snapshot)

  const has = useCallback((leg) => slip.legs.some(l => l.id === legId(leg)), [slip])

  // Add the leg, or take it off if it is already there. 'full' when the slip
  // already holds the most legs an entry can carry. A typed payout goes back
  // to the default whenever the leg count changes, because a 3-pick's
  // multiple is the wrong number for a 4-pick.
  const toggle = useCallback((leg) => {
    const id = legId(leg)
    if (cache.legs.some(l => l.id === id)) {
      persist({ ...cache, mult: null, legs: cache.legs.filter(l => l.id !== id) })
      return 'removed'
    }
    if (cache.legs.length >= MAX_LEGS) return 'full'
    // The first leg sets the book; the slip's own switch changes it after.
    const book = cache.legs.length ? cache.book : (leg.book || cache.book)
    persist({ ...cache, book, mult: null,
              legs: [...cache.legs, { ...leg, id, addedAt: Date.now() }] })
    return 'added'
  }, [])

  const remove = useCallback((id) =>
    persist({ ...cache, mult: null, legs: cache.legs.filter(l => l.id !== id) }), [])

  const patchLeg = useCallback((id, patch) =>
    persist({ ...cache, legs: cache.legs.map(l => (l.id === id ? { ...l, ...patch } : l)) }), [])

  const set = useCallback((patch) => persist({ ...cache, ...patch }), [])

  // After an entry is logged: the legs go, the book and stake stay, because the
  // next entry is usually the same size in the same app.
  const clearLegs = useCallback(() => persist({ ...cache, legs: [], mult: null }), [])

  return { slip, has, toggle, remove, patchLeg, set, clearLegs }
}
