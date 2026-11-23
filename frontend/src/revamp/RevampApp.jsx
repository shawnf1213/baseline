// ── THE REVAMP (operator 2026-11-23, FREEZE_LOG 104) ──────────────────────────
// "this is the direction baseline needs to go". Every book's lines beside our
// projection; sport pills with esports; Projections / Sheets / Insights /
// Players under them; Props / Games / Popular / Pro / My Picks along the
// bottom (down the left on a wide screen). Shown only to accounts the server
// names (features: "revamp"); everyone else keeps the current site.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { T, G, grad, useIsWide, SAFE_BOTTOM, SAFE_TOP } from '../mobile/theme'
import { fetchFeed, leadSide, loadPrefs, loadSlip, pickId, savePrefs, saveSlip, SPORTS } from './data'
import { Pills } from './ui'
import PropsFeed from './PropsFeed'
import PropDetail from './PropDetail'
import Onboarding from './Onboarding'
import Games from './Games'
import Popular from './Popular'
import { InsightsScreen, MyPicksScreen, PlayersScreen, ProScreen, SheetsScreen } from './Screens'

const TABS = [
  { key: 'props', label: 'Props', icon: '▤' },
  { key: 'games', label: 'Games', icon: '⚑' },
  { key: 'popular', label: 'Popular', icon: '✦' },
  { key: 'pro', label: 'Pro', icon: '♛' },
  { key: 'picks', label: 'My Picks', icon: '☰' },
]
const SUBS = [
  { key: 'projections', label: 'Projections' }, { key: 'sheets', label: 'Sheets' },
  { key: 'insights', label: 'Insights' }, { key: 'players', label: 'Players' },
]
const REFRESH_MS = 4 * 60 * 1000

function Logo() {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      <div style={{ width: 26, height: 26, borderRadius: 8, background: grad(G.brand, 135),
                    boxShadow: '0 0 22px rgba(34,211,238,0.45)' }} />
      <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 21, letterSpacing: 1.2 }}>BASELINE</span>
    </div>
  )
}

export default function RevampApp({ onClassic }) {
  const wide = useIsWide()
  const [prefs, setPrefs] = useState(loadPrefs)
  const [tab, setTab] = useState('props')
  const [sub, setSub] = useState('projections')
  const sportOrder = useMemo(() => {
    const mine = prefs?.sports || []
    return [...SPORTS].sort((a, b) => (mine.includes(b.key) ? 1 : 0) - (mine.includes(a.key) ? 1 : 0))
  }, [prefs])
  const [sport, setSport] = useState(() => sportOrder[0]?.key || 'nba')
  const [feeds, setFeeds] = useState({})          // sport -> {rows, at, error, loading}
  const [open, setOpen] = useState(null)
  const [slip, setSlipState] = useState(loadSlip)
  const setSlip = useCallback((s) => { setSlipState(s); saveSlip(s) }, [])

  const load = useCallback(async (s, quiet) => {
    setFeeds(f => ({ ...f, [s]: { ...(f[s] || {}), loading: !quiet, error: null } }))
    try {
      const d = await fetchFeed(s)
      setFeeds(f => ({ ...f, [s]: { rows: d.rows || [], at: d.at, status: d.status, loading: false, error: null } }))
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
      <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font, paddingTop: SAFE_TOP }}>
        <Onboarding onDone={(p) => { savePrefs(p); setPrefs(p); setSport((p.sports && p.sports[0]) || 'nba') }} />
      </div>
    )
  }

  const siblings = open ? (rows || []).filter(r => r.player_key === open.player_key) : []
  const openRow = open ? ((rows || []).find(r => r.player_key === open.player_key && r.market === open.market) || open) : null
  const sportPills = sportOrder.map(s => ({ key: s.key, label: s.label, badge: counts[s.key] ?? null,
                                            grad: s.esports ? G.violet : G.brand }))

  let body
  if (openRow) {
    body = <PropDetail row={openRow} siblings={siblings} prefBooks={prefs.books}
                       onBack={() => setOpen(null)} onSwitch={(r) => r && setOpen(r)}
                       onPick={onPick} picked={pickedSet.has(pickId({ ...openRow, side: leadSide(openRow) }))} />
  } else if (tab === 'props') {
    body = sub === 'projections' ? (
      <PropsFeed sport={sport} rows={rows} loading={feed.loading} error={feed.error} prefBooks={prefs.books}
                 slip={slip} onPick={onPick} onOpen={setOpen} wide={wide} />
    ) : sub === 'sheets' ? <SheetsScreen rows={rows} onOpen={setOpen} />
      : sub === 'insights' ? <InsightsScreen rows={rows} onOpen={setOpen} />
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
    <div style={{ position: 'sticky', top: 0, zIndex: 20, background: 'rgba(5,7,13,0.86)', backdropFilter: 'blur(14px)',
                  WebkitBackdropFilter: 'blur(14px)', borderBottom: `1px solid ${T.glassLine}`, paddingTop: SAFE_TOP }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px 16px' }}>
        {wide ? <div /> : <Logo />}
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
        <div style={{ padding: '0 16px 10px' }}>
          <Pills options={sportPills} value={sport} onChange={(k) => { setSport(k); setOpen(null) }} />
          {tab === 'props' ? (
            <div style={{ marginTop: 10 }}>
              <Pills size="sm" options={SUBS} value={sub} onChange={setSub} />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )

  if (wide) {
    return (
      <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font, display: 'flex' }}>
        <aside style={{ width: 210, flex: '0 0 210px', position: 'sticky', top: 0, height: '100vh', padding: '18px 12px',
                        borderRight: `1px solid ${T.glassLine}`, background: 'rgba(5,7,13,0.6)', boxSizing: 'border-box' }}>
          <div style={{ padding: '0 6px 22px' }}><Logo /></div>
          {TABS.map(t => (
            <button key={t.key} onClick={() => { setTab(t.key); setOpen(null) }} style={{
              display: 'flex', alignItems: 'center', gap: 12, width: '100%', padding: '11px 12px', marginBottom: 4,
              borderRadius: 12, border: 'none', cursor: 'pointer', fontSize: 15, fontWeight: 800, color: T.white, textAlign: 'left',
              background: tab === t.key ? 'linear-gradient(100deg, rgba(0,230,118,0.16), rgba(139,92,246,0.14))' : 'transparent',
              boxShadow: tab === t.key ? `inset 0 0 0 1px ${T.glassLineHi}` : 'none' }}>
              <span style={{ width: 20, textAlign: 'center', color: tab === t.key ? T.cyan : T.muted }}>{t.icon}</span>{t.label}
              {t.key === 'picks' && slip.length ? <span style={{ marginLeft: 'auto', fontSize: 12, color: T.cyan }}>{slip.length}</span> : null}
            </button>
          ))}
        </aside>
        <div style={{ flex: 1, minWidth: 0 }}>
          {header}
          <main style={{ padding: '18px 26px 60px', maxWidth: 1500 }}>{body}</main>
        </div>
      </div>
    )
  }

  return (
    <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font }}>
      {header}
      <main style={{ padding: `14px 14px calc(96px + ${SAFE_BOTTOM})`, maxWidth: 680, margin: '0 auto' }}>{body}</main>
      <nav style={{ position: 'fixed', left: 0, right: 0, bottom: 0, zIndex: 30, paddingBottom: SAFE_BOTTOM,
                    background: 'rgba(5,7,13,0.92)', backdropFilter: 'blur(14px)', WebkitBackdropFilter: 'blur(14px)',
                    borderTop: `1px solid ${T.glassLine}` }}>
        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${TABS.length}, 1fr)`, maxWidth: 680, margin: '0 auto' }}>
          {TABS.map(t => {
            const on = tab === t.key && !openRow
            return (
              <button key={t.key} onClick={() => { setTab(t.key); setOpen(null) }} style={{
                padding: '10px 0 9px', background: 'none', border: 'none', cursor: 'pointer', color: on ? T.white : T.muted2,
                display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3, position: 'relative' }}>
                <span style={{ fontSize: 17, color: on ? T.cyan : T.muted2, textShadow: on ? '0 0 14px rgba(34,211,238,0.7)' : 'none' }}>{t.icon}</span>
                <span style={{ fontSize: 11, fontWeight: 800 }}>{t.label}</span>
                {t.key === 'picks' && slip.length ? (
                  <span style={{ position: 'absolute', top: 6, right: '26%', minWidth: 16, height: 16, borderRadius: 8, fontSize: 10,
                                 fontWeight: 900, background: grad(G.cta, 100), color: '#04110A', display: 'flex',
                                 alignItems: 'center', justifyContent: 'center' }}>{slip.length}</span>
                ) : null}
              </button>
            )
          })}
        </div>
      </nav>
    </div>
  )
}
