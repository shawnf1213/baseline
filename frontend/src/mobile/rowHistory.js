import { useEffect, useState } from 'react'
import { fetchNbaLog, fetchNflHistory, fetchHistory } from '../utils/api'
import { projectRow, cachedProjection } from './project'

// ── EACH ROW'S LAST TEN, FOR THE SCREENER ────────────────────────────────────
// The board's mini-charts and L5/L10 hit rates (website revamp, 2026-10-21).
// Fetched lazily for the rows on screen, four at a time, and cached for the
// session, so paging back is instant and a row is never asked for twice.
const cache = new Map()        // key -> values (newest first) | null
const inflight = new Map()
const queue = []
let running = 0
const LIMIT = 4
const subs = new Set()

export const histKey = (r) => `${r.sport}|${r.player}|${r.prop}|${r.line}`

async function fetchValues(r) {
  if (r.sport === 'nba') {
    const d = await fetchNbaLog(r.player, r.prop, r.line, 10)
    return (d?.games || []).map(g => g.value).filter(v => typeof v === 'number').slice(0, 10)
  }
  if (r.sport === 'nfl') {
    const d = await fetchNflHistory(r.player, null, r.prop, r.line)
    return (d?.games || []).slice()
      .sort((a, b) => ((b.season || 0) - (a.season || 0)) || ((b.week || 0) - (a.week || 0)))
      .map(g => g.value).filter(v => typeof v === 'number').slice(0, 10)
  }
  // Tennis: the player's id and the match surface come from the board's own
  // projection (joined, not repeated, when it is already running).
  const raw = r.raw
  const p = cachedProjection(raw) || await projectRow(raw, raw?.tour)
  if (!p?.playerId) return []
  const d = await fetchHistory(p.playerId, p.tour, raw.propType, p.surface || '', r.line || 0)
  return (d?.last10 || []).map(g => g.value).filter(v => typeof v === 'number').slice(0, 10)
}

function pump() {
  while (running < LIMIT && queue.length) {
    const r = queue.shift()
    const k = histKey(r)
    running += 1
    fetchValues(r)
      .then(v => cache.set(k, v || []))
      .catch(() => cache.set(k, []))
      .finally(() => { running -= 1; inflight.delete(k); subs.forEach(f => f()); pump() })
  }
}

function request(r) {
  const k = histKey(r)
  if (cache.has(k) || inflight.has(k)) return
  inflight.set(k, true)
  queue.push(r)
  pump()
}

export function getHistory(r) { return cache.get(histKey(r)) }

// Ask for these rows; re-render as each lands.
export function useRowHistory(rows) {
  const [, tick] = useState(0)
  useEffect(() => {
    const f = () => tick(t => t + 1)
    subs.add(f)
    return () => subs.delete(f)
  }, [])
  useEffect(() => { (rows || []).forEach(request) }, [rows])
  return getHistory
}

export function hitRate(values, line, n) {
  const v = (values || []).slice(0, n)
  if (!v.length || typeof line !== 'number') return null
  const o = v.filter(x => x > line).length
  return { o, n: v.length, pct: Math.round((o / v.length) * 100) }
}
