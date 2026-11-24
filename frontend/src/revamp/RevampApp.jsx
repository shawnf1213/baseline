// ── THE REVAMP (operator 2026-11-23, FREEZE_LOG 104) ──────────────────────────
// "this is the direction baseline needs to go". Every book's lines beside our
// projection; sport pills with esports; Projections / Sheets / Insights /
// Players under them; Props / Games / Popular / Pro / My Picks along the
// bottom (down the left on a wide screen). Shown only to accounts the server
// names (features: "revamp"); everyone else keeps the current site.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { T, useIsWide, SAFE_BOTTOM, SAFE_TOP, applyAccent, resetAccent } from '../mobile/theme'
import ProjectionsTab from '../mobile/ProjectionsTab'
import PicksTab from '../mobile/PicksTab'
import { fetchNbaBoard, fetchNbaRecord, fetchNflBoard, fetchNflRecord, fetchRecord, fetchSlate } from '../utils/api'
import { fetchFeed, fetchModelCatalog, leadSide, loadPrefs, loadSlip, pickId, savePrefs, saveSlip, SPORTS } from './data'
import { Pills } from './ui'
import BoardTable from './BoardTable'
import PropDetail from './PropDetail'
import ModelProject from './ModelProject'
import Onboarding from './Onboarding'
import Games from './Games'
import Popular from './Popular'
import { InsightsScreen, MyPicksScreen, PlayersScreen, ProScreen, SheetsScreen } from './Screens'
import { BRAND, LEAN, ThemeCtx, themeFor, tint } from './sportTheme'
import { PROJECTABLE } from './logic'

const TABS = [
  { key: 'props', label: 'Props', icon: '▤' },
  { key: 'games', label: 'Games', icon: '⚑' },
  { key: 'popular', label: 'Popular', icon: '✦' },
  { key: 'pro', label: 'Pro', icon: '♛' },
  { key: 'picks', label: 'My Picks', icon: '☰' },
]
// Board = every prop with every book; Projections = the model tool (run any
// player and prop, "Full projection" lands here); Picks = Baseline's posted
// plays and record (operator 11/23: "full projection and projection subtab
// is now missing").
const SUBS = [
  { key: 'board', label: 'Board' }, { key: 'project', label: 'Projections' }, { key: 'picks', label: 'Picks' },
  { key: 'sheets', label: 'Sheets' }, { key: 'insights', label: 'Insights' }, { key: 'players', label: 'Players' },
]
const EMPTY_TEAM = { rows: null, posted: null, error: null }
const REFRESH_MS = 4 * 60 * 1000

// The Baseline B (the app icon's B and its underline, public/b-mark.png as a
// mask) filled with the sport's two colours (operator 11/23: "the B for the
// baseline logo should be showing ... the B should use the color gradients").
function Logo({ th = BRAND }) {
  const mask = { WebkitMaskImage: 'url(/b-mark.png)', maskImage: 'url(/b-mark.png)', WebkitMaskSize: 'contain',
                 maskSize: 'contain', WebkitMaskRepeat: 'no-repeat', maskRepeat: 'no-repeat',
                 WebkitMaskPosition: 'center', maskPosition: 'center' }
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
      <div style={{ filter: `drop-shadow(0 0 9px ${tint(th.primary, 0.45)})` }}>
        <div aria-hidden="true" style={{ width: 29, height: 31, ...mask,
                                         background: `linear-gradient(160deg, ${th.primary} 20%, ${th.secondary} 95%)` }} />
      </div>
      <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 21, letterSpacing: 1.2 }}>BASELINE</span>
    </div>
  )
}

export default function RevampApp({ onClassic }) {
  const wide = useIsWide()
  const [prefs, setPrefs] = useState(loadPrefs)
  const [tab, setTab] = useState('props')
  const [sub, setSub] = useState('board')
  const sportOrder = useMemo(() => {
    const mine = prefs?.sports || []
    return [...SPORTS].sort((a, b) => (mine.includes(b.key) ? 1 : 0) - (mine.includes(a.key) ? 1 : 0))
  }, [prefs])
  const [sport, setSport] = useState(() => sportOrder[0]?.key || 'nba')
  const [feeds, setFeeds] = useState({})          // sport -> {rows, at, error, loading}
  const [open, setOpen] = useState(null)
  const [slip, setSlipState] = useState(loadSlip)
  const setSlip = useCallback((s) => { setSlipState(s); saveSlip(s) }, [])
  // The Projections tool's handoff (a prop's "Full projection") and the
  // classic data the Picks tab reads, loaded the first time Picks opens.
  const [prefill, setPrefill] = useState(null)
  const [classic, setClassic] = useState(null)
  // the new sports whose model passed its backtest and is live (FREEZE_LOG 107)
  const [catalog, setCatalog] = useState([])
  useEffect(() => {
    const ac = new AbortController()
    fetchModelCatalog(ac.signal).then(c => setCatalog(Array.isArray(c) ? c : [])).catch(() => {})
    return () => ac.abort()
  }, [])
  const onProject = useCallback((payload) => {
    if (!payload) return
    setPrefill({ ...payload, _at: Date.now() })
    if (payload.sport) setSport(payload.sport)
    setOpen(null); setTab('props'); setSub('project')
  }, [])
  const loadClassic = useCallback(async () => {
    const team = async (board, rec) => {
      const [rows, posted] = await Promise.all([board().then(d => d?.rows || []).catch(() => []),
                                                rec().then(d => d?.picks || []).catch(() => [])])
      return { rows, posted, error: null }
    }
    const [record, slate, nba, nfl] = await Promise.all([
      fetchRecord().catch(() => null), fetchSlate().catch(() => null),
      team(fetchNbaBoard, fetchNbaRecord), team(fetchNflBoard, fetchNflRecord)])
    setClassic({ record, slate, teamData: { nba, nfl }, loaded: true })
  }, [])
  useEffect(() => { if (sub === 'picks' && !classic) loadClassic() }, [sub, classic, loadClassic])

  const load = useCallback(async (s, quiet) => {
    setFeeds(f => ({ ...f, [s]: { ...(f[s] || {}), loading: !quiet, error: null } }))
    try {
      const d = await fetchFeed(s)
      setFeeds(f => ({ ...f, [s]: { rows: d.rows || [], total: d.total, at: d.at, status: d.status, loading: false, error: null } }))
    } catch (e) {
      setFeeds(f => ({ ...f, [s]: { ...(f[s] || {}), loading: false, error: e?.message || 'failed' } }))
    }
  }, [])
  useEffect(() => { if (!feeds[sport]?.rows) load(sport) }, [sport]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const id = setInterval(() => load(sport, true), REFRESH_MS)
    return () => clearInterval(id)
  }, [sport, load])
  useEffect(() => { window.scrollTo(0, 0) }, [tab, sub, sport, open])
  useEffect(() => () => resetAccent(), [])
  useEffect(() => { try { sessionStorage.removeItem('baseline_chunk_reload') } catch { /* blocked */ } }, [])

  const feed = feeds[sport] || {}
  const rows = feed.rows
  const counts = useMemo(() => Object.fromEntries(Object.entries(feeds).map(([k, v]) => [k, v.rows?.length])), [feeds])

  const onPick = useCallback((row, side, best) => {
    const p = { sport: row.sport, player: row.player, player_key: row.player_key, market: row.market,
                market_label: row.market_label, line: row.line, side, book: best?.book || null,
                price: best?.price ?? null, fair: row.fair?.[side] ?? null, start: row.start, ts: Date.now() }
    const id = pickId(p)
    setSlip(slip.some(x => pickId(x) === id) ? slip.filter(x => pickId(x) !== id) : [...slip, p])
  }, [slip, setSlip])
  const pickedSet = useMemo(() => new Set(slip.map(pickId)), [slip])

  if (!prefs) {
    return (
      <ThemeCtx.Provider value={BRAND}>
        <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font, paddingTop: SAFE_TOP, background: '#05070D' }}>
          <Onboarding onDone={(p) => { savePrefs(p); setPrefs(p); setSport((p.sports && p.sports[0]) || 'nba') }} />
        </div>
      </ThemeCtx.Provider>
    )
  }

  const siblings = open ? (rows || []).filter(r => r.player_key === open.player_key) : []
  const openRow = open ? ((rows || []).find(r => r.player_key === open.player_key && r.market === open.market) || open) : null
  // every sport pill wears its own sport's colour; everything else wears the
  // sport on screen (a prop page: the prop's sport)
  const sportPills = sportOrder.map(s => {
    const st = themeFor(s.key)
    return { key: s.key, label: s.label, badge: counts[s.key] ?? null, color: st.primary, on: st.on }
  })
  const th = themeFor(openRow?.sport || sport)
  // the classic screens embedded here (Projections, Picks) wear the sport too
  applyAccent(th, LEAN)
  const classicSport = PROJECTABLE.includes(sport) ? sport : 'tennis'
  const ground = `radial-gradient(120% 48% at 50% -8%, ${tint(th.primary, 0.13)}, transparent 62%), #05070D`
  // Projections where a model exists (tennis / NBA / NFL, and each new sport
  // once its model is live); Picks only where Baseline posts picks
  const model = catalog.find(c => c.sport === sport) || null
  const subs = SUBS.filter(s => (s.key !== 'project' || PROJECTABLE.includes(sport) || model)
                                && (s.key !== 'picks' || PROJECTABLE.includes(sport)))
  const subOn = subs.some(s => s.key === sub) ? sub : 'board'
  const openModel = openRow ? catalog.find(c => c.sport === openRow.sport) : null

  let body
  if (openRow) {
    body = <PropDetail row={openRow} siblings={siblings} prefBooks={prefs.books} onProject={onProject}
                       modelMarkets={openModel ? openModel.markets.map(m => m.key) : null}
                       onBack={() => setOpen(null)} onSwitch={(r) => r && setOpen(r)}
                       onPick={onPick} picked={pickedSet.has(pickId({ ...openRow, side: leadSide(openRow) }))} />
  } else if (tab === 'props') {
    body = subOn === 'board' ? (
      <BoardTable rows={rows} total={feed.total} loading={feed.loading} error={feed.error}
                  slip={slip} onPick={onPick} onOpen={setOpen} wide={wide} />
    ) : subOn === 'project' ? (PROJECTABLE.includes(sport) ? (
      <ProjectionsTab prefill={prefill} sport={classicSport}
                      setSport={(s) => { if (s !== sport) setSport(s) }} />
    ) : (
      <ModelProject sport={sport} label={model?.label} markets={model?.markets || []} prefill={prefill} />
    )) : subOn === 'picks' ? (
      <PicksTab record={classic?.record || null} slate={classic?.slate || null} loading={!classic}
                error={null} sport={classicSport} setSport={(s) => setSport(s)}
                teamData={classic?.teamData || { nba: EMPTY_TEAM, nfl: EMPTY_TEAM }}
                onProject={onProject}
                onOpenPlayer={(p) => {
                  const hit = (rows || []).find(r => r.player.toLowerCase() === String(p?.name || p?.player || '').toLowerCase())
                  if (hit) setOpen(hit)
                }} />
    ) : subOn === 'sheets' ? <SheetsScreen rows={rows} onOpen={setOpen} />
      : subOn === 'insights' ? <InsightsScreen rows={rows} onOpen={setOpen} />
        : <PlayersScreen rows={rows} onOpen={setOpen} />
  } else if (tab === 'pro') {
    body = <ProScreen sport={sport} rows={rows} onOpen={setOpen} />
  } else if (tab === 'picks') {
    body = <MyPicksScreen slip={slip} setSlip={setSlip}
                          onOpenPick={(p) => { setSport(p.sport); setTab('props'); setOpen(p) }} />
  } else if (tab === 'games') {
    body = <Games sport={sport} wide={wide} />
  } else {
    body = <Popular sport={sport} slip={slip} onPick={onPick} onOpen={setOpen} prefBooks={prefs.books} wide={wide} />
  }

  const showChrome = !openRow && tab !== 'picks'
  const header = (
    <div style={{ position: 'sticky', top: 0, zIndex: 20, background: '#05070D',
                  borderBottom: `1px solid ${T.glassLine}`, paddingTop: SAFE_TOP }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 16px' }}>
        {wide ? <div /> : <Logo th={th} />}
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <button onClick={() => setPrefs(null)} title="Your sports and books" style={{
            background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLine}`, color: T.muted, borderRadius: 10,
            padding: '7px 10px', fontSize: 12.5, fontWeight: 700, cursor: 'pointer' }}>Preferences</button>
          {onClassic ? (
            <button onClick={onClassic} style={{ background: 'transparent', border: `1px solid ${T.glassLine}`, color: T.muted,
                                                 borderRadius: 10, padding: '7px 10px', fontSize: 12.5, fontWeight: 700, cursor: 'pointer' }}>
              Classic</button>
          ) : null}
        </div>
      </div>
      {showChrome ? (
        <div style={{ padding: wide ? '2px 40px 14px' : '0 16px 10px' }}>
          <Pills options={sportPills} value={sport} onChange={(k) => { setSport(k); setOpen(null) }} />
          {tab === 'props' ? (
            <div style={{ marginTop: 10 }}>
              <Pills size="sm" options={subs} value={subOn} onChange={setSub} />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )

  if (wide) {
    return (
      <ThemeCtx.Provider value={th}>
      <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font, display: 'flex', background: ground }}>
        <aside style={{ width: 210, flex: '0 0 210px', position: 'sticky', top: 0, height: '100vh', padding: '18px 12px',
                        borderRight: `1px solid ${T.glassLine}`, background: 'rgba(5,7,13,0.6)', boxSizing: 'border-box' }}>
          <div style={{ padding: '0 6px 22px' }}><Logo th={th} /></div>
          {TABS.map(t => (
            <button key={t.key} onClick={() => { setTab(t.key); setOpen(null) }} style={{
              display: 'flex', alignItems: 'center', gap: 12, width: '100%', padding: '11px 12px', marginBottom: 4,
              borderRadius: 12, border: 'none', cursor: 'pointer', fontSize: 15, fontWeight: 800, color: T.white, textAlign: 'left',
              background: tab === t.key ? tint(th.primary, 0.14) : 'transparent',
              boxShadow: tab === t.key ? `inset 0 0 0 1px ${tint(th.primary, 0.5)}` : 'none' }}>
              <span style={{ width: 20, textAlign: 'center', color: tab === t.key ? th.primary : T.muted }}>{t.icon}</span>{t.label}
              {t.key === 'picks' && slip.length ? <span style={{ marginLeft: 'auto', fontSize: 12, color: th.primary }}>{slip.length}</span> : null}
            </button>
          ))}
        </aside>
        <div style={{ flex: 1, minWidth: 0 }}>
          {header}
          <main style={{ padding: '26px 40px 72px', maxWidth: 2400 }}>{body}</main>
        </div>
      </div>
      </ThemeCtx.Provider>
    )
  }

  return (
    <ThemeCtx.Provider value={th}>
    <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font, background: ground }}>
      {header}
      <main style={{ padding: `14px 14px calc(96px + ${SAFE_BOTTOM})`, maxWidth: 680, margin: '0 auto' }}>{body}</main>
      <nav style={{ position: 'fixed', left: 0, right: 0, bottom: 0, zIndex: 30, paddingBottom: SAFE_BOTTOM,
                    background: '#05070D',
                    borderTop: `1px solid ${T.glassLine}` }}>
        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${TABS.length}, 1fr)`, maxWidth: 680, margin: '0 auto' }}>
          {TABS.map(t => {
            const on = tab === t.key && !openRow
            return (
              <button key={t.key} onClick={() => { setTab(t.key); setOpen(null) }} style={{
                padding: '10px 0 9px', background: 'none', border: 'none', cursor: 'pointer', color: on ? T.white : T.muted2,
                display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3, position: 'relative' }}>
                <span style={{ fontSize: 17, color: on ? th.primary : T.muted2, textShadow: on ? `0 0 14px ${tint(th.primary, 0.7)}` : 'none' }}>{t.icon}</span>
                <span style={{ fontSize: 11, fontWeight: 800 }}>{t.label}</span>
                {t.key === 'picks' && slip.length ? (
                  <span style={{ position: 'absolute', top: 6, right: '26%', minWidth: 16, height: 16, borderRadius: 8, fontSize: 10,
                                 fontWeight: 900, background: th.primary, color: th.on, display: 'flex',
                                 alignItems: 'center', justifyContent: 'center' }}>{slip.length}</span>
                ) : null}
              </button>
            )
          })}
        </div>
      </nav>
    </div>
    </ThemeCtx.Provider>
  )
}
