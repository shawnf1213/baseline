// The revamp's shared state (iOS 1.4): the sport on screen, the onboarding
// preferences, My Picks, the feed per sport, the prop page that is open, and
// the hand-off to the Project screen. One provider over the tabs, so the
// Props, Games, Popular, Pro and My Picks tabs read one copy.
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { router } from 'expo-router'
import { useSport } from '@/lib/sports'
import { CLASSIC, ModelSport, Pick, Prefs, SPORTS, fetchFeed, fetchModelCatalog, loadPrefs, loadSlip, pickId,
         savePrefs, saveSlip } from './data'

export type FeedState = { rows?: any[]; total?: number; at?: number; loading?: boolean; error?: string | null }
export type SubKey = 'board' | 'project' | 'picks' | 'sheets' | 'insights' | 'players'

type Ctx = {
  ready: boolean
  prefs: Prefs | null
  setPrefs: (p: Prefs | null) => void
  sport: string
  setSport: (k: string) => void
  sportOrder: typeof SPORTS
  sub: SubKey
  setSub: (k: SubKey) => void
  feeds: Record<string, FeedState>
  loadFeed: (sport: string, quiet?: boolean) => Promise<void>
  slip: Pick[]
  setSlip: (s: Pick[]) => void
  togglePick: (row: any, side: 'over' | 'under', best: any) => void
  open: any | null
  openProp: (row: any) => void
  closeProp: () => void
  projectParams: Record<string, string> | null
  project: (prefill: Record<string, string> | null) => void
  // the new sports whose model is live (/api/models) — their Projections tab
  models: ModelSport[]
  modelFor: (sport: string) => ModelSport | null
}

const RevCtx = createContext<Ctx | null>(null)
const REFRESH_MS = 4 * 60 * 1000

export function RevampProvider({ children }: { children: ReactNode }) {
  const classic = useSport()
  const [ready, setReady] = useState(false)
  const [prefs, setPrefsState] = useState<Prefs | null>(null)
  const [sport, setSportState] = useState('nba')
  const [sub, setSub] = useState<SubKey>('board')
  const [feeds, setFeeds] = useState<Record<string, FeedState>>({})
  const [slip, setSlipState] = useState<Pick[]>([])
  const [open, setOpen] = useState<any | null>(null)
  const [projectParams, setProjectParams] = useState<Record<string, string> | null>(null)
  const [models, setModels] = useState<ModelSport[]>([])
  const inflight = useRef<Record<string, boolean>>({})

  useEffect(() => {
    if (!ready) return undefined
    const ac = new AbortController()
    fetchModelCatalog(ac.signal).then(setModels).catch(() => {})
    return () => ac.abort()
  }, [ready])
  const modelFor = useCallback((s: string) => models.find(m => m.sport === s) || null, [models])

  useEffect(() => {
    let alive = true
    Promise.all([loadPrefs(), loadSlip()]).then(([p, s]) => {
      if (!alive) return
      setPrefsState(p)
      setSlipState(s)
      if (p?.sports?.length) setSportState(p.sports[0])
      setReady(true)
    })
    return () => { alive = false }
  }, [])

  const setPrefs = useCallback((p: Prefs | null) => {
    setPrefsState(p); savePrefs(p)
    if (p?.sports?.length) setSportState(p.sports[0])
  }, [])

  // The classic screens (Project, Picks) follow the pills on the sports they cover.
  const setSport = useCallback((k: string) => {
    setSportState(k); setOpen(null)
    if (CLASSIC.includes(k)) classic.setSport(k as any)
  }, [classic])
  useEffect(() => { if (CLASSIC.includes(sport) && classic.sport !== sport) classic.setSport(sport as any) },
            [sport])   // eslint-disable-line react-hooks/exhaustive-deps

  const sportOrder = useMemo(() => {
    const mine = prefs?.sports || []
    return [...SPORTS].sort((a, b) => (mine.includes(b.key) ? 1 : 0) - (mine.includes(a.key) ? 1 : 0))
  }, [prefs])

  const loadFeed = useCallback(async (s: string, quiet = false) => {
    if (inflight.current[s]) return
    inflight.current[s] = true
    setFeeds(f => ({ ...f, [s]: { ...(f[s] || {}), loading: !quiet, error: null } }))
    try {
      const d = await fetchFeed(s)
      setFeeds(f => ({ ...f, [s]: { rows: d?.rows || [], total: d?.total, at: d?.at, loading: false, error: null } }))
    } catch (e: any) {
      const msg = e?.status === 401 || e?.status === 403 ? 'Members only — subscribe or start your preview to see every book.'
        : (e?.message || 'failed')
      setFeeds(f => ({ ...f, [s]: { ...(f[s] || {}), loading: false, error: msg } }))
    } finally {
      inflight.current[s] = false
    }
  }, [])
  useEffect(() => { if (ready && !feeds[sport]?.rows) loadFeed(sport) }, [ready, sport])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const id = setInterval(() => loadFeed(sport, true), REFRESH_MS)
    return () => clearInterval(id)
  }, [sport, loadFeed])

  const setSlip = useCallback((s: Pick[]) => { setSlipState(s); saveSlip(s) }, [])
  const togglePick = useCallback((row: any, side: 'over' | 'under', best: any) => {
    const p: Pick = { sport: row.sport, player: row.player, player_key: row.player_key, market: row.market,
                      market_label: row.market_label, line: row.line, side, book: best?.book || null,
                      price: best?.price ?? null, fair: row.fair?.[side] ?? null, start: row.start || null, ts: Date.now() }
    const id = pickId(p)
    setSlipState(cur => {
      const next = cur.some(x => pickId(x) === id) ? cur.filter(x => pickId(x) !== id) : [...cur, p]
      saveSlip(next)
      return next
    })
  }, [])

  const openProp = useCallback((row: any) => {
    if (!row) return
    if (row.sport && row.sport !== sport) setSportState(row.sport)
    setOpen(row)
    router.navigate('/(tabs)')
  }, [sport])
  const closeProp = useCallback(() => setOpen(null), [])

  const project = useCallback((prefill: Record<string, string> | null) => {
    if (!prefill) return
    setProjectParams({ ...prefill, t: String(Date.now()) })
    if (CLASSIC.includes(prefill.sport)) { setSportState(prefill.sport); classic.setSport(prefill.sport as any) }
    else if (prefill.sport) setSportState(prefill.sport)                // a new sport's model
    setOpen(null)
    setSub('project')
    router.navigate('/(tabs)')
  }, [classic])

  const value = useMemo<Ctx>(() => ({
    ready, prefs, setPrefs, sport, setSport, sportOrder, sub, setSub, feeds, loadFeed,
    slip, setSlip, togglePick, open, openProp, closeProp, projectParams, project, models, modelFor,
  }), [ready, prefs, setPrefs, sport, setSport, sportOrder, sub, feeds, loadFeed, slip, setSlip, togglePick,
       open, openProp, closeProp, projectParams, project, models, modelFor])
  return <RevCtx.Provider value={value}>{children}</RevCtx.Provider>
}

export function useRevamp(): Ctx {
  const c = useContext(RevCtx)
  if (!c) throw new Error('useRevamp outside RevampProvider')
  return c
}
