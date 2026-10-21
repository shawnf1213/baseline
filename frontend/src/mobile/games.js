import { etToday } from './data'
import { gameOf } from './teamFilters'

// ── TODAY'S GAMES, FOR THE SIDEBAR ───────────────────────────────────────────
// Each sport's board, folded into the games it covers: when, who, and the
// players with props on it. The sidebar lists them; tapping one narrows the
// board to that game (the same `game` key the filter sheet uses for NBA/NFL,
// the sorted pair for a tennis match).

// The NBA board's live slate — today, else the next one, else the latest —
// the same choice NbaBoard makes.
export function nbaSlate(rows) {
  const slates = [...new Set((rows || []).map(p => p.slate_date).filter(Boolean))].sort()
  const today = etToday()
  if (slates.includes(today)) return [today]
  const up = slates.filter(s => s > today)
  return up.length ? [up[0]] : slates.slice(-1)
}

// NFL lists every game day still to come, as NflBoard does.
export function nflSlates(rows) {
  const slates = [...new Set((rows || []).map(p => p.slate_date).filter(Boolean))].sort()
  const up = slates.filter(s => s >= etToday())
  return up.length ? up : slates.slice(-1)
}

function teamGames(rows, book, slates, startKey) {
  const keep = new Set(slates)
  const m = new Map()
  for (const p of rows || []) {
    if (!keep.has(p.slate_date) || (p.book && p.book !== book)) continue
    const key = gameOf(p)
    if (!key) continue
    if (!m.has(key)) {
      m.set(key, { key, label: p.matchup || key, start: p[startKey] || '', slate: p.slate_date,
                   teams: [p.team, p.opponent].filter(Boolean), players: new Map(), props: 0 })
    }
    const g = m.get(key)
    g.props += 1
    const best = g.players.get(p.player)
    if (!best || (p.confidence || 0) > (best.confidence || 0)) {
      g.players.set(p.player, { name: p.player, team: p.team, confidence: p.confidence || 0 })
    }
  }
  return [...m.values()]
    .map(g => ({ ...g, players: [...g.players.values()].sort((a, b) => b.confidence - a.confidence) }))
    .sort((a, b) => String(a.start).localeCompare(String(b.start)) || a.label.localeCompare(b.label))
}

export const nbaGames = (rows, book) => teamGames(rows, book, nbaSlate(rows), 'tipoff')
export const nflGames = (rows, book) => teamGames(rows, book, nflSlates(rows), 'kickoff')

// A tennis match keyed on the sorted pair, so both players' rows land on it.
export const matchKey = (a, b) => [a || '', b || ''].map(s => String(s).toLowerCase()).sort().join('|')

export function tennisGames(rows) {
  const m = new Map()
  for (const r of rows || []) {
    if (!r.player || !r.opponent) continue
    const key = matchKey(r.player, r.opponent)
    if (!m.has(key)) {
      m.set(key, { key, label: `${r.player} vs ${r.opponent}`, startTs: r.startTs || null,
                   tour: r.tour || '', players: [{ name: r.player }, { name: r.opponent }], props: 0 })
    }
    const g = m.get(key)
    g.props += 1
    if (!g.startTs && r.startTs) g.startTs = r.startTs
  }
  return [...m.values()].sort((a, b) => (a.startTs ?? Infinity) - (b.startTs ?? Infinity)
                                        || a.label.localeCompare(b.label))
}

// "Tue 7:00 PM" in ET, the slates' clock.
export function gameTime(isoOrTs) {
  const t = typeof isoOrTs === 'number' ? isoOrTs * 1000 : Date.parse(isoOrTs || '')
  if (!Number.isFinite(t)) return ''
  return new Date(t).toLocaleString('en-US', { weekday: 'short', hour: 'numeric', minute: '2-digit',
                                                timeZone: 'America/New_York' })
}
