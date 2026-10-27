// The live board — every line the books list for the sports we price, with
// Baseline's number beside it.
//
// EVERY SPORT ARRIVES PRICED BY THE BACKEND. Tennis rows are priced on the
// server on a schedule (backend/src/board_pricer) through the same throttled
// path the bot uses; the phone only reads them, and a row the server has not
// reached yet shows as pending. NFL and NBA boards are published already
// priced by the bot's scan, merged with the posted record for the ⭐ and the
// result (NflBoard.jsx / NbaBoard.jsx). Nothing here calls the pricing
// endpoint — the one-request-at-a-time Project tool is the only caller.
import { api, fetchLiveBoard, fetchNbaBoard, fetchNbaRecord, fetchNflBoard, fetchNflRecord } from './api'
import { Book, PROP_TYPES, PickRow, blankRow, etToday, inferTour, normName, propLabel, teamPickRow } from './picks'
import type { SportKey } from './sports'

// pending = the backend has not priced this row yet; started = the match or
// game is under way (tennis: never priced; NFL/NBA: priced before kickoff, no
// longer a live line); nodata = the model could not price it.
export type BoardState = 'done' | 'pending' | 'started' | 'nodata'
// `availability` is the injury-report word the NBA scan priced the player
// with (Out and Doubtful never reach a board, so in practice 'questionable'
// or ''). `position` is read when a board row carries one — the NBA and NFL
// board tables have no such column yet, so today it is always ''.
export type BoardRow = PickRow & { state: BoardState; availability: string; position: string }
// `slates` is every game day on the board, oldest first. `final` = nothing is
// upcoming, so the board is showing the most recent finished slate instead.
export type BoardData = { rows: BoardRow[]; available: boolean; slate: string | null; slates: string[];
                          final: boolean; pricedCount: number }

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const str = (v: unknown) => (v == null ? '' : String(v))

// The last board each (sport, book) loaded, kept for five minutes so a player
// sheet can show the lines on that player without re-fetching the board.
const lastBoards = new Map<string, { at: number; data: BoardData }>()
const BOARD_KEEP_MS = 5 * 60_000

export type PlayerLine = { propType: string; line: number; lean: string; book: Book; row: BoardRow }

// `fresh` re-reads both books instead of using the five-minute copy (a sheet
// opened from a board that has since moved). `perBook` keeps one line per
// book where both list the same prop at the same number; by default the
// second book's copy is dropped.
export async function boardLinesFor(sport: SportKey, name: string,
                                    opts: { fresh?: boolean; perBook?: boolean } = {}): Promise<PlayerLine[]> {
  const out: PlayerLine[] = []
  for (const book of ['prizepicks', 'underdog'] as Book[]) {
    const k = `${sport}|${book}`
    let hit = lastBoards.get(k)
    if (!hit || opts.fresh || Date.now() - hit.at > BOARD_KEEP_MS) {
      try { hit = { at: Date.now(), data: await loadBoard(sport, book) } } catch { continue }
    }
    for (const r of hit.data.rows) {
      if (normName(r.player) !== normName(name) || r.line == null) continue
      if (out.some(o => o.propType === r.propType && o.line === r.line && (!opts.perBook || o.book === book))) continue
      out.push({ propType: r.propType, line: r.line, lean: r.lean, book, row: r })
    }
  }
  return out
}

export async function loadBoard(sport: SportKey, book: Book): Promise<BoardData> {
  const data = await loadBoardRaw(sport, book)
  lastBoards.set(`${sport}|${book}`, { at: Date.now(), data })
  return data
}

async function loadBoardRaw(sport: SportKey, book: Book): Promise<BoardData> {
  if (sport === 'tennis') {
    const d = await fetchLiveBoard(book)
    const date = d?.slate_date || etToday()
    const rows: BoardRow[] = (Array.isArray(d?.rows) ? d.rows : []).map((r: any) => {
      const proj = num(r.projection)
      const line = num(r.line)
      const lean = String(r.lean || '').toUpperCase()
      const pricing = String(r.pricing || 'pending')
      const state: BoardState = pricing === 'priced' && proj != null ? 'done'
        : pricing === 'failed' ? 'nodata' : pricing === 'started' ? 'started' : 'pending'
      return {
        ...blankRow('tennis', book, date),
        key: `board|tennis|${book}|${r.player}|${r.prop_type}|${r.line}`,
        player: String(r.player || ''), opponent: String(r.opponent || ''),
        propType: String(r.prop_type || ''), line,
        lean: lean === 'OVER' || lean === 'UNDER' ? lean : '',
        projection: proj,
        edge: num(r.edge) ?? (proj != null && line != null ? Math.round((proj - line) * 10) / 10 : null),
        confidence: num(r.confidence),
        surface: String(r.surface || r.surface_used || ''), tournament: String(r.tournament || ''),
        tour: r.tour || inferTour(r.tournament || ''), tourInferred: !r.tour,
        startTs: num(r.start_timestamp), startsAt: String(r.starts_at || ''),
        overPrice: num(r.over_price), underPrice: num(r.under_price),
        playerId: r.player_id ? String(r.player_id) : null,
        opponentId: r.opponent_id ? String(r.opponent_id) : null,
        state, availability: '', position: '',
      }
    })
    return { rows, available: d?.available !== false, slate: d?.slate_date || null,
             slates: d?.slate_date ? [String(d.slate_date)] : [], final: false,
             pricedCount: rows.filter(r => r.state === 'done').length }
  }

  // NFL / NBA: the scanned market plus the posted record, merged.
  const [boardRows, recRows] = await Promise.all([
    (sport === 'nfl' ? fetchNflBoard() : fetchNbaBoard()).then(d => (Array.isArray(d?.rows) ? d.rows : [])).catch(() => []),
    (sport === 'nfl' ? fetchNflRecord() : fetchNbaRecord()).then(d => (Array.isArray(d?.picks) ? d.picks : [])).catch(() => []),
  ])
  // EVERY GAME DAY STILL TO COME, AT ONCE (operator, 2026-10-06). The bot now
  // prices every line the books list for the coming week and stores each game
  // day as its own slate, so a Tuesday carries Thursday's, Sunday's and
  // Monday's lines. Only when nothing is upcoming does the board fall back to
  // the most recent slate, marked final.
  const slates = [...new Set<string>(boardRows.map((p: any) => String(p.slate_date || '')).filter(Boolean))].sort()
  const today = etToday()
  const upcoming = slates.filter(s => s >= today)
  const shown = upcoming.length ? upcoming : slates.slice(-1)
  const keep = new Set(shown)
  const posted = new Map<string, any>()
  for (const p of recRows) posted.set(`${p.slate_date}|${p.player}|${p.prop_type}`, p)
  const now = Date.now()
  const rows: BoardRow[] = boardRows
    .filter((p: any) => keep.has(String(p.slate_date || '')) && (!p.book || p.book === book))
    .map((p: any) => {
      const hit = posted.get(`${p.slate_date}|${p.player}|${p.prop_type}`)
      const merged = hit ? { ...p, result: hit.result, result_value: hit.result_value,
                             is_potd: hit.is_potd, is_star: hit.is_star } : p
      const row = teamPickRow(sport, merged, book)
      // Priced before kickoff; once the game is under way it is no longer a
      // line anyone can take, so it sinks and dims rather than vanishing.
      const ko = Date.parse(row.startsAt)
      const state: BoardState = Number.isFinite(ko) && ko <= now ? 'started' : 'done'
      return { ...row, key: `board|${row.key}`, state,
               availability: str(p.availability).toLowerCase(), position: str(p.position) }
    })
    .sort((a: BoardRow, b: BoardRow) => (Number(b.isPotd) - Number(a.isPotd)) || ((b.confidence ?? -1) - (a.confidence ?? -1)))
  return { rows, available: true, slate: shown[0] || null, slates: shown,
           final: !upcoming.length && shown.length > 0, pricedCount: rows.length }
}

// ── ONE CARD PER PLAYER (RETIRED 2026-10-27) ────────────────────────────────
// The board's shape from 10/06 to 10/27; the Board is the screener now (below)
// and nothing renders these. Kept only because the retired PlayerGroupCard
// still compiles against them.
export type BoardSort = 'start' | 'confidence' | 'edge'
export type PlayerGroup = { key: string; player: string; opponent: string; rows: BoardRow[]; best: BoardRow;
                            started: boolean }

const startOf = (r: BoardRow) => (r.startTs != null ? r.startTs * 1000 : (Date.parse(r.startsAt) || Infinity))

function byCall(sort: BoardSort) {
  return (a: BoardRow, b: BoardRow) => {
    const conf = (b.confidence ?? -1) - (a.confidence ?? -1)
    const edge = Math.abs(b.edge ?? 0) - Math.abs(a.edge ?? 0)
    if (sort === 'edge') return edge || conf
    if (sort === 'start') return (startOf(a) - startOf(b)) || conf || edge
    return conf || edge
  }
}

export function groupBoard(rows: BoardRow[], sort: BoardSort): PlayerGroup[] {
  const m = new Map<string, BoardRow[]>()
  for (const r of rows) {
    const k = `${normName(r.player)}|${normName(r.opponent)}|${r.date}`
    const list = m.get(k)
    if (list) list.push(r); else m.set(k, [r])
  }
  const call = byCall(sort)
  const inside = (a: BoardRow, b: BoardRow) => (Number(a.state !== 'done') - Number(b.state !== 'done')) || call(a, b)
  const out: PlayerGroup[] = []
  for (const [key, list] of m) {
    list.sort(inside)
    out.push({ key, player: list[0].player, opponent: list[0].opponent, rows: list, best: list[0],
               started: list.every(r => r.state === 'started') })
  }
  return out.sort((a, b) => (Number(a.started) - Number(b.started)) || call(a.best, b.best))
}

// ── THE SCREENER (operator, 2026-10-27) ─────────────────────────────────────
// The website's Screener.jsx and the phone frame around it (MobileShell,
// MobileChrome, games.js, teamFilters.js): one row per prop, narrowed by prop,
// game, tour and surface, sorted by any column with the ⭐ pinned first. The
// shaping lives here so the Board screen only draws it.

// The short labels the chips and rows print — the website's NBA_PROP_LABEL /
// NFL_PROP_LABEL, in their order. Tennis uses PROP_TYPES' short names.
export const NBA_PROP_SHORT: Record<string, string> = {
  pts: 'Points', reb: 'Rebounds', ast: 'Assists', fg3m: '3PM',
  pra: 'Pts+Reb+Ast', pr: 'Pts+Reb', pa: 'Pts+Ast', ra: 'Reb+Ast',
  nba_fantasy_pts: 'Fantasy',
}
export const NFL_PROP_SHORT: Record<string, string> = {
  pass_yards: 'Pass Yards', rush_yards: 'Rush Yards', receiving_yards: 'Rec Yards', receptions: 'Receptions',
}
export const shortPropLabel = (sport: SportKey, key: string) =>
  (sport === 'nba' ? NBA_PROP_SHORT[key] : sport === 'nfl' ? NFL_PROP_SHORT[key] : null) || propLabel(sport, key)

// The NBA prop tab that shows the status-updates feed in place of the board
// (website teamdata.NBA_UPDATES_KEY).
export const UPDATES_KEY = 'updates'

// The prop tabs, "All props" aside. Tennis lists every prop it prices; NBA
// and NFL the props on this book's rows, in label order, NBA with the
// updates feed first so it is in view without scrolling the row.
export type PropTab = { key: string; label: string }
export function propTabs(sport: SportKey, rows: BoardRow[]): PropTab[] {
  if (sport === 'tennis') return PROP_TYPES.map(p => ({ key: p.key, label: p.short }))
  const labels = sport === 'nba' ? NBA_PROP_SHORT : NFL_PROP_SHORT
  const have = new Set(rows.map(r => r.propType))
  const tabs = Object.keys(labels).filter(k => have.has(k)).map(k => ({ key: k, label: labels[k] }))
  return sport === 'nba' ? [{ key: UPDATES_KEY, label: '🔔 Updates' }, ...tabs] : tabs
}

export const TOURS = ['ATP', 'WTA', 'Challenger'] as const

// When a row starts, in ms; null when nobody said.
export const startMs = (r: BoardRow): number | null =>
  r.startTs != null ? r.startTs * 1000 : (Date.parse(r.startsAt) || null)

// "Tue 7:00 PM" on the slates' clock (Eastern), the website's gameTime.
export function gameTime(ms: number | null | undefined) {
  if (ms == null || !Number.isFinite(ms)) return ''
  try {
    return new Date(ms).toLocaleString('en-US', { weekday: 'short', hour: 'numeric', minute: '2-digit',
                                                   timeZone: 'America/New_York' })
  } catch { return '' }
}

// ── games ───────────────────────────────────────────────────────────────────
// A tennis match is the sorted pair, so both players' rows land on it. An
// NBA/NFL game is the matchup the bot published ("PHI @ NYK"), or the two
// clubs in a fixed order when a row carries none — the website's matchKey and
// gameOf, so a game picked on the strip and in the sheet is the same filter.
export const matchKey = (a: string, b: string) => [normName(a), normName(b)].sort().join('|')
export const gameKeyOf = (r: BoardRow) => r.sport === 'tennis'
  ? (r.player && r.opponent ? matchKey(r.player, r.opponent) : '')
  : (r.matchup || [r.team || '', r.opponent].filter(Boolean).sort().join(' · '))

export type BoardGame = {
  key: string
  label: string        // tennis "A vs B"; NBA/NFL the published matchup
  short: string        // "PHI @ NYK" where the clubs can be read, else the label
  teams: string[]      // NBA/NFL: the two clubs, the visitors first when known
  start: number | null // ms
  slate: string
  players: string[]    // faces for the strip — NBA/NFL best play first
  props: number
}

// Which abbreviation is the visitor. "PHI @ NYK" says so outright; an ESPN
// name ("New York Jets at New England Patriots") is matched to the two clubs
// by its initials, then its first word — the pairing that fits best wins, and
// a tie leaves them in alphabetical order rather than guessing.
function awayHome(label: string, teams: string[]): { teams: string[]; known: boolean } {
  const t = teams.slice(0, 2)
  const sides = label.split(/\s+(?:@|at)\s+/i)
  if (t.length !== 2 || sides.length !== 2) return { teams: t.sort(), known: false }
  const fit = (abbr: string, side: string) => {
    const a = abbr.toUpperCase(), words = side.trim().split(/\s+/)
    const ini = words.map(w => w[0] || '').join('').toUpperCase()
    if (side.trim().toUpperCase() === a || ini === a) return 3
    if (ini.startsWith(a)) return 2
    return a.length >= 3 && (words[0] || '').toUpperCase().startsWith(a) ? 1 : 0
  }
  const asIs = fit(t[0], sides[0]) + fit(t[1], sides[1])
  const swapped = fit(t[1], sides[0]) + fit(t[0], sides[1])
  if (asIs === swapped) return { teams: t.sort(), known: false }
  return { teams: asIs > swapped ? t : [t[1], t[0]], known: true }
}

export function boardGames(sport: SportKey, rows: BoardRow[]): BoardGame[] {
  const m = new Map<string, BoardGame & { best: Map<string, number> }>()
  for (const r of rows) {
    const key = gameKeyOf(r)
    if (!key) continue
    let g = m.get(key)
    if (!g) {
      g = { key, label: sport === 'tennis' ? `${r.player} vs ${r.opponent}` : (r.matchup || key), short: '',
            teams: [], start: startMs(r), slate: r.date, players: [], props: 0, best: new Map() }
      m.set(key, g)
    }
    g.props += 1
    if (g.start == null) g.start = startMs(r)
    if (sport === 'tennis') {
      for (const n of [r.player, r.opponent]) if (!g.best.has(n)) g.best.set(n, 0)
    } else {
      for (const t of [r.team || '', r.opponent]) if (t && !g.teams.includes(t)) g.teams.push(t)
      if ((g.best.get(r.player) ?? -1) < (r.confidence ?? 0)) g.best.set(r.player, r.confidence ?? 0)
    }
  }
  return [...m.values()].map(({ best, ...g }) => {
    const players = sport === 'tennis' ? [...best.keys()]
      : [...best.entries()].sort((a, b) => b[1] - a[1]).map(e => e[0])
    if (sport === 'tennis') return { ...g, players, short: g.label }
    const ah = awayHome(g.label, g.teams)
    const short = ah.teams.length === 2 ? ah.teams.join(ah.known ? ' @ ' : ' · ') : g.label
    return { ...g, players, teams: ah.teams, short }
  }).sort((a, b) => ((a.start ?? Infinity) - (b.start ?? Infinity)) || a.label.localeCompare(b.label))
}

// The strip's games: NBA today's slate, else the next, else the latest (the
// website's nbaSlate); NFL every game day on the board; tennis every match.
export function stripGames(sport: SportKey, rows: BoardRow[]): BoardGame[] {
  if (sport !== 'nba') return boardGames(sport, rows)
  const slates = [...new Set(rows.map(r => r.date).filter(Boolean))].sort()
  const today = etToday()
  const pick = slates.includes(today) ? today : (slates.find(s => s > today) || slates[slates.length - 1])
  return boardGames(sport, rows.filter(r => r.date === pick))
}

// A sport's count on the sport bar: the props over its games for this book.
export const lineCount = (sport: SportKey, rows: BoardRow[] | null | undefined) =>
  rows ? stripGames(sport, rows).reduce((n, g) => n + g.props, 0) : 0

// ── filter ──────────────────────────────────────────────────────────────────
// One shape for every sport: `game` is the match key on tennis and the game
// key on NBA/NFL; tour and surface apply to tennis only.
export type BoardFilters = { prop: string; game: string; tour: string; surface: string }
export const NO_FILTERS: BoardFilters = { prop: 'All', game: 'All', tour: 'All', surface: 'All' }
export const activeFilters = (f: BoardFilters) =>
  (['prop', 'game', 'tour', 'surface'] as const).filter(k => f[k] !== 'All').length

// A tennis row the slate could not place has no tour or surface of its own;
// it stays under every choice, as the website keeps it.
export function filterBoard(sport: SportKey, rows: BoardRow[], f: BoardFilters, query: string): BoardRow[] {
  const q = normName(query)
  return rows.filter(r => {
    if (f.prop !== 'All' && f.prop !== UPDATES_KEY && r.propType !== f.prop) return false
    if (f.game !== 'All' && gameKeyOf(r) !== f.game) return false
    if (sport === 'tennis') {
      const tour = r.tourInferred && !r.tournament ? '' : r.tour
      if (f.tour !== 'All' && tour && tour !== f.tour) return false
      if (f.surface !== 'All' && r.surface && r.surface !== f.surface) return false
    }
    if (q && !(normName(r.player).includes(q) || normName(r.opponent).includes(q)
               || normName(r.team || '').includes(q) || normName(shortPropLabel(sport, r.propType)).includes(q)
               || normName(propLabel(sport, r.propType)).includes(q))) return false
    return true
  })
}

// ── sort ────────────────────────────────────────────────────────────────────
// The screener's columns: confidence, the size of the edge, the L10 hit rate
// and the start. A game under way sinks below the live lines; among those the
// ⭐ is pinned first; a row with nothing to sort on goes last either way.
export type SortKey = 'confidence' | 'edge' | 'l10' | 'time'
export type BoardSortState = { key: SortKey; dir: 1 | -1 }
export const DEFAULT_SORT: BoardSortState = { key: 'confidence', dir: -1 }

export function sortBoard(rows: BoardRow[], sort: BoardSortState, l10: (r: BoardRow) => number | null): BoardRow[] {
  const val = (r: BoardRow): number | null =>
    sort.key === 'confidence' ? r.confidence
      : sort.key === 'edge' ? (r.edge == null ? null : Math.abs(r.edge))
      : sort.key === 'time' ? startMs(r)
      : l10(r)
  const rank = rows.map(r => ({ r, v: val(r), t: startMs(r) }))
  rank.sort((a, b) => {
    const started = Number(a.r.state === 'started') - Number(b.r.state === 'started')
    if (started) return started
    const star = Number(b.r.isPotd === true) - Number(a.r.isPotd === true)
    if (star) return star
    if (a.v == null || b.v == null) { if (a.v != null) return -1; if (b.v != null) return 1 }
    else if (a.v !== b.v) return (a.v - b.v) * sort.dir
    return ((b.r.confidence ?? -1) - (a.r.confidence ?? -1)) || ((a.t ?? Infinity) - (b.t ?? Infinity)) || 0
  })
  return rank.map(x => x.r)
}

// ── NBA STATUS UPDATES (operator, 2026-10-21) ───────────────────────────────
// GET /api/nba/updates — the injury-report changes that touched a posted play
// and what the re-run did, the same dicts the admin card draws
// (nba/tracker.py build_update / lineup_update). Newest first.
export type UpdateChange = { name?: string; why?: string; old?: string; new?: string; detail?: string }
export type UpdateRerun = { skipped?: boolean; reason?: string; projection_old?: number | null;
                            projection?: number | null; lean_old?: string; lean?: string; flipped?: boolean;
                            minutes_old?: number | null; minutes?: number | null; confidence?: number | null }
export type UpdatePlay = { player: string; team?: string; prop: string; label?: string; line: number | null;
                           lean?: string; books?: string[]; changes?: UpdateChange[]; lineup?: string;
                           rerun?: UpdateRerun | null }
export type NbaUpdate = { id?: number; kind: string; slate: string; seen_at: string; plays: UpdatePlay[] }

export async function fetchNbaUpdates(days = 3): Promise<NbaUpdate[]> {
  const d = await api.get<any>('/api/nba/updates', { days })
  return (Array.isArray(d?.updates) ? d.updates : []).filter((u: any) => Array.isArray(u?.plays))
}

// An update's play as the row the prop page opens: the board's own row when
// this book still lists that prop at that line; otherwise the update's own
// play (its line, and the re-run's number when there is one), placed in its
// game from the player's other board rows when he still has any.
export function updateRow(pl: UpdatePlay, slate: string, rows: BoardRow[], book: Book): PickRow {
  const his = rows.filter(r => normName(r.player) === normName(pl.player))
  const same = his.find(r => r.propType === pl.prop && r.line === pl.line)
  if (same) return same
  const ctx = his.find(r => r.propType === pl.prop) || his[0]
  const rr = pl.rerun && !pl.rerun.skipped ? pl.rerun : null
  const on: Book = (pl.books || []).includes(book) ? book : pl.books?.[0] === 'underdog' ? 'underdog' : 'prizepicks'
  return teamPickRow('nba', { player: pl.player, team: pl.team || ctx?.team, opponent: ctx?.opponent,
                              matchup: ctx?.matchup, tipoff: ctx?.startsAt, prop_type: pl.prop, line: pl.line,
                              lean: rr?.lean || pl.lean, slate_date: slate, book: on,
                              model_projection: rr?.projection ?? null, confidence: rr?.confidence ?? null }, on)
}
