// Each row's last ten against its line, for the Board's screener — the
// website's rowHistory.js (2026-10-21) on the phone. The mini-bars and the
// L10 / L5 hit rates on every row read from here.
//
// LAZY, FOUR AT A TIME, CACHED FOR THE SESSION. Rows are asked for as the
// board shows them — the page on screen first, then the first 200 rows of the
// list — and no more than four requests run at once, so a 200-row tennis
// board is a steady trickle rather than a burst. What waits is always the
// list on screen: a sport switched away from stops being read. An answer is
// kept for the session (four hours, then quietly re-read on the next ask
// while the old one stays on screen), so paging back or switching sport and
// back is instant and a row is never asked for twice. A failed read is
// retried a minute later instead of being remembered as "no games".
//
// Sources, newest game first:
//   NBA     GET /api/nba/history?player&prop&line&n=10 → games[].value
//   NFL     GET /api/nfl/history?player&prop&line → games[] by season/week, .value
//   tennis  GET /api/history?player_id&tour&prop&surface&line → last10[].value
// A tennis row the backend has not priced carries no player id; the name is
// looked up on the tour, exact match only — never the first search hit, which
// would draw a stranger's games under his name.
//
// HIT = VALUE OVER THE LINE (operator, 2026-10-27), whatever the lean: "L10
// 70%" means seven of his last ten went over, the same count the website
// prints.
import { useEffect, useState } from 'react'
import { api, searchPlayers } from './api'
import { normName, propHasHistory } from './picks'
import type { BoardRow } from './board'

const LIMIT = 4
const CAP = 200
const KEEP_MS = 4 * 60 * 60_000
const RETRY_MS = 60_000
// The backend's own budgets (NBA/NFL history 120 s, tennis 60 s): an answer
// cut off sooner keeps running server-side and is asked for again a minute
// later (review of 94ae927).
const READ_MS = 120_000
const TENNIS_READ_MS = 60_000

// values: newest first; [] = he has no games against it; null = the read failed.
type Entry = { values: number[] | null; at: number }
const cache = new Map<string, Entry>()
const queued = new Map<string, BoardRow>()      // insertion order is the queue
const inflight = new Set<string>()
let running = 0

export const histKey = (r: BoardRow) => (r.sport === 'tennis'
  ? `tennis|${normName(r.player)}|${r.propType}|${r.line}|${r.surface}`
  : `${r.sport}|${normName(r.player)}|${r.propType}|${r.line}`)

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const valuesOf = (games: any[]) => games.map(g => g?.value).filter(isNum).slice(0, 10)

// ── tennis ids ──────────────────────────────────────────────────────────────
type Who = { id: string; tour: 'ATP' | 'WTA' }
const ids = new Map<string, Promise<Who | null>>()

async function findExact(name: string, guess: string): Promise<Who | null> {
  const order: ('ATP' | 'WTA')[] = guess === 'WTA' ? ['WTA', 'ATP'] : ['ATP', 'WTA']
  let failed = false
  for (const t of order) {
    let list: any[] = []
    try { const d = await searchPlayers(name, t); list = Array.isArray(d) ? d : [] } catch { failed = true; continue }
    const hit = list.find(x => normName(x?.name) === normName(name))
    if (hit?.id) return { id: String(hit.id), tour: hit.gender === 'F' ? 'WTA' : hit.gender === 'M' ? 'ATP' : t }
  }
  // A search that could not be read is not the same as "no such player".
  if (failed) throw new Error('player search unavailable')
  return null
}

function tennisPlayer(r: BoardRow): Promise<Who | null> {
  if (r.playerId) return Promise.resolve({ id: r.playerId, tour: r.tour === 'WTA' ? 'WTA' : 'ATP' })
  const k = normName(r.player)
  let p = ids.get(k)
  if (!p) {
    p = findExact(r.player, r.tour).catch(e => { ids.delete(k); throw e })
    ids.set(k, p)
  }
  return p
}

async function fetchValues(r: BoardRow): Promise<number[]> {
  if (r.sport === 'nba') {
    const d = await api.get<any>('/api/nba/history', { player: r.player, prop: r.propType, line: r.line, n: 10 },
                                 undefined, READ_MS)
    if (d?.ready === false) throw new Error('nba history unavailable')
    return valuesOf(Array.isArray(d?.games) ? d.games : [])
  }
  if (r.sport === 'nfl') {
    const d = await api.get<any>('/api/nfl/history', { player: r.player, prop: r.propType, line: r.line },
                                 undefined, READ_MS)
    if (d?.ready === false) throw new Error('nfl history unavailable')
    const games = (Array.isArray(d?.games) ? d.games : []).slice()
      .sort((a: any, b: any) => ((b?.season || 0) - (a?.season || 0)) || ((b?.week || 0) - (a?.week || 0)))
    return valuesOf(games)
  }
  const who = await tennisPlayer(r)
  if (!who) return []
  const d = await api.get<any>('/api/history', { player_id: who.id, tour: who.tour, prop: r.propType,
                                                surface: r.surface || '', line: r.line ?? 0 }, undefined, TENNIS_READ_MS)
  // /api/history answers {} when the matches cannot be read (a Sofascore
  // block): that is a failed read, retried in a minute — not "no log" kept
  // for four hours (review of 94ae927).
  if (!d || d.player_matches == null) throw new Error('tennis history unavailable')
  return valuesOf(Array.isArray(d?.last10) ? d.last10 : [])
}

// ── the queue ───────────────────────────────────────────────────────────────
function fresh(k: string) {
  const e = cache.get(k)
  if (!e) return false
  return Date.now() - e.at < (e.values ? KEEP_MS : RETRY_MS)
}

function pump() {
  while (running < LIMIT && queued.size) {
    const [k, r] = queued.entries().next().value as [string, BoardRow]
    queued.delete(k)
    inflight.add(k)
    running += 1
    fetchValues(r)
      .then(v => { cache.set(k, { values: v, at: Date.now() }) })
      .catch(() => {
        // Keep an older answer on screen through a failed re-read.
        const old = cache.get(k)
        cache.set(k, { values: old?.values ?? null, at: old?.values ? Date.now() - KEEP_MS + RETRY_MS : Date.now() })
      })
      .finally(() => { running -= 1; inflight.delete(k); notify(); pump() })
  }
}

// THE QUEUE IS WHAT IS ON SCREEN. Each call replaces what is waiting with
// these rows, the page first: switching sport or narrowing the list drops
// the rows nobody is looking at any more (reads already running finish and
// are kept). One list asks at a time — the Board's.
function plan(rows: BoardRow[]) {
  const next = new Map<string, BoardRow>()
  let settled = false
  for (const r of rows) {
    if (r.line == null || !r.player) continue
    const k = histKey(r)
    if (next.has(k) || inflight.has(k) || fresh(k)) continue
    // A prop with no game log to read is "no log" at once, without a request.
    if (!propHasHistory(r.sport, r.propType)) { cache.set(k, { values: [], at: Date.now() }); settled = true; continue }
    next.set(k, r)
  }
  queued.clear()
  for (const [k, r] of next) queued.set(k, r)
  if (settled) notify()
  pump()
}

// ── reading it ──────────────────────────────────────────────────────────────
// Answers land a few at a time; screens re-render at most every quarter
// second rather than once per answer.
let version = 0
let timer: ReturnType<typeof setTimeout> | null = null
const subs = new Set<(v: number) => void>()
function notify() {
  if (timer) return
  timer = setTimeout(() => { timer = null; version += 1; subs.forEach(f => f(version)) }, 250)
}

// undefined = not read yet; null = the read failed; [] = no games.
export const historyOf = (r: BoardRow): number[] | null | undefined => cache.get(histKey(r))?.values

// A number that moves whenever an answer lands — a dependency for anything
// sorted or drawn from historyOf.
export function useHistoryVersion() {
  const [v, setV] = useState(version)
  useEffect(() => {
    const f = (n: number) => setV(n)
    subs.add(f)
    return () => { subs.delete(f) }
  }, [])
  return v
}

// Ask for `first` (the page on screen), then the first 200 of `all`. When
// the screen goes (signed out, the preview over) nothing it asked for is
// still waiting to be read.
export function useRequestHistory(all: BoardRow[], first: BoardRow[]) {
  useEffect(() => { plan([...first, ...all.slice(0, CAP)]) }, [all, first])
  useEffect(() => () => { queued.clear() }, [])
}

// How many of his last `n` went OVER the line.
export function hitRate(values: number[] | null | undefined, line: number | null | undefined, n: number) {
  const v = (values || []).slice(0, n)
  if (!v.length || line == null) return null
  const o = v.filter(x => x > line).length
  return { o, n: v.length, pct: Math.round((o / v.length) * 100) }
}
