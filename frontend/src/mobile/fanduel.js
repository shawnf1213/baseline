import { useEffect, useState } from 'react'
import { fetchFanduelProps } from '../utils/api'

// ── FANDUEL'S LINE AND PRICES (operator, 2026-11-03) ─────────────────────────
// "the fanduel odds for where props can be fetched need to be shown to end
// users as well." /api/fanduel/props serves FanDuel's line and American prices
// for the props we price (backend src/fanduel_props.py). DISPLAY ONLY: nothing
// here feeds a projection, a grade or a pick, and a line FanDuel does not list
// draws nothing.
//
// One read per sport, shared by every view (the boards, the hit-rate list),
// held 4 minutes; the backend caches its own FanDuel reads ~7 minutes.

const SPORTS = ['nba', 'nfl', 'tennis']
const TTL = 4 * 60 * 1000

// Our prop names, as callers spell them -> FanDuel feed keys. Squashed (lower
// case, no spaces) — the same table as backend fanduel_props._PROP_ALIASES.
const ALIASES = {
  nba: {
    pts: 'pts', points: 'pts',
    reb: 'reb', rebounds: 'reb', rebs: 'reb',
    ast: 'ast', assists: 'ast', asts: 'ast',
    fg3m: 'fg3m', '3-ptmade': 'fg3m', '3-pointersmade': 'fg3m', '3ptmade': 'fg3m',
    threepointersmade: 'fg3m', madethrees: 'fg3m', threes: 'fg3m',
    pra: 'pra', 'pts+rebs+asts': 'pra', 'pts+reb+ast': 'pra', 'points+rebounds+assists': 'pra',
    pr: 'pr', 'pts+rebs': 'pr', 'pts+reb': 'pr', 'points+rebounds': 'pr',
    pa: 'pa', 'pts+asts': 'pa', 'pts+ast': 'pa', 'points+assists': 'pa',
    ra: 'ra', 'rebs+asts': 'ra', 'reb+ast': 'ra', 'rebounds+assists': 'ra',
  },
  nfl: {
    receptions: 'receptions',
    receiving_yards: 'receiving_yards', receivingyards: 'receiving_yards', recyds: 'receiving_yards',
    rush_yards: 'rush_yards', rushyards: 'rush_yards', rushingyards: 'rush_yards',
    pass_yards: 'pass_yards', passyards: 'pass_yards', passingyards: 'pass_yards',
  },
  tennis: {
    totalgames: 'Total Games', gamesplayed: 'Total Games',
    aces: 'Aces',
    doublefaults: 'Double Faults', doublefault: 'Double Faults',
  },
}
export const canonProp = (sport, prop) =>
  ALIASES[sport]?.[String(prop || '').toLowerCase().replace(/\s+/g, '')] || null

// Names compare without accents, periods or suffixes (Jokić / Jokic, Jr.).
export const normName = (s) => String(s || '').normalize('NFD').replace(/\p{M}/gu, '')
  .toLowerCase().replace(/\./g, '').replace(/\b(jr|sr|ii|iii|iv)\b/g, '').replace(/\s+/g, ' ').trim()
const exactKey = (player, prop) => `${normName(player)}|${prop}`
// First initial + surname — "Nic Claxton" / "Nicolas Claxton". Used only when
// exactly one FanDuel player fits, never a surname alone (the wrong Smith).
const looseKey = (player, prop) => {
  const t = normName(player).split(' ').filter(Boolean)
  return t.length < 2 ? null : `${t[0][0]}~${t[t.length - 1]}|${prop}`
}

export function indexFanduel(sport, rows) {
  const exact = new Map()
  const loose = new Map()       // looseKey -> the one exact key, or null when shared
  for (const f of rows || []) {
    if (!f || typeof f.line !== 'number' || !f.player || !f.prop) continue
    const k = exactKey(f.player, f.prop)
    if (!exact.has(k)) exact.set(k, [])
    exact.get(k).push(f)
    const lk = looseKey(f.player, f.prop)
    if (lk) loose.set(lk, loose.has(lk) && loose.get(lk) !== k ? null : k)
  }
  return { sport, exact, loose, n: exact.size }
}

// FanDuel's {line, over, under} for one of our lines, or null.
//   * FanDuel's MAIN line when it has one — its own number even when ours
//     differs (the gap is the point; an alt rung at our number is not
//     "FanDuel's line").
//   * No main line (tennis aces; a bench player FanDuel only ladders): the
//     rung nearest our line, and only within RUNG_MAX of it — "25+ points
//     +1800" beside an 8.5 line is a real price that says nothing about ours.
//     Ties go to a two-sided rung, then the one nearest even money.
// A player with two games takes the one against tonight's opponent, else the
// nearest start. A one-sided rung has no under price.
// The bot's Matchups embed (discord-bot/matchups.py) applies the same rule.
export const RUNG_MAX = 1.0
const pOver = (f) => (f.over_decimal ? 1 / f.over_decimal
  : f.under_decimal ? 1 - 1 / f.under_decimal : 0.5)
export function fanduelFor(idx, { player, prop, line = null, opponent = null, start = null } = {}) {
  if (!idx || !idx.n || !player) return null
  const p = canonProp(idx.sport, prop)
  if (!p) return null
  let list = idx.exact.get(exactKey(player, p))
  if (!list) {
    const k = idx.loose.get(looseKey(player, p))
    list = k ? idx.exact.get(k) : null
  }
  if (!list || !list.length) return null
  if (opponent) {
    const o = normName(opponent)
    const up = String(opponent).trim().toUpperCase()
    const mine = list.filter(f => f.opponent && (normName(f.opponent) === o
      || String(f.opponent).toUpperCase() === up))
    if (mine.length) list = mine
  }
  const events = [...new Set(list.map(f => f.event_id))]
  if (events.length > 1) {
    const t = typeof start === 'number' ? (start > 1e11 ? start / 1000 : start) : Date.parse(start || '') / 1000
    const startOf = (e) => list.find(f => f.event_id === e)?.start_ts ?? Infinity
    const ev = events.slice().sort((a, b) => (Number.isFinite(t)
      ? Math.abs(startOf(a) - t) - Math.abs(startOf(b) - t) : startOf(a) - startOf(b)))[0]
    list = list.filter(f => f.event_id === ev)
  }
  const has = typeof line === 'number'
  const dist = (f) => (has ? Math.abs(f.line - line) : 0)
  let pool = list.filter(f => f.market === 'main')
  if (!pool.length) {
    if (!has) return null            // a rung means nothing without our number
    pool = list.filter(f => dist(f) <= RUNG_MAX + 1e-9)
    if (!pool.length) return null
  }
  const even = (f) => Math.abs(pOver(f) - 0.5)
  const best = pool.slice().sort((a, b) => (dist(a) - dist(b))
    || ((a.one_sided ? 1 : 0) - (b.one_sided ? 1 : 0)) || (even(a) - even(b)))[0]
  return { line: best.line, over: best.over_american ?? null,
           under: best.one_sided ? null : (best.under_american ?? null) }
}

// The index for a sport, or null until (and unless) FanDuel answers. A member
// route: for anyone it refuses, or when FanDuel is unreachable, this stays null
// and the views draw exactly what they drew before.
const cache = new Map()         // sport -> {at, idx}
const inflight = new Map()      // sport -> Promise<idx>
const fresh = (s) => {
  const hit = cache.get(s)
  return hit && Date.now() - hit.at < TTL ? hit.idx : null
}
function load(s) {
  if (!inflight.has(s)) {
    inflight.set(s, fetchFanduelProps(s)
      .then(d => {
        const idx = indexFanduel(s, d?.rows)
        if (d?.available) cache.set(s, { at: Date.now(), idx })
        return idx
      })
      .finally(() => inflight.delete(s)))
  }
  return inflight.get(s)
}

export function useFanduel(sport, enabled = true) {
  const s = String(sport || '').toLowerCase()
  const ok = enabled && SPORTS.includes(s)
  const [got, setGot] = useState({})
  useEffect(() => {
    if (!ok || fresh(s)) return undefined
    let live = true
    load(s).then(idx => { if (live) setGot(g => ({ ...g, [s]: idx })) }).catch(() => {})
    return () => { live = false }
  }, [s, ok])
  return ok ? (fresh(s) || got[s] || null) : null
}
