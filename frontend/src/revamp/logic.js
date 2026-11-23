// Plain helpers the revamp's screens share (FREEZE_LOG 104) — kept out of the
// component files so fast refresh stays whole.
import { G, T } from '../mobile/theme'
import { BOOK_ORDER, bookMeta, fmtLine, pct } from './data'

export const SIDE_G = { over: G.over, under: G.under }
export const sideColor = (s) => (s === 'under' ? T.red : T.green)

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
  }
  return out
}
