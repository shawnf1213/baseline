// ── THE REVAMP'S DATA (operator 2026-11-23, FREEZE_LOG 104) ───────────────────
// Every book's lines beside our projection: the backend's books layer
// (/api/books/*, /api/feed/props). Shown only to accounts the server names
// (/api/auth/me features: "revamp"); everyone else keeps the current site.
import { api } from '../utils/api'

export const fetchFeed = (sport, signal) =>
  api.get('/api/feed/props', { params: { sport }, signal, timeout: 120000 }).then(r => r.data)
export const fetchBooksProp = (sport, player, market, signal) =>
  api.get('/api/books/prop', { params: { sport, player, market }, signal, timeout: 120000 }).then(r => r.data)
export const fetchProFeed = (sport, kind, signal) =>
  api.get('/api/books/feed', { params: { sport, kind, min_ev: 0.01 }, signal, timeout: 120000 }).then(r => r.data)

// The new sports' models (FREEZE_LOG 107): the sports and markets whose model
// passed its backtest and is live (/api/models), player search and one
// projection. A sport appears here the day it ships — no client change.
export const fetchModelCatalog = (signal) =>
  api.get('/api/models', { signal }).then(r => r.data?.sports || [])
export const searchModelPlayers = (sport, query, signal) =>
  api.get(`/api/models/${sport}/search`, { params: { query }, signal }).then(r => r.data || [])
export const projectModel = (sport, body, manual) =>
  api.post(`/api/models/${sport}/project`, body,
           { timeout: 90000, headers: manual ? { 'X-Proj-Manual': '1' } : {} }).then(r => r.data)

// Books: a monogram in the book's colour (no logos — their marks are theirs).
export const BOOKS = {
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
export const bookMeta = (b) => BOOKS[b] || { label: b, short: (b || '?').slice(0, 3).toUpperCase(), color: '#7C869C' }

// The sport pills. `ours` = the model prices it; `hits` = game logs behind it.
export const SPORTS = [
  { key: 'nba', label: 'NBA', ours: true, hits: true },
  { key: 'nfl', label: 'NFL', ours: true, hits: true },
  { key: 'nhl', label: 'NHL' },
  { key: 'tennis', label: 'Tennis' },
  { key: 'cs2', label: 'CS2', esports: true },
  { key: 'dota2', label: 'Dota 2', esports: true },
  { key: 'lol', label: 'LoL', esports: true },
  { key: 'val', label: 'Valorant', esports: true },
  { key: 'cbb', label: 'NCAAB' },
  { key: 'cfb', label: 'NCAAF' },
]
export const sportMeta = (k) => SPORTS.find(s => s.key === k) || { key: k, label: k.toUpperCase() }

// ── numbers ──────────────────────────────────────────────────────────────────
export const fmtAm = (p) => (p == null ? '—' : p > 0 ? `+${p}` : `${p}`)
export const implied = (p) => (p == null ? null : p < 0 ? (-p) / (-p + 100) : 100 / (p + 100))
export const pct = (x, d = 0) => (x == null ? '—' : `${(x * 100).toFixed(d)}%`)
export const fmtLine = (x) => (x == null ? '—' : Number.isInteger(x) ? `${x}` : x.toFixed(1))
export const decimal = (p) => (p == null ? null : p > 0 ? 1 + p / 100 : 1 + 100 / -p)
export const rateTone = (p) => (p == null ? '#646E84' : p >= 60 ? '#00E676' : p >= 45 ? '#FFB627' : '#FF4D6D')

export function startLabel(iso) {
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
export function leadSide(row) {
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

// ── preferences (onboarding) ─────────────────────────────────────────────────
const PREFS_KEY = 'baseline_prefs_v1'
export function loadPrefs() {
  try { return JSON.parse(localStorage.getItem(PREFS_KEY) || 'null') } catch { return null }
}
export function savePrefs(p) {
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(p)) } catch { /* private mode */ }
}

// ── My Picks (kept on this device) ───────────────────────────────────────────
const SLIP_KEY = 'baseline_mypicks_v1'
export function loadSlip() {
  try { const v = JSON.parse(localStorage.getItem(SLIP_KEY) || '[]'); return Array.isArray(v) ? v : [] } catch { return [] }
}
export function saveSlip(s) {
  try { localStorage.setItem(SLIP_KEY, JSON.stringify(s)) } catch { /* private mode */ }
}
export const pickId = (p) => `${p.sport}|${p.player_key}|${p.market}|${p.side}`

export const fetchGames = (sport, signal) =>
  api.get('/api/books/games', { params: { sport }, signal, timeout: 120000 }).then(r => r.data)

export const fetchPopular = (sport, signal) =>
  api.get('/api/feed/popular', { params: { sport }, signal, timeout: 120000 }).then(r => r.data)
