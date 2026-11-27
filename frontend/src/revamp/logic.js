// Plain helpers the revamp's screens share (FREEZE_LOG 104) — kept out of the
// component files so fast refresh stays whole.
import { BOOK_ORDER, bookMeta, fmtLine, leadSide, pct } from './data'

// ── THE BOARD'S SORTS (FREEZE_LOG 106) ───────────────────────────────────────
// Operator 11/24: "edge chance ev etc all look the same". On a board no sharp
// book prices (CS2: Bovada and the pick'em apps), Edge and EV scored every row
// alike and Chance was L10. Now each sort reads its own number, the board shows
// that number, and a sort no row can answer is not offered.
//   Edge    our projection against our line; where we do not price the prop,
//           the last-10 average against the line the windows were read at.
//           Signed toward the side, as a share of the line. Ours first.
//   Chance  our confidence; else the no-vig price (sharp, else the other
//           sportsbooks); else the side's last-20 hit rate steadied toward 50%
//           by ten games' weight (FORM) — a guide, not a model.
//   EV      the best price for the side against that no-vig price.
//   L5…SZN  the side's hit rate in the window; ties go to the bigger sample,
//           then to the last 10.
export const SORTS = [
  { key: 'edge', label: 'Edge' }, { key: 'chance', label: 'Chance' }, { key: 'ev', label: 'EV' },
  { key: 'l5', label: 'L5' }, { key: 'l10', label: 'L10' }, { key: 'l20', label: 'L20' },
  { key: 'h2h', label: 'H2H' }, { key: 'szn', label: 'SZN' }, { key: 'time', label: 'Time' },
]

export function edgeOf(row, side) {
  const o = row?.ours
  // A goblin / demon (FREEZE_LOG 120): the OVER only, our projection against
  // its line even where the model's side is the under (a negative edge)
  if (row?.over_only) {
    if (side !== 'over') return null
    if (o?.projection != null && o?.line != null) {
      const v = o.projection - o.line
      return { v, pct: v / Math.max(1, Math.abs(o.line)), src: 'proj', ref: o.projection, at: o.line }
    }
  }
  if (o?.edge != null && o?.line) {
    const v = side === 'under' ? -o.edge : o.edge
    return { v, pct: v / Math.max(1, Math.abs(o.line)), src: 'proj', ref: o.projection, at: o.line }
  }
  const h = row?.hits
  const at = h?.at ?? row?.line
  if (h?.avg10 != null && at != null) {
    const d = h.avg10 - at
    const v = side === 'under' ? -d : d
    return { v, pct: v / Math.max(1, Math.abs(at)), src: 'avg', ref: h.avg10, at }
  }
  return null
}

export function chanceOf(row, side) {
  const o = row?.ours
  // A goblin / demon (FREEZE_LOG 120): our chance of the OVER, the only side
  if (row?.over_only) {
    if (side !== 'over') return null
    if (o?.over_chance != null) return { p: o.over_chance, src: 'conf' }
  }
  if (o?.confidence != null) {
    const p = o.confidence / 100
    return { p: !o.lean || o.lean.toLowerCase() === side ? p : 1 - p, src: 'conf' }
  }
  if (row?.fair) return { p: row.fair[side], src: 'fair' }
  if (row?.fair_book) return { p: row.fair_book[side], src: 'book', from: row.fair_book.from }
  const h = row?.hits
  const w = h?.l20?.n ? h.l20 : h?.l10
  if (w?.n && w.hit != null) {
    const k = side === 'under' ? w.n - w.hit : w.hit
    return { p: (k + 5) / (w.n + 10), src: 'form', n: w.n }
  }
  return null
}

export function evOf(row, side) {
  const b = row?.best?.[side]
  if (!b) return null
  const sharp = row?.ev?.[b.book]?.[side]?.ev
  const soft = row?.ev_book?.[b.book]?.[side]?.ev
  const ev = sharp ?? soft
  return ev == null ? null : { ev, book: b.book, price: b.price, src: sharp != null ? 'fair' : 'book' }
}

export function windowRate(row, key, side) {
  if (row?.over_only && side !== 'over') return null
  const w = row?.hits?.[key]
  if (!w?.n || w.pct == null) return null
  return side === 'under' ? 100 - w.pct : w.pct
}

// The number a sort ranks by (bigger first); null when the row cannot answer.
export function sortScore(row, key, side = leadSide(row)) {
  switch (key) {
    case 'edge': {
      const e = edgeOf(row, side)
      return e ? (e.src === 'proj' ? 1000 : 0) + e.pct * 100 : null
    }
    case 'chance': { const c = chanceOf(row, side); return c ? c.p * 100 : null }
    case 'ev': { const e = evOf(row, side); return e ? e.ev * 100 : null }
    case 'time': return row?.start ? -new Date(row.start).getTime() : null
    default: {
      const p = windowRate(row, key, side)
      if (p == null) return null
      return p + Math.min(row.hits[key].n, 40) / 100 + (windowRate(row, 'l10', side) ?? 50) / 10000
    }
  }
}

// rows ranked by a sort; rows that cannot answer it keep their order at the end
export function sortRows(rows, key) {
  return rows.map((r, i) => [sortScore(r, key), i, r])
    .sort((a, b) => (a[0] == null) - (b[0] == null) || (b[0] ?? 0) - (a[0] ?? 0) || a[1] - b[1])
    .map(x => x[2])
}

// the sorts at least one row can answer (Time always)
export function sortOptions(rows) {
  return SORTS.filter(s => s.key === 'time' || (rows || []).some(r => sortScore(r, s.key) != null))
}

// What the board shows for the active sort: `text`, a short `label`, and a
// 0–1 `fill` for a ring. null when the row cannot answer it.
export function sortMetric(row, key, side = leadSide(row)) {
  const sgn = (x, d = 0) => `${x >= 0 ? '+' : ''}${x.toFixed(d)}`
  switch (key) {
    case 'edge': {
      const e = edgeOf(row, side)
      if (!e) return null
      return { text: `${sgn(e.pct * 100)}%`, label: e.src === 'proj' ? 'EDGE' : 'AVG EDGE',
               fill: Math.min(1, Math.max(0, e.pct / 0.4)), tone: e.v > 0 ? 'good' : e.v < 0 ? 'bad' : 'flat',
               detail: e.src === 'proj' ? `Baseline ${fmtLine(e.ref)} vs ${fmtLine(e.at)}` : `L10 avg ${fmtLine(e.ref)} vs ${fmtLine(e.at)}` }
    }
    case 'ev': {
      const e = evOf(row, side)
      if (!e) return null
      return { text: `${sgn(e.ev * 100, 1)}%`, label: 'EV', fill: Math.min(1, Math.max(0, e.ev / 0.1)),
               tone: e.ev >= 0 ? 'good' : 'flat',
               detail: `${bookMeta(e.book).label} vs ${e.src === 'fair' ? 'the sharp no-vig' : `${(row.fair_book?.from || []).map(b => bookMeta(b).label).join(', ')} no-vig`}` }
    }
    case 'l5': case 'l10': case 'l20': case 'h2h': case 'szn': {
      const p = windowRate(row, key, side)
      if (p == null) return null
      return { text: `${p}`, label: key.toUpperCase(), fill: p / 100, tone: p >= 60 ? 'good' : p <= 40 ? 'bad' : 'flat',
               detail: `${row.hits[key].n} games` }
    }
    default: {
      const c = chanceOf(row, side)
      if (!c) return null
      const label = { conf: 'CONF', fair: 'FAIR', book: 'NO-VIG', form: 'FORM' }[c.src]
      return { text: `${Math.round(c.p * 100)}`, label, fill: c.p, tone: c.p >= 0.6 ? 'good' : c.p <= 0.4 ? 'bad' : 'flat',
               detail: c.src === 'form' ? `last ${c.n}, steadied toward 50%` : c.src === 'book'
                 ? `${(c.from || []).map(b => bookMeta(b).label).join(', ')} no-vig` : c.src === 'fair' ? 'sharp no-vig' : 'Baseline' }
    }
  }
}


// A prop's books, the reader's own first (onboarding), then the house order.
export function orderedBooks(row, prefBooks) {
  const keys = Object.keys(row.books || {})
  const rank = (b) => {
    const p = prefBooks?.length ? prefBooks.indexOf(b) : -1
    return (p >= 0 ? 0 : 100) + (BOOK_ORDER.indexOf(b) >= 0 ? BOOK_ORDER.indexOf(b) : 50)
  }
  return keys.sort((a, b) => rank(a) - rank(b))
}

// What stands out about a prop, in words: the hit windows, the head-to-head,
// the average against the line, our projection, the books' disagreement, the
// no-vig price. Facts only — every sentence is a number we hold.
export function insightsFor(row, side) {
  const out = []
  const h = row.hits
  const s = side === 'under' ? 'under' : 'over'
  const flip = (p) => (p == null ? null : s === 'under' ? 100 - p : p)
  if (h?.l10?.n >= 5) {
    const p = flip(h.l10.pct)
    const n = h.l10.n
    const k = Math.round((p / 100) * n)
    out.push({ tone: p >= 60 ? 'good' : p <= 40 ? 'bad' : 'flat',
               text: `Cleared the ${s} in ${k} of the last ${n} at ${fmtLine(row.line)}.` })
  }
  if (h?.h2h?.n >= 2) {
    const p = flip(h.h2h.pct)
    out.push({ tone: p >= 60 ? 'good' : p <= 40 ? 'bad' : 'flat',
               text: `${p}% ${s} against ${row.ours?.opponent || row.opponent || 'this opponent'} (${h.h2h.n} games).` })
  }
  if (h?.avg10 != null && row.line != null) {
    const d = h.avg10 - row.line
    out.push({ tone: (s === 'over' ? d > 0 : d < 0) ? 'good' : 'flat',
               text: `Averaging ${fmtLine(h.avg10)} over the last 10 — ${d >= 0 ? '+' : ''}${d.toFixed(1)} against the line.` })
  }
  if (row.ours?.projection != null && row.ours?.edge != null) {
    const e = row.ours.edge
    out.push({ tone: 'brand', text: `Baseline projects ${fmtLine(row.ours.projection)} (${e >= 0 ? '+' : ''}${e.toFixed(1)} vs ${fmtLine(row.ours.line)} on ${row.ours.book === 'underdog' ? 'Underdog' : 'PrizePicks'}).` })
  }
  const lines = Object.entries(row.books || {}).map(([b, e]) => [b, e.line]).filter(x => x[1] != null)
  if (lines.length >= 2) {
    const lo = lines.reduce((a, b) => (b[1] < a[1] ? b : a))
    const hi = lines.reduce((a, b) => (b[1] > a[1] ? b : a))
    if (hi[1] - lo[1] >= 1) {
      out.push({ tone: 'brand', text: `Books disagree by ${(hi[1] - lo[1]).toFixed(1)}: ${bookMeta(lo[0]).label} ${fmtLine(lo[1])}, ${bookMeta(hi[0]).label} ${fmtLine(hi[1])}.` })
    }
  }
  if (row.fair) {
    out.push({ tone: 'flat', text: `The sharp books' no-vig price makes the ${s} ${pct(row.fair[s], 1)} at ${fmtLine(row.line)}.` })
  } else if (row.fair_book) {
    out.push({ tone: 'flat', text: `${row.fair_book.from.map(b => bookMeta(b).label).join(', ')}'s no-vig price makes the ${s} ${pct(row.fair_book[s], 1)} at ${fmtLine(row.line)} (no sharp book prices it).` })
  }
  return out
}

// ── "Full projection" — a revamp prop handed to the classic Projections tool ──
// The tool takes the classic prop keys (the bot's): NBA "pts", NFL "pass_yards",
// tennis "Break Points Won". Tennis auto-runs only when the pricer's player ids
// came through (our row carries them); otherwise the form arrives filled and
// the reader picks the players, as on the classic site.
const CLASSIC_PROP = {
  nba: { points: 'pts', rebounds: 'reb', assists: 'ast', threes: 'fg3m', pts_reb_ast: 'pra',
         pts_reb: 'pr', pts_ast: 'pa', reb_ast: 'ra', fantasy: 'nba_fantasy_pts' },
  nfl: { pass_yds: 'pass_yards', rush_yds: 'rush_yards', rec_yds: 'receiving_yards', receptions: 'receptions' },
  tennis: { aces: 'Aces', double_faults: 'Double Faults', total_games: 'Total Games',
            games_won: 'Player Total Games Won', bp_won: 'Break Points Won', tennis_fantasy: 'Fantasy Score' },
}
export const PROJECTABLE = ['tennis', 'nba', 'nfl']

export function toPrefill(row) {
  if (!row || !PROJECTABLE.includes(row.sport)) return null
  const o = row.ours || {}
  const base = String(row.market || '').split(':')[0]
  const prop = o.prop || CLASSIC_PROP[row.sport]?.[base]
  if (!prop) return null
  if (row.sport === 'tennis') {
    return { sport: 'tennis', player: row.player, opponent: o.opponent || row.opponent || '',
             playerId: o.player_id || null, opponentId: o.opponent_id || null, tour: o.tour || undefined,
             surface: o.surface || undefined, court: o.court || '', prop, line: row.line }
  }
  return { sport: row.sport, player: row.player, team: o.team || row.team || undefined, prop, line: row.line }
}
