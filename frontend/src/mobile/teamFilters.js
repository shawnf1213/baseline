// Filter & sort for the NBA and NFL boards — the tennis board's Filter sheet,
// with a Game group where tennis has Tour and Surface (2026-10-19). One module
// so the two team boards cannot filter differently.

export const TEAM_DEFAULT = { prop: 'All', game: 'All', sort: 'confidence' }

export const TEAM_SORTS = [
  { key: 'confidence', label: 'Confidence' },
  { key: 'edge', label: 'Model Edge' },
  { key: 'start', label: 'Start Time' },
]

// The game a row belongs to: the matchup the bot published ("PHI @ NYK"), or
// the two clubs in a fixed order when a row carries no matchup.
export const gameOf = (p) =>
  p.matchup || [p.team, p.opponent].filter(Boolean).sort().join(' · ')

// The props present on a slate, in the order `labels` lists them, for the chips.
export function propChips(rows, labels) {
  const have = new Set((rows || []).map(p => p.prop_type))
  return Object.keys(labels).filter(k => have.has(k)).map(k => ({ key: k, short: labels[k] }))
}

export function gameChips(rows) {
  return [...new Set((rows || []).map(gameOf).filter(Boolean))].sort()
}

// Filter, then sort. `starKey` is the field that pins the ⭐ to the top under
// the default sort (is_star on NBA, is_potd on NFL); `startOf` reads a row's
// tip-off or kickoff as a timestamp.
export function applyTeamFilters(rows, filters, { starKey, startOf }) {
  const f = filters || TEAM_DEFAULT
  let out = (rows || []).filter(p => (f.prop === 'All' || p.prop_type === f.prop)
                                  && (f.game === 'All' || gameOf(p) === f.game))
  const conf = (p) => (typeof p.confidence === 'number' ? p.confidence : -1)
  if (f.sort === 'edge') {
    out = out.slice().sort((a, b) => Math.abs(b.edge ?? -1) - Math.abs(a.edge ?? -1))
  } else if (f.sort === 'start') {
    out = out.slice().sort((a, b) => ((startOf(a) ?? Infinity) - (startOf(b) ?? Infinity))
                                    || (conf(b) - conf(a)))
  } else {
    out = out.slice().sort((a, b) => ((b[starKey] || 0) - (a[starKey] || 0)) || (conf(b) - conf(a)))
  }
  return out
}

export const activeTeamFilters = (f) =>
  ['prop', 'game'].filter(k => f && f[k] && f[k] !== 'All').length
