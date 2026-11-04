import { T } from './theme'

// ── HIT RATES, THE ARITHMETIC (operator, 2026-11-03) ─────────────────────────
// One definition for the list, the graph and its filter bar. Every game is
// read against TONIGHT's line: over is a hit, under a miss, exactly on it a
// push — counted in y and never in x, the tally the prop page prints. Games
// arrive NEWEST FIRST from /api/hitrate (backend src/hitrate.py).

export const WINDOWS = [
  { key: 'L5', n: 5, label: 'L5' },
  { key: 'L10', n: 10, label: 'L10' },
  { key: 'L20', n: 20, label: 'L20' },
  { key: 'SEASON', label: 'Season' },
  { key: 'MAX', label: 'Max' },
]

export const hitOf = (v, line) => (typeof v !== 'number' || typeof line !== 'number' || v === line
  ? null : v > line)

// {hit, n, pct, avg} over `values` (any order).
export function summarize(values, line) {
  const v = (values || []).filter(x => typeof x === 'number')
  const avg = v.length ? Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 10) / 10 : null
  if (!v.length || typeof line !== 'number') return { hit: null, n: v.length, pct: null, avg }
  const hit = v.filter(x => x > line).length
  return { hit, n: v.length, pct: Math.round((hit / v.length) * 100), avg }
}

// The toggles first, the window second: "L10" with H2H on is his last ten
// meetings, not the meetings inside his last ten.
//   h2h    only games against tonight's opponent (by id when tennis has one)
//   role   {key, op, value}: minutes / snap share at least the floor, or the
//          tennis surface. A game the filter cannot judge (no snap row) stays.
export function filterGames(games, { h2h = false, opponent = '', opponentId = '', role = null, roleOn = false } = {}) {
  let out = games || []
  if (h2h) {
    const opp = String(opponent || '').toUpperCase()
    out = out.filter(g => (opponentId && g.opponent_id ? String(g.opponent_id) === String(opponentId)
      : String(g.opponent || '').toUpperCase() === opp))
  }
  if (roleOn && role && role.key) {
    out = out.filter(g => {
      const v = g[role.key]
      if (role.op === 'eq') return v === role.value
      return typeof v !== 'number' || v >= role.floor
    })
  }
  return out
}

export function windowGames(games, win, seasonKey) {
  const w = WINDOWS.find(x => x.key === win) || WINDOWS[1]
  if (w.n) return (games || []).slice(0, w.n)
  if (w.key === 'SEASON') return (games || []).filter(g => String(g.season) === String(seasonKey))
  return games || []
}

// Colours: the hit rate the prop page's way (60 / 40), the grade A soft -> F
// tough, a context chip by where the defence ranks.
export const pctTone = (p) => (p == null ? T.muted2 : p >= 60 ? T.green : p <= 40 ? T.red : T.white)
export const GRADE_TONE = { A: T.green, B: '#9ACD32', C: T.amber, D: '#FF9100', F: T.red }
export const CHIP_TONE = { soft: T.green, neutral: T.muted, tough: T.red }

// The prop as a row prints it: "23.5 Pts".
export const PROP_SHORT = {
  pts: 'Pts', reb: 'Reb', ast: 'Ast', fg3m: '3PM', nba_fantasy_pts: 'FS',
  pra: 'PRA', pr: 'P+R', pa: 'P+A', ra: 'R+A',
  pass_yards: 'Pass Yds', rush_yards: 'Rush Yds', receiving_yards: 'Rec Yds', receptions: 'Rec',
  Aces: 'Aces', 'Total Games': 'Games', 'Double Faults': 'DF',
}

// Sort the list: best L10 first; a longer record, then a bigger cushion over
// the line, break ties.
const GRADE_ORDER = { A: 0, B: 1, C: 2, D: 3, F: 4 }
export function sortRows(rows, by = 'l10') {
  const cushion = (r) => (typeof r.avg === 'number' && typeof r.line === 'number' ? r.avg - r.line : -1e9)
  const pct = (r) => (typeof r.pct === 'number' ? r.pct : -1)
  const start = (r) => {
    const t = typeof r.start === 'number' ? r.start * 1000 : Date.parse(r.start || '')
    return Number.isFinite(t) ? t : Infinity
  }
  return (rows || []).slice().sort((a, b) => {
    if (by === 'matchup') {
      const ga = GRADE_ORDER[a.grade] ?? 9, gb = GRADE_ORDER[b.grade] ?? 9
      if (ga !== gb) return ga - gb
    } else if (by === 'time') {
      const d = start(a) - start(b)
      if (d) return d
    }
    return (pct(b) - pct(a)) || ((b.n || 0) - (a.n || 0)) || (cushion(b) - cushion(a))
      || String(a.player).localeCompare(String(b.player))
  })
}

// ── THE FANDUEL SLOT ─────────────────────────────────────────────────────────
// FanDuel's line and prices (/api/fanduel/props, operator 2026-11-03: "the
// fanduel odds for where props can be fetched need to be shown to end users").
// Rows and the graph take an optional `fd` = {line, over, under} (American
// prices) and draw NOTHING when it is absent — this is the one key they read.
// Names compare without accents, periods or suffixes (Jokić / Jokic, Jr.).
const normName = (s) => String(s || '').normalize('NFD').replace(/\p{M}/gu, '')
  .toLowerCase().replace(/\./g, '').replace(/\b(jr|sr|ii|iii|iv)\b/g, '').replace(/\s+/g, ' ').trim()
export const fdKey = (r) => `${r?.sport || ''}|${normName(r?.player)}|${r?.prop || ''}`

// {fdKey: {line, over, under}} from the FanDuel feed's rows — the main line
// first; a ladder rung only fills a gap, and a one-sided rung has no under.
export function fanduelMap(sport, rows) {
  const out = {}
  for (const f of rows || []) {
    if (!f || f.line == null) continue
    const k = fdKey({ sport, player: f.player, prop: f.prop })
    if (out[k] && out[k]._main && f.market !== 'main') continue
    out[k] = { line: f.line, over: f.over_american ?? null,
               under: f.one_sided ? null : (f.under_american ?? null), _main: f.market === 'main' }
  }
  return out
}
