// Plain helpers the revamp's screens share (a port of frontend/src/revamp/logic.js).
import { BOOK_ORDER, bookMeta, fmtLine, pct } from './data'

// A prop's books, the reader's own first (onboarding), then the house order.
export function orderedBooks(row: any, prefBooks?: string[]): string[] {
  const keys = Object.keys(row?.books || {})
  const rank = (b: string) => {
    const p = prefBooks?.length ? prefBooks.indexOf(b) : -1
    return (p >= 0 ? 0 : 100) + (BOOK_ORDER.indexOf(b) >= 0 ? BOOK_ORDER.indexOf(b) : 50)
  }
  return keys.sort((a, b) => rank(a) - rank(b))
}

export type Insight = { tone: 'good' | 'bad' | 'flat' | 'brand'; text: string }

// What stands out about a prop, in words — every sentence is a number we hold.
export function insightsFor(row: any, side: string): Insight[] {
  const out: Insight[] = []
  const h = row?.hits
  const s = side === 'under' ? 'under' : 'over'
  const flip = (p: number | null | undefined) => (p == null ? null : s === 'under' ? 100 - p : p)
  if (h?.l10?.n >= 5) {
    const p = flip(h.l10.pct) as number
    const n = h.l10.n
    const k = Math.round((p / 100) * n)
    out.push({ tone: p >= 60 ? 'good' : p <= 40 ? 'bad' : 'flat',
               text: `Cleared the ${s} in ${k} of the last ${n} at ${fmtLine(row.line)}.` })
  }
  if (h?.h2h?.n >= 2) {
    const p = flip(h.h2h.pct) as number
    out.push({ tone: p >= 60 ? 'good' : p <= 40 ? 'bad' : 'flat',
               text: `${p}% ${s} against ${row.ours?.opponent || row.opponent || 'this opponent'} (${h.h2h.n} games).` })
  }
  if (h?.avg10 != null && row.line != null) {
    const d = h.avg10 - row.line
    out.push({ tone: (s === 'over' ? d > 0 : d < 0) ? 'good' : 'flat',
               text: `Averaging ${fmtLine(h.avg10)} over the last 10 — ${d >= 0 ? '+' : ''}${d.toFixed(1)} against the line.` })
  }
  if (row?.ours?.projection != null && row?.ours?.edge != null) {
    const e = row.ours.edge
    out.push({ tone: 'brand', text: `Baseline projects ${fmtLine(row.ours.projection)} (${e >= 0 ? '+' : ''}${e.toFixed(1)} vs ${fmtLine(row.ours.line)} on ${row.ours.book === 'underdog' ? 'Underdog' : 'PrizePicks'}).` })
  }
  const lines = Object.entries(row?.books || {}).map(([b, e]: any) => [b, e.line] as [string, number]).filter(x => x[1] != null)
  if (lines.length >= 2) {
    const lo = lines.reduce((a, b) => (b[1] < a[1] ? b : a))
    const hi = lines.reduce((a, b) => (b[1] > a[1] ? b : a))
    if (hi[1] - lo[1] >= 1) {
      out.push({ tone: 'brand', text: `Books disagree by ${(hi[1] - lo[1]).toFixed(1)}: ${bookMeta(lo[0]).label} ${fmtLine(lo[1])}, ${bookMeta(hi[0]).label} ${fmtLine(hi[1])}.` })
    }
  }
  if (row?.fair) {
    out.push({ tone: 'flat', text: `The sharp books' no-vig price makes the ${s} ${pct(row.fair[s], 1)} at ${fmtLine(row.line)}.` })
  }
  return out
}

// ── "Full projection" — a revamp prop handed to the Project screen ───────────
// The Project screen takes the classic prop keys (the bot's): NBA "pts", NFL
// "pass_yards", tennis "Break Points Won". Tennis auto-runs only when the
// pricer's player ids came through (our row carries them).
const CLASSIC_PROP: Record<string, Record<string, string>> = {
  nba: { points: 'pts', rebounds: 'reb', assists: 'ast', threes: 'fg3m', pts_reb_ast: 'pra',
         pts_reb: 'pr', pts_ast: 'pa', reb_ast: 'ra', fantasy: 'nba_fantasy_pts' },
  nfl: { pass_yds: 'pass_yards', rush_yds: 'rush_yards', rec_yds: 'receiving_yards', receptions: 'receptions' },
  tennis: { aces: 'Aces', double_faults: 'Double Faults', total_games: 'Total Games',
            games_won: 'Player Total Games Won', bp_won: 'Break Points Won', tennis_fantasy: 'Fantasy Score' },
}
export const PROJECTABLE = ['tennis', 'nba', 'nfl']

// The Project screen's hand-off params (route-param strings, stamped `t`).
export function toPrefill(row: any): Record<string, string> | null {
  if (!row || !PROJECTABLE.includes(row.sport)) return null
  const o = row.ours || {}
  const base = String(row.market || '').split(':')[0]
  const prop = o.prop || CLASSIC_PROP[row.sport]?.[base]
  if (!prop) return null
  const out: Record<string, string> = { sport: row.sport, player: row.player, prop: String(prop),
                                        line: row.line != null ? String(row.line) : '' }
  if (row.sport === 'tennis') {
    out.opponent = o.opponent || row.opponent || ''
    if (o.player_id) out.playerId = String(o.player_id)
    if (o.opponent_id) out.opponentId = String(o.opponent_id)
    if (o.tour) out.tour = String(o.tour)
    if (o.surface) out.surface = String(o.surface)
    out.court = o.court || ''
  } else {
    out.team = o.team || row.team || ''
  }
  return out
}
