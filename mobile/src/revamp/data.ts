// ── THE REVAMP'S DATA (iOS 1.4, operator 2026-11-23) ──────────────────────────
// Every book's lines beside our projection: the backend's books layer, the same
// routes the website's revamp reads (frontend/src/revamp/data.js).
import AsyncStorage from '@react-native-async-storage/async-storage'
import { api } from '@/lib/api'

const FEED_MS = 120_000

export const fetchFeed = (sport: string, signal?: AbortSignal) =>
  api.get<any>('/api/feed/props', { sport }, signal, FEED_MS)
export const fetchBooksProp = (sport: string, player: string, market: string, signal?: AbortSignal) =>
  api.get<any>('/api/books/prop', { sport, player, market }, signal, FEED_MS)
export const fetchProFeed = (sport: string, kind: string, signal?: AbortSignal) =>
  api.get<any>('/api/books/feed', { sport, kind, min_ev: 0.01 }, signal, FEED_MS)
export const fetchGames = (sport: string, signal?: AbortSignal) =>
  api.get<any>('/api/books/games', { sport }, signal, FEED_MS)
export const fetchPopular = (sport: string, signal?: AbortSignal) =>
  api.get<any>('/api/feed/popular', { sport }, signal, FEED_MS)

// The new sports' models (FREEZE_LOG 107/108): the sports and markets whose
// model passed its backtest and is live, player search and one projection. A
// sport appears in the Projections tab the day it ships — no app release.
export type ModelSport = { sport: string; label: string; markets: { key: string; label: string }[]; model_version?: string }
export const fetchModelCatalog = (signal?: AbortSignal) =>
  api.get<any>('/api/models', undefined, signal).then((d: any) => (Array.isArray(d?.sports) ? d.sports : []) as ModelSport[])
export const searchModelPlayers = (sport: string, query: string, signal?: AbortSignal) =>
  api.get<any[]>(`/api/models/${sport}/search`, { query }, signal)
export const projectModel = (sport: string, body: Record<string, any>) =>
  api.price<any>(`/api/models/${sport}/project`, body)

// Books: a monogram in the book's colour (no logos — their marks are theirs).
export type BookInfo = { label: string; short: string; color: string; kind: string }
export const BOOKS: Record<string, BookInfo> = {
  pinnacle:   { label: 'Pinnacle',   short: 'PIN', color: '#FF7A30', kind: 'sportsbook' },
  draftkings: { label: 'DraftKings', short: 'DK',  color: '#61D836', kind: 'sportsbook' },
  fanduel:    { label: 'FanDuel',    short: 'FD',  color: '#1E90FF', kind: 'sportsbook' },
  betrivers:  { label: 'BetRivers',  short: 'BR',  color: '#3D7BFF', kind: 'sportsbook' },
  bovada:     { label: 'Bovada',     short: 'BOV', color: '#F0303F', kind: 'sportsbook' },
  kalshi:     { label: 'Kalshi',     short: 'KAL', color: '#18D6A0', kind: 'exchange' },
  prizepicks: { label: 'PrizePicks', short: 'PP',  color: '#9B5CFF', kind: 'dfs' },
  underdog:   { label: 'Underdog',   short: 'UD',  color: '#FFC531', kind: 'dfs' },
  sleeper:    { label: 'Sleeper',    short: 'SLP', color: '#33D1D1', kind: 'dfs' },
}
export const BOOK_ORDER = Object.keys(BOOKS)
export const bookMeta = (b: string): BookInfo =>
  BOOKS[b] || { label: b, short: (b || '?').slice(0, 3).toUpperCase(), color: '#7C869C', kind: 'sportsbook' }

// The sport pills. `classic` = the model's own screens (Projections, Picks) cover it.
export type RevSport = { key: string; label: string; esports?: boolean; classic?: boolean }
export const SPORTS: RevSport[] = [
  { key: 'nba', label: 'NBA', classic: true },
  { key: 'nfl', label: 'NFL', classic: true },
  { key: 'nhl', label: 'NHL' },
  { key: 'tennis', label: 'Tennis', classic: true },
  { key: 'cs2', label: 'CS2', esports: true },
  { key: 'dota2', label: 'Dota 2', esports: true },
  { key: 'lol', label: 'LoL', esports: true },
  { key: 'val', label: 'Valorant', esports: true },
  { key: 'cbb', label: 'NCAAB' },
  { key: 'cfb', label: 'NCAAF' },
]
export const CLASSIC = ['tennis', 'nba', 'nfl']

// ── numbers ──────────────────────────────────────────────────────────────────
export const fmtAm = (p?: number | null) => (p == null ? '—' : p > 0 ? `+${p}` : `${p}`)
export const implied = (p?: number | null) => (p == null ? null : p < 0 ? (-p) / (-p + 100) : 100 / (p + 100))
export const pct = (x?: number | null, d = 0) => (x == null ? '—' : `${(x * 100).toFixed(d)}%`)
export const fmtLine = (x?: number | null) => (x == null ? '—' : Number.isInteger(x) ? `${x}` : Number(x).toFixed(1))
export const decimal = (p?: number | null) => (p == null ? null : p > 0 ? 1 + p / 100 : 1 + 100 / -p)
export const rateTone = (p?: number | null) => (p == null ? '#646E84' : p >= 60 ? '#22D36B' : p >= 45 ? '#FFB627' : '#FF4D6D')

export function startLabel(iso?: string | null) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const now = new Date()
  const day = d.toDateString() === now.toDateString() ? ''
    : d.toLocaleDateString('en-US', { weekday: 'short' }) + ' '
  return day + d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
}

// The side a card leads with: ours when the model priced it, else the fair price.
// The side a prop leads with: our lean; else the no-vig price (the sharp books,
// else the other sportsbooks' `fair_book`) when it leans; else the last 10.
// A coin-flip price (Bovada's -120/-120) does not pick the side (FREEZE_LOG 106).
export function leadSide(row: any): 'over' | 'under' {
  // A PrizePicks goblin or demon is played MORE only (FREEZE_LOG 120)
  if (row?.over_only) return 'over'
  const o = row?.ours
  if (o?.lean === 'OVER' || o?.lean === 'UNDER') return o.lean.toLowerCase()
  const f = row?.fair || row?.fair_book
  if (f && Math.abs(f.over - 0.5) >= 0.005) return f.over > 0.5 ? 'over' : 'under'
  const h = row?.hits?.l10?.pct
  if (h != null && h !== 50) return h > 50 ? 'over' : 'under'
  const avg = row?.hits?.avg10
  const at = row?.hits?.at ?? row?.line
  if (avg != null && at != null && avg !== at) return avg > at ? 'over' : 'under'
  return 'over'
}

// ── device storage: preferences (onboarding) and My Picks ────────────────────
export type Prefs = { sports: string[]; books: string[]; types: string[]; level: string | null; at: number }
const PREFS_KEY = 'baseline_prefs_v1'
const SLIP_KEY = 'baseline_mypicks_v1'

export async function loadPrefs(): Promise<Prefs | null> {
  try { const v = await AsyncStorage.getItem(PREFS_KEY); return v ? JSON.parse(v) : null } catch { return null }
}
export async function savePrefs(p: Prefs | null) {
  try { if (p) await AsyncStorage.setItem(PREFS_KEY, JSON.stringify(p)); else await AsyncStorage.removeItem(PREFS_KEY) } catch { /* storage full */ }
}

export type Pick = {
  sport: string; player: string; player_key: string; market: string; market_label: string; line: number
  side: 'over' | 'under'; book: string | null; price: number | null; fair: number | null; start: string | null; ts: number
}
export async function loadSlip(): Promise<Pick[]> {
  try { const v = JSON.parse((await AsyncStorage.getItem(SLIP_KEY)) || '[]'); return Array.isArray(v) ? v : [] } catch { return [] }
}
export async function saveSlip(s: Pick[]) {
  try { await AsyncStorage.setItem(SLIP_KEY, JSON.stringify(s)) } catch { /* storage full */ }
}
export const pickId = (p: { sport: string; player_key: string; market: string; side: string }) =>
  `${p.sport}|${p.player_key}|${p.market}|${p.side}`
