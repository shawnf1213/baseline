// Project-tab data that lib/api does not carry: the team sports' Spread and
// Moneyline endpoints, the pure helpers that read their answers (ported from
// the website's ProjectionsTab.jsx), and the one-run-at-a-time flag the three
// builders share.
//
// NO SLOW MODE IN THE APP (operator ruling 2026-10-22: "manual website runs
// only"). Nothing here marks a run as manual, so X-Proj-Manual is never sent
// and the backend never holds an app run.
import { useSyncExternalStore } from 'react'
import { ApiError, api } from './api'
import { kickoffLabel } from './picks'

// The schedules behind the pickers can take a while cold: the backend waits up
// to 90 s on the NFL week and 60 s on the NBA schedule before answering
// without games.
const SLATE_MS = 100_000

// ── THE ENDPOINTS ───────────────────────────────────────────────────────────
export type Club = { abbr: string; name: string }

export type NbaSlate = {
  available?: boolean
  failed?: boolean                      // client-side: the request itself failed
  teams?: Club[]
  games?: { home: string; away: string; tipoff?: string | null }[]
}
export type NflSlate = {
  ready?: boolean
  failed?: boolean
  teams?: Club[]
  games?: { home: string; away: string; kickoff?: string | null;
            spread_home?: number | null; total?: number | null }[]
}

export type TeamRatings = {
  ortg?: number; drtg?: number; pace?: number
  ortg_rank?: number; drtg_rank?: number; pace_rank?: number
  games?: number; prior_weight?: number
}
// covers: [spread, p_cover, p_push, p_other] at every half point -40..40.
export type NbaGame = {
  available?: boolean; error?: string
  team: string; opponent: string
  venue?: string; venue_source?: string; tipoff?: string | null
  margin: number; sd?: number; p_win: number; hca?: number
  pts_team?: number; pts_opp?: number; total?: number; pace?: number; season?: string
  team_name?: string; opponent_name?: string; hca_pts?: number
  fair_team?: number | null; fair_opp?: number | null
  team_ratings?: TeamRatings; opp_ratings?: TeamRatings
  covers?: [number, number | null, number | null, number | null][]
}
// covers: [handicap, cover_prob] at every half point -30..30.
export type NflGame = {
  ready?: boolean; error?: string
  team: string; opponent: string; matchup?: string; kickoff?: string | null
  spread?: number | null; total?: number | null; win_prob?: number | null
  proj_for?: number | null; proj_against?: number | null
  team_name?: string; opponent_name?: string; home?: string | null
  expected_margin?: number | null; margin_sd?: number | null
  fair_team?: number | null; fair_opp?: number | null
  covers?: [number, number][]
}

export const fetchNbaSlate = (signal?: AbortSignal) =>
  api.get<NbaSlate>('/api/nba/slate', undefined, signal, SLATE_MS)
export const fetchNflSlate = (signal?: AbortSignal) =>
  api.get<NflSlate>('/api/nfl/slate', undefined, signal, SLATE_MS)
// Pricing endpoints, so the long budget (the backend gives each 120 s).
export const projectNbaGame = (body: { team: string; opponent: string; venue?: string }, signal?: AbortSignal) =>
  api.price<NbaGame>('/api/nba/game', body, signal)
export const projectNflGame = (body: { team: string }, signal?: AbortSignal) =>
  api.price<NflGame>('/api/nfl/game', body, signal)

// What a failed run says. A 400's `detail` is the backend's own sentence
// ("Couldn't find an NBA team matching 'LA'."); anything else is generic.
export function errorText(e: any) {
  if (e instanceof ApiError) {
    const d = (e.body as any)?.detail
    return typeof d === 'string' && d ? d : `Projection failed (HTTP ${e.status})`
  }
  return e?.name === 'AbortError' ? 'The projection took too long — try again.' : (e?.message || 'Projection failed')
}

// ── ONE PRICING REQUEST IN FLIGHT PER SESSION (operator ruling 7) ───────────
// The Prop builder stays mounted while Spread or Moneyline shows (J5), so the
// rule is held here rather than by each builder's own `busy`: every Run
// button reads this, and a hand-off's auto-run waits on it.
let inFlight = 0
const listeners = new Set<() => void>()
const notify = () => { listeners.forEach(f => f()) }

// Call when a pricing request goes out; call what it returns when it settles
// (finally), success or not. Safe to call the returned function twice.
export function pricingStart(): () => void {
  inFlight += 1
  notify()
  let done = false
  return () => {
    if (done) return
    done = true
    inFlight = Math.max(0, inFlight - 1)
    notify()
  }
}
const subscribe = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f) } }
export const usePricingBusy = () => useSyncExternalStore(subscribe, () => inFlight > 0, () => false)

// ── READING AN ANSWER ───────────────────────────────────────────────────────
// The bot's formats: nba/post.py::_ordinal, a spread as "+g", a price as "+d".
// The minus is the typographic one, as fmtSigned prints it.
export const ordinal = (n: unknown) => {
  if (typeof n !== 'number') return ''
  if (n % 100 >= 11 && n % 100 <= 13) return `${n}th`
  return `${n}${({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] || 'th'}`
}
export const lineText = (v: unknown) =>
  (typeof v === 'number' && Number.isFinite(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v)}` : '—')
export const priceText = lineText

// The grid's own half point for whatever was typed, so a label always names
// the spread its number belongs to.
export const halfPoint = (v: string) => Math.round(Number(v) * 2) / 2

// nba.games.implied: an American price's chance, the book's margin included;
// null when the number is not a price (under 100 either way).
export const impliedProb = (o: number) => (o <= -100 ? -o / (-o + 100) : o >= 100 ? 100 / (o + 100) : null)

export type Venue = '' | 'home' | 'away' | 'neutral'
export const flipVenue = (v: string): Venue => (v === 'home' ? 'away' : v === 'away' ? 'home' : (v as Venue))
// A typed spread, from the other bench: "-4.5" <-> "4.5".
export const flipLine = (s: string) => (s === '' || s === '-' ? s : s.startsWith('-') ? s.slice(1) : `-${s}`)

// THE SAME GAME FROM THE OTHER BENCH. Every number is the mirror image — the
// margin and home court change sign, the win chances and fair prices trade
// places, and covering s is the other side failing to cover -s — so a swap
// reads off the answer already here. Exact: nba.games.project(opp, team) on
// the flipped venue returns these same numbers.
export function mirrorGame(r: NbaGame): NbaGame {
  const at = new Map((r.covers || []).map(c => [c[0], c]))
  return {
    ...r,
    team: r.opponent, opponent: r.team,
    team_name: r.opponent_name, opponent_name: r.team_name,
    venue: flipVenue(r.venue || ''),
    margin: -r.margin, p_win: 1 - r.p_win, hca: typeof r.hca === 'number' ? -r.hca : r.hca,
    pts_team: r.pts_opp, pts_opp: r.pts_team,
    team_ratings: r.opp_ratings, opp_ratings: r.team_ratings,
    fair_team: r.fair_opp, fair_opp: r.fair_team,
    covers: (r.covers || []).map(([s]) => {
      const o = at.get(-s)
      return o ? [s, o[3], o[2], o[1]] : [s, null, null, null]
    }),
  }
}

// What covering REQUIRES in points — the rule the Discord card spells out.
export function coverRule(spread: number, team: string) {
  const whole = Number.isInteger(spread), n = Math.trunc(Math.abs(spread))
  const maxLoss = whole ? n - 1 : n
  const need = spread < 0 ? `winning by ${n + 1}+`
    : maxLoss > 0 ? `losing by ${maxLoss} or fewer, or winning outright` : 'winning outright'
  return `Covering ${lineText(spread)} means ${need}.`
    + (whole ? ` A ${n}-point ${team} ${spread < 0 ? 'win' : 'loss'} is a push.` : '')
}

// Where the NBA number was priced, and where that came from — nba/post.py's
// _game_venue, in Eastern time like every time in the app.
export function nbaVenueText(r: NbaGame) {
  const tm = r.team, op = r.opponent
  if (r.venue_source === 'schedule') {
    const [home, away] = r.venue === 'home' ? [tm, op] : [op, tm]
    const when = kickoffLabel(r.tipoff)
    return `${away} @ ${home}${when ? ` · ${when}` : ''} · from the schedule`
  }
  if (r.venue === 'neutral') {
    return r.venue_source === 'chosen' ? 'Neutral court · your choice'
      : `Neutral court · not on the schedule${typeof r.hca_pts === 'number' ? ` · home court is worth ${r.hca_pts.toFixed(1)} pts` : ''}`
  }
  return `${tm} ${r.venue === 'home' ? 'at home' : 'on the road'} · your choice`
}

export function nflGameText(r: NflGame) {
  const when = kickoffLabel(r.kickoff)
  const at = r.home ? (r.home === r.team ? `${r.opponent} @ ${r.team}` : `${r.team} @ ${r.opponent}`)
    : (r.matchup || `${r.team} vs ${r.opponent}`)
  return `${at}${when ? ` · ${when}` : ''}`
}
