import axios from 'axios'

// Where /api requests go:
//  • Production host → straight to the backend (its origin is CORS-allowlisted).
//    A DIRECT call avoids a proxy hop, so the slow prop-calculate endpoint
//    (minutes for a cold player) never hits a Vercel edge timeout.
//  • Everything else — preview (*.vercel.app hashes) AND local dev — uses the
//    SAME-ORIGIN `/api` proxy (vercel.json rewrite in prod, Vite dev proxy
//    locally). Critically we do NOT fall back to VITE_API_URL here: Vercel sets
//    it to the backend origin, and calling that cross-origin from a preview URL
//    the backend hasn't CORS-allowlisted fails every request.
function resolveBase() {
  if (typeof window === 'undefined') return ''
  // Both public hostnames go DIRECT to the backend. Without listing a host
  // here it falls back to the same-origin /api rewrite, which runs through a
  // Vercel edge function with a hard timeout — and a cold prop-calculate can
  // take minutes, so projections would fail on the new domain while working on
  // the old one. Every public origin must appear in BOTH this list and the
  // backend's CORS allowlist.
  const DIRECT = ['baselineev.com', 'www.baselineev.com',
                  'baselineev.vercel.app', 'baseline-app-three.vercel.app']
  if (DIRECT.includes(window.location.hostname)) {
    return 'https://backend-production-84ab.up.railway.app'
  }
  return ''
}
const BASE = resolveBase()

export const api = axios.create({ baseURL: BASE, timeout: 60000 })

// THE SESSION RIDES ON EVERY BACKEND CALL. Member-facing endpoints are gated
// on an active membership (backend src/gate.py), and the session is what
// proves it — the same token AuthGate stores after Discord or email sign-in.
// Only this instance (our backend) carries it; the /pp and /ud proxies use
// the bare axios import and never see it.
const SESSION_KEY = 'baseline_session'
// THE FREE LOOK RIDES TOO (2026-10-21). /api/preview/status hands a visitor
// with an open window a pass that expires with it; the gate lets the member
// routes through on it until then. Held in memory only — a reload goes back to
// the landing page, and pressing the button again asks the server's clock.
let previewPass = ''
export const setPreviewPass = (p) => { previewPass = p || '' }

// THE BROWSER IS THE DEVICE (operator 2026-11-17, FREEZE_LOG 100: the website's
// free look follows the app's rules: an account first, one preview per account
// and per device). A random id kept in localStorage, sent with the preview ask
// only, as the iPhone app sends its keychain id. Clearing the site's data makes
// a new one; the account's own clock still holds, and a new account needs a
// verified email or Discord. If storage is blocked, one id for this page load.
const DEVICE_KEY = 'baseline_device'
let deviceFallback = ''
function uuid4() {
  try { if (crypto?.randomUUID) return crypto.randomUUID() } catch { /* older browser */ }
  const h = '0123456789abcdef'
  let s = ''
  for (let i = 0; i < 36; i++) {
    if (i === 8 || i === 13 || i === 18 || i === 23) { s += '-'; continue }
    if (i === 14) { s += '4'; continue }
    const r = Math.floor(Math.random() * 16)
    s += h[i === 19 ? (r & 0x3) | 0x8 : r]
  }
  return s
}
export function webDeviceId() {
  try {
    const v = localStorage.getItem(DEVICE_KEY)
    if (v) return v
    const n = uuid4()
    localStorage.setItem(DEVICE_KEY, n)
    return n
  } catch {
    if (!deviceFallback) deviceFallback = uuid4()
    return deviceFallback
  }
}
// The preview's clock (backend /api/preview/status, src/app_preview.py). The
// session rides on it like every call. A refusal that arrives as an error
// status (401 sign_in_required, 400 device_required, 503 unavailable) is handed
// back as an answer with its reason; anything else throws.
export async function fetchPreviewStatus() {
  try {
    return (await api.get('/api/preview/status', { headers: { 'X-Web-Device': webDeviceId() } })).data || {}
  } catch (e) {
    const reason = e?.response?.data?.reason
    if (reason) return { allowed: false, remaining_seconds: 0, reason }
    throw e
  }
}
api.interceptors.request.use((cfg) => {
  try {
    const tok = localStorage.getItem(SESSION_KEY) || ''
    if (tok) {
      cfg.headers = cfg.headers || {}
      if (!cfg.headers.Authorization) cfg.headers.Authorization = `Bearer ${tok}`
    }
  } catch { /* storage unavailable (private mode) — the request goes out unsigned */ }
  if (previewPass) {
    cfg.headers = cfg.headers || {}
    cfg.headers['X-Preview-Pass'] = previewPass
  }
  return cfg
})

// PrizePicks is CORS-locked to browsers, so it ALWAYS goes through the same-origin
// `/pp` proxy (Vercel rewrite in prod, Vite proxy in dev) — never cross-origin.
export const fetchPrizePicksBoard = (signal) =>
  axios.get('/pp/projections?per_page=1000', { timeout: 20000, signal }).then(r => r.data)

// Underdog publishes its whole board on one unauthenticated endpoint, but it is
// CORS-locked to browsers, so it takes the same same-origin `/ud` proxy treatment.
//
// `v1`, NOT `beta/v6`. The beta prefix now answers 426 "a new version is
// required to continue" to everyone, which reads like a block and is not one —
// they shipped a new client and retired that path. The timeout is generous
// because the response is ~25MB: every sport on one endpoint.
export const fetchUnderdogBoard = (signal) =>
  axios.get('/ud/v1/over_under_lines', { timeout: 45000, signal }).then(r => r.data)

export const searchPlayers  = (query, tour, signal) =>
  api.get('/api/search', { params: { query, tour }, signal }).then(r => r.data)
export const fetchStats     = (player_id, tour, player_name = '') => api.post('/api/player/stats', { player_id, tour, player_name }).then(r => r.data)
// Prop calculate can take up to 5 min when fetching two uncached players from Sofascore
// `manual` marks a projection a member ran with the Projections tab's button —
// the backend holds those to one per two minutes (slow mode, 2026-10-22). A
// prop-card shortcut and the board pricer never send it.
const MANUAL = (opts) => (opts?.manual ? { 'X-Proj-Manual': '1' } : undefined)
export const calcProp       = (body, opts) => api.post('/api/prop/calculate', body, { timeout: 300000, headers: MANUAL(opts) }).then(r => r.data)
export const fetchH2H       = (body) => api.post('/api/h2h', body).then(r => r.data)

// ── Read-only endpoints used by the mobile research app ──────────────────────
// All GETs against existing backend routes — no new server code required.
export const fetchSlate     = (signal) =>
  api.get('/api/slate/today', { signal }).then(r => r.data)
// The tournament picker, tour-split, with each venue's ST Pace Index. Served
// rather than hardcoded so the bot and this app cannot drift apart again — see
// useTournamentConfig().
export const fetchCourts    = (signal) =>
  api.get('/api/courts', { signal }).then(r => r.data)
export const fetchForm      = (player_id, tour, signal) =>
  api.get('/api/player/form', { params: { player_id, tour }, signal }).then(r => r.data)
export const fetchHistory   = (player_id, tour, prop, surface, line = 0, signal) =>
  api.get('/api/history', { params: { player_id, tour, prop, surface, line }, signal }).then(r => r.data)
export const fetchNextMatch = (player_id, tour, signal) =>
  api.get('/api/player/next-match', { params: { player_id, tour }, signal }).then(r => r.data)
// The full public pick log — the mobile Board re-frames today's rows from this
// as neutral research data (the full PrizePicks market is not persisted server-side).
// The FULL scanned NFL market — every line the model could price, with our
// number beside it. This is the board; fetchNflRecord is the record of what was
// posted. Different things, different tables.
export const fetchNflBoard  = (slate_date, signal) =>
  api.get('/api/nfl/board', { params: { slate_date }, signal }).then(r => r.data)

// Published player profiles — role, usage, matchup splits and recent form.
// Still PUBLISHED by the bot rather than computed on request: a profile reads
// several parquet datasets and the board needs 117 of them, which is a batch
// job, not a page load. The backend can now compute them (backend/nfl), so this
// is a caching decision rather than a limitation.
export const fetchNflPlayer = (player, signal) =>
  api.get('/api/nfl/players', { params: { player }, signal }).then(r => r.data)

// ── NFL PRICING ──────────────────────────────────────────────────────────────
// The NFL answer to calcProp. These exist because the model moved into the
// backend (backend/nfl) — before that the website could only show what the bot
// had already scanned, never price something new.
export const searchNflPlayers = (query, signal) =>
  api.get('/api/nfl/search', { params: { query }, signal }).then(r => r.data)

export const fetchNflPropTypes = (signal) =>
  api.get('/api/nfl/props', { signal }).then(r => r.data)

// Same generous timeout as calcProp: a player the container has not touched
// today pulls several nflverse parquet datasets before it can answer.
export const projectNfl = (body, opts) =>
  api.post('/api/nfl/project', body, { timeout: 300000, headers: MANUAL(opts) }).then(r => r.data)

export const fetchNflRecord = (signal) =>
  api.get('/api/nfl/results/record', { signal }).then(r => r.data)

// ── HEAD TO HEAD AND HISTORY VS AN OPPONENT ──────────────────────────────────
// The tennis player page has had both since the start; the NFL and NBA cards
// filtered one season of form for the opponent client-side and found a game
// about a third of the time. These read three NFL seasons / two NBA seasons.
export const fetchNflH2h = (team, opponent, signal) =>
  api.get('/api/nfl/h2h', { params: { team, opponent }, signal }).then(r => r.data)

// `opponent` optional: without it the player's recent game log comes back,
// which is the log for a searched player who has no published profile.
export const fetchNflHistory = (player, opponent, prop, line, signal) =>
  api.get('/api/nfl/history', { params: { player, opponent: opponent || undefined,
                                           prop: prop || undefined,
                                           line: line ?? undefined }, signal })
     .then(r => r.data)

// ── NBA ──────────────────────────────────────────────────────────────────────
// Same shape as the NFL set, and for the same reason: the model deploys with
// the BOT, which scans on a schedule and publishes the whole board, while the
// backend stores and serves it. The board is the full scanned market;
// fetchNbaRecord is the handful that were posted and graded. Different things,
// different tables — nba_board vs nba_picks.
export const fetchNbaBoard   = (slate_date, signal) =>
  api.get('/api/nba/board', { params: { slate_date }, signal }).then(r => r.data)

export const fetchNbaRecord  = (signal) =>
  api.get('/api/nba/results/record', { signal }).then(r => r.data)

export const searchNbaPlayers = (query, signal) =>
  api.get('/api/nba/search', { params: { query }, signal }).then(r => r.data)

export const fetchNbaPropTypes = (signal) =>
  api.get('/api/nba/props', { signal }).then(r => r.data)

export const fetchNbaPlayer  = (player, signal) =>
  api.get('/api/nba/player', { params: { player }, signal }).then(r => r.data)

// ── A MEMBER'S OWN P/L ───────────────────────────────────────────────────────
// The entries a member logged from the boards. Private to the session's
// identity (backend src/pl.py) — the interceptor above carries it — and legs
// grade themselves from what Baseline already grades.
export const fetchPL = (signal) =>
  api.get('/api/pl/entries', { signal }).then(r => r.data)

export const createPLEntry = (body) =>
  api.post('/api/pl/entries', body).then(r => r.data)

export const updatePLEntry = (id, body) =>
  api.patch(`/api/pl/entries/${id}`, body).then(r => r.data)

export const deletePLEntry = (id) =>
  api.delete(`/api/pl/entries/${id}`).then(r => r.data)

// The prop page (website revamp, 2026-10-21): his last `n` games across this
// season and last with the prop's value per game, and the opponent's
// defensive picture.
export const fetchNbaLog = (player, prop, line, n = 40, signal) =>
  api.get('/api/nba/history', { params: { player, prop, line: line ?? undefined, n }, signal })
     .then(r => r.data)

// The NBA tracker's updates — the admin alerts' content, for members
// (operator, 2026-10-21). Newest first, the last `days` slates.
export const fetchNbaUpdates = (days = 3, signal) =>
  api.get('/api/nba/updates', { params: { days }, signal }).then(r => r.data)

// FanDuel's line and prices for the same props (operator 2026-11-03).
export const fetchFanduelProps = (sport, signal) =>
  api.get('/api/fanduel/props', { params: { sport }, signal }).then(r => r.data)

// Tennis Matchups (operator 2026-11-03): the bot's top-3 best / worst per prop.
export const fetchTennisMatchups = (signal) =>
  api.get('/api/tennis/matchups', { signal }).then(r => r.data)

export const fetchNbaMatchup = (opponent, team, position, signal) =>
  api.get('/api/nba/matchup', { params: { opponent, team: team || undefined,
                                           position: position || undefined }, signal })
     .then(r => r.data)

export const fetchNbaH2h = (team, opponent, signal) =>
  api.get('/api/nba/h2h', { params: { team, opponent }, signal }).then(r => r.data)

export const fetchNbaHistory = (player, opponent, prop, line, signal) =>
  api.get('/api/nba/history', { params: { player, opponent: opponent || undefined,
                                           prop: prop || undefined,
                                           line: line ?? undefined }, signal })
     .then(r => r.data)

// ── HIT RATES (operator, 2026-11-03) ─────────────────────────────────────────
// How often a player cleared TONIGHT's line over his recent games, with a
// matchup grade (backend src/hitrate.py). The board form is the whole
// "Props Today" list in ONE request — never one per row; the player form is
// every game we hold for the graph and its filter bar. Both read-only.
export const fetchHitRateBoard = (sport, book, n = 10, signal) =>
  api.get('/api/hitrate/board', { params: { sport, book, n }, signal, timeout: 150000 })
     .then(r => r.data)

export const fetchHitRate = (params, signal) =>
  api.get('/api/hitrate', { params, signal, timeout: 120000 }).then(r => r.data)

// Generous timeout for the same reason calcProp has one: a player the container
// has not touched today pulls a season of game logs through the proxy.
export const projectNba = (body, opts) =>
  api.post('/api/nba/project', body, { timeout: 300000, headers: MANUAL(opts) }).then(r => r.data)

// ── SPREAD AND MONEYLINE (operator, 2026-10-24) ──────────────────────────────
// The Projections tab's team modes: the NBA from our team model (/nbaspread,
// /nbamoneyline), the NFL from the market's own spread and total (/nflspread,
// /nflgame). A slate is the clubs for the pickers plus the games still to
// start; a game answer carries the cover chance at every half point.
export const fetchNbaSlate = (signal) =>
  api.get('/api/nba/slate', { signal }).then(r => r.data)

export const projectNbaGame = (body, opts) =>
  api.post('/api/nba/game', body, { timeout: 180000, headers: MANUAL(opts) }).then(r => r.data)

export const fetchNflSlate = (signal) =>
  api.get('/api/nfl/slate', { signal }).then(r => r.data)

export const projectNflGame = (body, opts) =>
  api.post('/api/nfl/game', body, { timeout: 180000, headers: MANUAL(opts) }).then(r => r.data)

export const fetchRecord    = (signal) =>
  api.get('/api/results/record', { signal }).then(r => r.data)

// The headline record only — a few hundred bytes, computed server-side. The
// landing page is public and must paint fast; fetchRecord ships the whole pick
// log (620KB) and is for the in-app track record, where that detail is the
// point.
export const fetchPublicRecord = (signal) =>
  api.get('/api/results/summary', { signal }).then(r => r.data)


// ── BILLING PORTAL ───────────────────────────────────────────────────────────
// Cancellation lives on STRIPE, not here. The portal handles cancel, card
// changes, invoices and their proration/grace rules, so we never build a cancel
// flow that has to stay in step with all of that — and no card data ever
// touches this app.
//
// The customer is derived server-side FROM THE SESSION. Nothing about who is
// being managed is sent from the browser; passing a customer id from here would
// mean anyone who guessed one could open someone else's billing page.
export const openBillingPortal = (token) =>
  api.post('/api/billing/portal',
           { return_url: window.location.origin },
           { headers: { Authorization: `Bearer ${token}` } })
     .then(r => r.data)
