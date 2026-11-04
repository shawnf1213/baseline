// Shared shaping for the TEAM sports — NFL and NBA — on the website: the prop
// labels, the live board's upcoming slates, the players on it, and the pick
// log in the same day-grouped shape tennis's derivePicks produces.
//
// Tennis is the format every other sport follows (operator, 2026-10-12: "there
// should be no guessing when new sport modules are added"). The Players, Picks
// and Search tabs were tennis-only because each of their helpers was written
// against tennis payloads; these are the NFL/NBA equivalents, kept in one file
// so a third sport adds a case here rather than a fork in every tab.
import { etToday } from './data'

export const SPORT_TABS = [
  { key: 'tennis', label: '🎾 Tennis' },
  { key: 'nfl', label: '🏈 NFL' },
  { key: 'nba', label: '🏀 NBA' },
]

export const NFL_PROP_LABEL = {
  pass_yards: 'Pass Yards',
  rush_yards: 'Rush Yards',
  receiving_yards: 'Rec Yards',
  receptions: 'Receptions',
}

export const NBA_PROP_LABEL = {
  pts: 'Points', reb: 'Rebounds', ast: 'Assists', fg3m: '3PM',
  pra: 'Pts+Reb+Ast', pr: 'Pts+Reb', pa: 'Pts+Ast', ra: 'Reb+Ast',
  nba_fantasy_pts: 'Fantasy',
}

// The NBA prop-tab key that opens the status-updates feed instead of the
// board (NbaUpdates.jsx, operator 2026-10-21) — a sub-tab of NBA.
export const NBA_UPDATES_KEY = 'updates'

// The prop-tab key that opens the hit-rate list ("Props Today", HitRates.jsx,
// operator 2026-11-03) in the board's place — on every sport.
export const HITRATE_KEY = 'hitrates'
// HIDDEN until the operator ships it: the 11/04 release put FanDuel's lines
// live and nothing else ("only live at this time"). true shows the tab.
export const HITRATES_ON = false

export const propLabelFor = (sport, key) =>
  (sport === 'nfl' ? NFL_PROP_LABEL : sport === 'nba' ? NBA_PROP_LABEL : {})[key] || key

// The game-log column that settles each prop — nfl/recap.py::RESULT_COL and
// nba/recap.py::RESULT_COL, the same fields the resolver grades on.
export const NFL_STAT = {
  pass_yards: 'passing_yards', rush_yards: 'rushing_yards',
  receiving_yards: 'receiving_yards', receptions: 'receptions',
}
export const NBA_PARTS = {
  pts: ['pts'], reb: ['reb'], ast: ['ast'], fg3m: ['fg3m'],
  nba_fantasy_pts: ['nba_fantasy_pts'],
  pra: ['pts', 'reb', 'ast'], pr: ['pts', 'reb'], pa: ['pts', 'ast'], ra: ['reb', 'ast'],
}

// The value of an NBA prop in one game-log row, summed from its parts.
export function nbaValue(game, propKey) {
  const parts = NBA_PARTS[propKey]
  if (!parts || !game) return null
  let v = 0
  for (const k of parts) {
    if (typeof game[k] !== 'number') return null
    v += game[k]
  }
  return Math.round(v * 10) / 10
}

// "Thu" / "Sun" — the ET weekday of a kickoff or tip-off.
export function etWeekday(iso) {
  const t = Date.parse(iso || '')
  if (!Number.isFinite(t)) return ''
  return new Date(t).toLocaleDateString('en-US',
    { weekday: 'short', timeZone: 'America/New_York' })
}

// Kick-off / tip-off in the reader's zone: "Sun 1:00 PM".
export function startLabel(iso) {
  const t = Date.parse(iso || '')
  if (!Number.isFinite(t)) return ''
  return new Date(t).toLocaleString(undefined,
    { weekday: 'short', hour: 'numeric', minute: '2-digit' })
}

// ── THE LIVE BOARD ───────────────────────────────────────────────────────────
// Every game day still to come, as NflBoard shows it: the bot prices every
// line the books list for the week ahead and stores each game day as its own
// slate. Only when nothing is upcoming does the most recent slate stand in.
export function upcomingSlates(rows) {
  const slates = [...new Set((rows || []).map(p => p.slate_date).filter(Boolean))].sort()
  const today = etToday()
  const up = slates.filter(s => s >= today)
  return up.length ? up : slates.slice(-1)
}

export function liveRows(rows) {
  const keep = new Set(upcomingSlates(rows))
  return (rows || []).filter(p => keep.has(p.slate_date))
}

// Distinct players on the live board, both books merged, most props first —
// the NFL/NBA answer to data.js::boardPlayers. A player on two slates (a
// Thursday and the following Sunday) is one entry on his NEXT game.
export function teamBoardPlayers(rows) {
  const m = new Map()
  for (const p of liveRows(rows)) {
    const k = p.player
    if (!m.has(k)) {
      m.set(k, { player: p.player, team: p.team || '', opponent: p.opponent || '',
                 slate_date: p.slate_date, kickoff: p.kickoff || p.tipoff || '',
                 position: p.position || '', props: new Set(), posted: 0,
                 best: null })
    }
    const e = m.get(k)
    // Earliest slate wins the card's game.
    if (p.slate_date < e.slate_date) {
      e.slate_date = p.slate_date; e.opponent = p.opponent || e.opponent
      e.kickoff = p.kickoff || p.tipoff || e.kickoff
    }
    e.props.add(`${p.prop_type}|${p.line}`)
    if (p.is_potd || p.is_star) e.posted += 1
    if (typeof p.confidence === 'number' && (!e.best || p.confidence > e.best.confidence)) e.best = p
  }
  return [...m.values()]
    .map(e => ({ ...e, props: e.props.size }))
    .sort((a, b) => b.props - a.props || (b.best?.confidence || 0) - (a.best?.confidence || 0))
}

// ── THE PICK LOG ─────────────────────────────────────────────────────────────
// Baseline's posted NFL/NBA plays, newest slate first, grouped by slate date
// — the shape PicksTab already renders for tennis. One row per posted play;
// the record tables carry the slate date and the book on every row, so none
// of tennis's generated_at arithmetic is needed. NFL stores confidence as a
// probability and NBA as a 0–100 score; both land here on the 0–100 scale.
export function deriveTeamPicks(sport, picks, book) {
  const byDate = new Map()
  for (const p of picks || []) {
    if (!p || p.excluded_from_record) continue
    if (p.book && p.book !== book) continue
    if (!p.book && book !== 'prizepicks') continue
    const d = p.slate_date
    if (!d) continue
    const proj = typeof p.model_projection === 'number' ? p.model_projection : null
    const line = typeof p.line === 'number' ? p.line : null
    let conf = typeof p.confidence === 'number' ? p.confidence : null
    if (sport === 'nfl' && conf != null && conf <= 1) conf = Math.round(conf * 1000) / 10
    const star = sport === 'nba' ? p.is_star : p.is_potd
    byDate.set(d, byDate.get(d) || [])
    byDate.get(d).push({
      key: `${sport}|${p.id ?? ''}|${p.player}|${p.prop_type}|${p.line}|${book}`,
      id: p.id, sport,
      player: p.player, opponent: p.opponent || '', team: p.team || '',
      prop: p.prop_type, propType: propLabelFor(sport, p.prop_type),
      line, lean: (p.lean || '').toUpperCase(),
      projection: proj,
      edge: typeof p.edge === 'number' ? p.edge
        : (proj != null && line != null ? Math.round((proj - line) * 10) / 10 : null),
      confidence: conf,
      result: String(p.result || 'PENDING').toUpperCase().trim(),
      resultValue: typeof p.result_value === 'number' ? p.result_value : null,
      isPotd: !!star,
      kickoff: p.kickoff || p.tipoff || '',
      matchup: p.matchup || '',
      surface: '', tournament: '', tour: sport.toUpperCase(), tourInferred: false,
      isThreeX: false,
    })
  }
  const days = [...byDate.entries()]
    .sort((a, b) => (a[0] < b[0] ? 1 : -1))
    .map(([date, rows]) => {
      // The ⭐ first, then the board's own order — confidence, as the bot
      // ranks it. The star is a FLAG on the row, never the #1 position.
      rows.sort((a, b) => (Number(b.isPotd) - Number(a.isPotd))
        || ((b.confidence ?? -1) - (a.confidence ?? -1)))
      let w = 0, l = 0, pending = 0
      for (const r of rows) {
        if (r.result === 'W' || r.result === 'PUSH') w++
        else if (r.result === 'L') l++
        else if (r.result !== 'VOID') pending++
      }
      const decided = w + l
      return { date, rows, wins: w, losses: l, pending,
               winRate: decided ? Math.round((w / decided) * 1000) / 10 : null,
               settled: pending === 0 && rows.length > 0 }
    })
  return { days }
}

// ESPN's NBA logo codes differ from stats.nba.com's abbreviations for a
// handful of clubs; the crest request has to use ESPN's spelling.
const NBA_LOGO = { GSW: 'gs', NYK: 'ny', NOP: 'no', SAS: 'sa', UTA: 'utah',
                   WAS: 'wsh', PHX: 'phx', BKN: 'bkn' }
export const nbaLogoCode = (abbr) => {
  const k = String(abbr || '').toUpperCase()
  return NBA_LOGO[k] || k.toLowerCase()
}
