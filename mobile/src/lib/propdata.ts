// The prop page's reads and the shaping behind them — a port of the website's
// PropPage.jsx adapters (ADAPT), its tennis page, and pickviews.js.
//
// One player, one prop: his recent games against the line (40 NBA games,
// the NFL log, tennis on the match surface and on every surface), his games
// against this opponent, the opponent's defence, the two clubs' meetings, the
// tennis head-to-head, and — for an NBA/NFL prop still to be played — the
// projection behind the number, read for its drivers.
//
// EVERY READ IS MEMOISED FOR A FEW MINUTES, so flipping between a player's
// props, or opening the same prop twice, asks the server once. A read that
// fails is dropped from the memo and asked again next time. No caller's abort
// signal reaches a shared read — one sheet closing must not cancel a request
// another is waiting on — so callers ignore late answers with their own alive
// flag, as the rest of the app does.
//
// HIT RATES COUNT OVER THE LINE, EVERYWHERE (operator, 2026-10-27): a game is
// a hit when its value is above the line, whatever the pick's lean — the
// website's "Over L10 7/10".
//
// NEVER model_inputs OR confidence_breakdown. /api/nba/project returns the
// breakdown; nothing here or in the prop page's components reads it.
import { api, fetchHistory, fetchNbaH2h, fetchNflH2h, projectNba, projectNfl } from './api'
import { BoardRow, boardLinesFor } from './board'
import { Book, Found, PickRow, etToday, normName, prettyDate, resolvePlayer, resultMeta, samePlayer } from './picks'
import type { SportKey } from './sports'

// A row with no book is a line typed on the Project tab (J1/J6): "Your line".
export const bookName = (b: string | null | undefined) =>
  (b === 'underdog' ? 'Underdog' : b === 'prizepicks' ? 'PrizePicks' : 'Your line')
export const otherBook = (b: Book): Book => (b === 'underdog' ? 'prizepicks' : 'underdog')

// A row as the prop page reads it. The board's rows carry a position slot
// (empty until the NBA/NFL board tables have one); the projection names it.
export type PropRow = PickRow & { position?: string | null }

// "Full projection →": the Project tab's route params — sport, player, team,
// prop, line; tennis adds the two ids, tour, surface and court.
export type ProjectHandoff = Record<string, string>

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const str = (v: unknown) => (v == null ? '' : String(v))

// ── THE MEMO ────────────────────────────────────────────────────────────────
const MIN = 60_000
const memo = new Map<string, { at: number; p: Promise<any> }>()
const keyOf = (...parts: unknown[]) => parts.map(str).join('|')

function once<T>(key: string, ttlMs: number, run: () => Promise<T>): Promise<T> {
  const hit = memo.get(key)
  if (hit && Date.now() - hit.at < ttlMs) return hit.p as Promise<T>
  if (memo.size > 400) {
    for (const [k, v] of memo) if (Date.now() - v.at > 30 * MIN) memo.delete(k)
  }
  const p = run()
  memo.set(key, { at: Date.now(), p })
  p.catch(() => { if (memo.get(key)?.p === p) memo.delete(key) })
  return p
}

// The history, matchup and meetings reads may wait on a cold game log, so
// they take the same two-minute budget api.ts gives /api/nba/history.
const SLOW = 120_000
// An answer that says the feed is not there is a failure, not "no games" —
// it must not sit in the memo.
const ready = (d: any) => { if (d && d.ready === false) throw new Error('not ready'); return d }

// ── NBA / NFL ───────────────────────────────────────────────────────────────
// His last 40 NBA games (enough for L20 and the season windows), and the NFL
// log at the backend's own limit (40 across three seasons).
export const nbaLog = (player: string, prop: string, line: number | null) =>
  once(keyOf('nba-log', normName(player), prop, line), 10 * MIN, () =>
    api.get<any>('/api/nba/history', { player, prop, line, n: 40 }, undefined, SLOW).then(ready))
export const nflLog = (player: string, prop: string, line: number | null) =>
  once(keyOf('nfl-log', normName(player), prop, line), 10 * MIN, () =>
    api.get<any>('/api/nfl/history', { player, prop, line }, undefined, SLOW).then(ready))

// His games against this opponent — the H2H window.
export const nbaVs = (player: string, opponent: string, prop: string, line: number | null) =>
  once(keyOf('nba-vs', normName(player), opponent, prop, line), 10 * MIN, () =>
    api.get<any>('/api/nba/history', { player, opponent, prop, line }, undefined, SLOW).then(ready))
export const nflVs = (player: string, opponent: string, prop: string, line: number | null) =>
  once(keyOf('nfl-vs', normName(player), opponent, prop, line), 10 * MIN, () =>
    api.get<any>('/api/nfl/history', { player, opponent, prop, line }, undefined, SLOW).then(ready))

// The opponent's defensive picture, by his position when it is known.
export const nbaMatchup = (opponent: string, team: string, position: string) =>
  once(keyOf('nba-mu', opponent, team, position), 10 * MIN, () =>
    api.get<any>('/api/nba/matchup', { opponent, team, position }, undefined, SLOW).then(ready))

// The two clubs' past meetings.
export const clubMeetings = (sport: SportKey, team: string, opponent: string) =>
  once(keyOf('meet', sport, team, opponent), 30 * MIN, () =>
    (sport === 'nfl' ? fetchNflH2h(team, opponent) : fetchNbaH2h(team, opponent)).then(ready))

// The projection behind an NBA/NFL prop: the same /api/{sport}/project the
// Project tab runs, WITHOUT the manual-run header, so slow mode never applies
// (10/22 ruling: manual website runs only) — the backend answers from the
// projection it shares with Discord when the bot already priced this line.
// Only an answer with a number (or a stated skip) is kept.
export type ProjectBody = { player: string; prop: string; line: number | null; team?: string; position?: string }
export function teamProjection(sport: SportKey, body: ProjectBody): Promise<any> {
  return once(keyOf('proj', sport, normName(body.player), body.prop, body.line, body.team), 5 * MIN, async () => {
    const r = sport === 'nfl' ? await projectNfl(body) : await projectNba(body)
    if (!r || typeof r !== 'object' || (num(r.projection) == null && !r.skipped)) throw new Error('no projection')
    return r
  })
}

// ── TENNIS ──────────────────────────────────────────────────────────────────
// A record row carries names, not ids; the lookup is exact-name first and
// never the first search hit (lib/picks resolvePlayer). null = no such player.
// Only a match is kept — the lookup cannot tell "no such name" from a search
// that failed, so a miss is asked again next time.
export const tennisWho = (name: string, tourGuess: string): Promise<Found | null> =>
  once(keyOf('ten-who', normName(name), tourGuess), 30 * MIN, () =>
    resolvePlayer(name, tourGuess).then(w => { if (!w) throw new Error('no match'); return w }))
    .catch(() => null)

// /api/history: the last 20 on `surface` ('' = every surface) with the last
// ten itemised, tallied against `line`. The backend answers {} when it could
// not read the player's matches — asked again next time, not kept as "none".
export const tennisLog = (playerId: string, tour: string, prop: string, surface: string, line: number | null) =>
  once(keyOf('ten-log', playerId, tour, prop, surface, line), 10 * MIN, () =>
    fetchHistory(playerId, tour, prop, surface, line ?? 0).then(d => {
      if (!d || typeof d !== 'object' || d.player_matches == null) throw new Error('no history')
      return d
    }))

// /api/h2h over every surface, as the website asks it. Both players' full
// histories are read the first time, which can outlast one short request —
// the first attempt warms the backend, so a failure is asked once more.
export const tennisH2h = (tour: string, p1: string, p2: string) =>
  once(keyOf('ten-h2h', tour, p1, p2), 30 * MIN, () => {
    const ask = () => api.post<any>('/api/h2h', { tour, player1_id: p1, player2_id: p2, surface: '' })
    return ask().catch(ask)
  })

// Meetings on the match surface. The backend tallies them only when asked for
// one surface, and the website asks for all of them — so count the meetings'
// own surfaces when it did not.
export function h2hOnSurface(h: any, surface: string): { w: number; l: number } | null {
  if (!h || !surface) return null
  if (num(h.surface_matches)) return { w: Number(h.surface_p1_wins || 0), l: Number(h.surface_p2_wins || 0) }
  const on = (Array.isArray(h.matches) ? h.matches : [])
    .filter((m: any) => str(m?.Surface).toLowerCase() === surface.toLowerCase())
  if (!on.length) return null
  const w = on.filter((m: any) => m?.Result === 'W').length
  return { w, l: on.length - w }
}

// ── THE GAMES, ONE SHAPE ────────────────────────────────────────────────────
// What a bar is: its value, two labels under it ("10/21" or "W7", then
// "vs PHI" / "@ PHI" / a surname) and what the touch tooltip says.
export type PropGame = {
  value: number
  label: string
  sub: string
  date: string        // tooltip: "Oct 21" · "2025 W7"
  matchup: string     // tooltip: "LAL vs. UTA" · "KC vs DEN" · "vs Sinner"
  season: string      // NBA "2026-27", NFL "2026"; tennis ''
  wl?: string
  min?: number | null
}

// "2026-10-21" → "10/21"
export const shortDate = (d: unknown) => {
  const [, m, dd] = str(d).slice(0, 10).split('-')
  return m && dd ? `${Number(m)}/${Number(dd)}` : ''
}
const surname = (n: unknown) => str(n).trim().split(/\s+/).pop() || ''
const listOf = (d: any, k = 'games'): any[] => (Array.isArray(d?.[k]) ? d[k] : [])

// NBA, newest first as the backend sends them.
export function nbaGames(d: any): PropGame[] {
  return listOf(d).filter(g => num(g?.value) != null).map(g => ({
    value: Number(g.value), min: num(g.min), wl: str(g.wl),
    date: prettyDate(str(g.game_date).slice(0, 10)), matchup: str(g.matchup), season: str(g.season),
    label: shortDate(g.game_date),
    sub: `${g.home === false ? '@' : 'vs'} ${g.opponent || str(g.matchup).split(/\s+(?:vs\.?|@)\s+/i).pop() || ''}`.trim(),
  }))
}

// NFL, sorted newest first by season and week.
export function nflGames(d: any): PropGame[] {
  return listOf(d).slice()
    .sort((a, b) => ((b?.season || 0) - (a?.season || 0)) || ((b?.week || 0) - (a?.week || 0)))
    .filter(g => num(g?.value) != null)
    .map(g => ({
      value: Number(g.value), season: str(g.season),
      date: `${str(g.season)} W${str(g.week)}`, matchup: `${str(g.team)} vs ${str(g.opponent)}`.trim(),
      label: `W${str(g.week)}`, sub: `vs ${str(g.opponent)}`.trim(),
    }))
}

// Tennis /api/history last10, newest first.
export function tennisGames(d: any): PropGame[] {
  return listOf(d, 'last10').filter(g => num(g?.value) != null).map(g => ({
    value: Number(g.value), season: '',
    date: prettyDate(str(g.date).slice(0, 10)), matchup: `vs ${str(g.opponent)}`.trim(),
    label: shortDate(g.date), sub: surname(g.opponent),
  }))
}

// "2026-27" → "26/27" (NBA); the NFL season prints as itself.
export const seasonLabel = (sport: SportKey, s: string | undefined) =>
  !s ? '' : sport === 'nba' && s.length >= 7 ? `${s.slice(2, 4)}/${s.slice(-2)}` : s

// How many of these went OVER the line.
export type Rate = { o: number; n: number; pct: number }
export function overRate(values: number[], line: number | null | undefined): Rate | null {
  if (typeof line !== 'number' || !values.length) return null
  const o = values.filter(v => v > line).length
  return { o, n: values.length, pct: Math.round((o / values.length) * 100) }
}

export const mean = (a: number[]) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null)

// ── THE ROW AND ITS SLATE ───────────────────────────────────────────────────
// One identity per prop on a slate, whoever built the row.
export const rowId = (r: PickRow) => keyOf(r.sport, normName(r.player), r.propType, r.line, r.book, r.date)

// Still to be played: ungraded, on a slate today or later. Only a live NBA/NFL
// prop is re-projected — a graded or past pick shows the numbers it was
// posted at, not tonight's game.
export const isLive = (r: PickRow) =>
  resultMeta(r.result).tone === 'pending' && (!r.date || r.date >= etToday())

// "vs" or "@": the projection's own home flag when it has one, else the
// published "AWAY @ HOME" matchup.
export function venueMark(team: string | null, matchup: string, home?: unknown): 'vs' | '@' {
  if (home === true) return 'vs'
  if (home === false) return '@'
  const m = str(matchup).match(/^\s*([A-Za-z]{2,4})\s*@\s*([A-Za-z]{2,4})\s*$/)
  return m && team && m[1].toUpperCase() === team.toUpperCase() ? '@' : 'vs'
}

// The player's lines on both books' boards — one per book where both list the
// same number (the five-minute board copy the Board tab already holds).
export async function playerLines(r: PickRow): Promise<BoardRow[]> {
  if (!r.player) return []
  const lines = await boardLinesFor(r.sport, r.player, { perBook: true })
  return lines.map(l => l.row)
}

// The rows on one book that sit on this prop's slate: tennis the same match
// (the same opponent, by the backend pricer's same-player rule); NBA/NFL the
// same slate date, else the first slate he is on.
export function slateRows(rows: BoardRow[], r: PickRow, book: Book): BoardRow[] {
  const his = rows.filter(x => x.book === book && (r.sport === 'tennis' ? samePlayer(x.player, r.player)
                                                                         : normName(x.player) === normName(r.player)))
  if (r.sport === 'tennis') return r.opponent ? his.filter(x => samePlayer(x.opponent, r.opponent)) : his
  const slate = r.date || his.map(x => x.date).filter(Boolean).sort()[0]
  return his.filter(x => x.date === slate)
}

// A row someone else built (an NBA update, a pick) filled in from the board's
// own row for the same prop: what it lacks — the opponent, the start, the ids
// — and never what it carries. The line, lean and numbers it was opened on
// stay its own.
export function fillFrom(r: PickRow, b: BoardRow | null | undefined): PropRow {
  if (!b) return r
  const own = r as PropRow
  return {
    ...r,
    opponent: r.opponent || b.opponent, team: r.team || b.team, matchup: r.matchup || b.matchup,
    startsAt: r.startsAt || b.startsAt, startTs: r.startTs ?? b.startTs, date: r.date || b.date,
    surface: r.surface || b.surface, tournament: r.tournament || b.tournament,
    tour: r.tourInferred && !b.tourInferred ? b.tour : (r.tour || b.tour),
    tourInferred: r.tourInferred && b.tourInferred,
    playerId: r.playerId || b.playerId, opponentId: r.opponentId || b.opponentId,
    line: r.line ?? b.line, lean: r.lean || b.lean, projection: r.projection ?? b.projection,
    edge: r.edge ?? b.edge, confidence: r.confidence ?? b.confidence,
    position: own.position || b.position || null,
  }
}

// ── PICK VIEWS (operator, 2026-10-25) ───────────────────────────────────────
// "Log an event every time a member views a pick (site, app, Discord
// command)." One event when the prop page opens on a prop, at most once per
// prop per ten minutes, so flipping back and forth is one view, not twenty.
// The session rides on the request (lib/api); the backend keys the event on
// it and ignores a visitor without one. Fire-and-forget: a failure is never
// shown.
const SEEN = new Map<string, number>()
const VIEW_WINDOW = 10 * MIN

export function logPickView(sport: SportKey, player: string, prop: string, line: number | null) {
  if (!player || !prop) return
  const k = keyOf(sport, player, prop, line)
  const now = Date.now()
  if (now - (SEEN.get(k) || 0) < VIEW_WINDOW) return
  SEEN.set(k, now)
  api.post('/api/events', {
    events: [{ surface: 'app', kind: 'view_pick', sport, prop: String(prop), player: String(player),
               ref: line == null ? '' : String(line) }],
  }).catch(() => {})
}
