// ── PROJECTIONS FOR THE NEW SPORTS (FREEZE_LOG 107) ───────────────────────────
// Operator 11/24: "projection logic used in tennis nfl and nba need to be used
// for every sport present catered to the given sport or esport" — shown to
// members as each model passes its backtest. Tennis, NBA and NFL keep the
// classic tool (mobile/ProjectionsTab.jsx); every other live sport lands here:
// pick a player, a market and the line, and the sport's model answers with our
// number (the fair line), the lean, the calibrated chance, the edge, the
// inputs it used and the recent games against the line. "Full projection" on a
// prop page hands its player / market / line / opponent in and runs it.
import { useEffect, useMemo, useRef, useState } from 'react'
import { T } from '../mobile/theme'
import { fmtLine, projectModel, searchModelPlayers } from './data'
import { EmptyState, Glass, Pills, Ring, Section, SideTag } from './ui'
import { LEAN, tint, useTheme } from './sportTheme'

// what the drivers are called on screen; unknown keys show as they come
const DRIVER_LABEL = {
  kpr_avg: 'Kills / round', kpr_eff: 'Kills / round (with form)', opp_factor: 'Opponent factor',
  p_map: 'Map-win chance', exp_rounds_map: 'Expected rounds / map', role: 'Role', hs_pct: 'Headshot %',
  maps_sample: 'Maps in sample', opp_elo: 'Opponent rating', team_elo: 'Team rating', ref_elo: 'Usual opponent rating',
  toi: 'Time on ice', minutes: 'Minutes', pace: 'Pace factor', opp: 'Opponent factor', rate: 'Rate',
  win_ratio: 'Kill rate on won maps (×)', loss_ratio: 'Kill rate on lost maps (×)', q_round: 'Round-win chance',
  dispersion: 'Spread (variance / mean)',
}
// inputs that are internal or superseded (CS2 v1 uses ratings, not ranks)
const HIDE = new Set(['ref_rank', 'team_rank', 'opp_rank', 'map_probs'])
const PCT = new Set(['p_map', 'hs_pct', 'q_round'])
const fmtDriver = (k, v) => {
  if (v == null || typeof v === 'object' || HIDE.has(k)) return null
  if (typeof v === 'number') {
    if (PCT.has(k)) return `${Math.round(v * 100)}%`
    return Math.abs(v) >= 100 ? String(Math.round(v)) : String(Math.round(v * 1000) / 1000)
  }
  return String(v)
}

function Bars({ games, line }) {
  const vals = (games || []).slice(0, 12).reverse()
  if (!vals.length) return null
  const max = Math.max(...vals.map(g => g.value), line || 0, 1)
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 6, height: 120, padding: '6px 2px 0' }}>
      {vals.map((g, i) => {
        const over = line != null && g.value > line
        return (
          <div key={i} title={`${g.date} vs ${g.opponent || '—'}: ${g.value}`} style={{ flex: 1, minWidth: 0, textAlign: 'center' }}>
            <div style={{ fontSize: 10.5, color: T.muted, marginBottom: 3 }}>{g.value}</div>
            <div style={{ height: Math.max(4, (g.value / max) * 88), borderRadius: '4px 4px 0 0',
                          background: line == null ? T.muted : over ? LEAN.over : LEAN.under, opacity: 0.9 }} />
            <div style={{ fontSize: 9.5, color: T.muted2, marginTop: 3, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {(g.opponent || '').slice(0, 8)}
            </div>
          </div>
        )
      })}
    </div>
  )
}

export default function ModelProject({ sport, label, markets, prefill }) {
  const th = useTheme()
  const [player, setPlayer] = useState('')
  const [market, setMarket] = useState(markets?.[0]?.key || '')
  const [line, setLine] = useState('')
  const [opponent, setOpponent] = useState('')
  const [sugg, setSugg] = useState([])
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const ran = useRef(null)

  const run = async (p = { player, market, line, opponent }, manual = true) => {
    if (!p.player || !p.market) return
    setBusy(true); setErr(null); setSugg([])
    try {
      const ln = p.line === '' || p.line == null ? null : Number(p.line)
      const d = await projectModel(sport, { player: p.player, market: p.market, line: Number.isFinite(ln) ? ln : null,
                                            opponent: p.opponent || undefined, team: p.team || undefined }, manual)
      if (d?.error === 'timeout') setErr('The model took too long — try again in a moment.')
      else if (!d || d.projection == null) setErr('No projection: the player was not found or has too little history.')
      setRes(d && d.projection != null ? d : null)
    } catch (e) {
      setErr(e?.response?.status === 429 ? 'One manual projection every couple of minutes — try again shortly.'
        : 'The model did not answer — try again.')
      setRes(null)
    } finally {
      setBusy(false)
    }
  }

  // "Full projection" from a prop page: fill the form and run it once
  useEffect(() => {
    if (!prefill || prefill.sport !== sport || ran.current === prefill._at) return
    ran.current = prefill._at
    const p = { player: prefill.player || '', market: prefill.market || market, line: prefill.line ?? '',
                opponent: prefill.opponent || '', team: prefill.team || '' }
    setPlayer(p.player); setMarket(p.market); setLine(p.line === '' ? '' : String(p.line)); setOpponent(p.opponent)
    run(p, false)
  }, [prefill, sport]) // eslint-disable-line react-hooks/exhaustive-deps

  // player suggestions as the name is typed
  useEffect(() => {
    if (!player || player.length < 2 || res?.player === player) return undefined
    const ac = new AbortController()
    const id = setTimeout(() => {
      searchModelPlayers(sport, player, ac.signal).then(setSugg).catch(() => {})
    }, 250)
    return () => { clearTimeout(id); ac.abort() }
  }, [player, sport, res?.player])

  const shown = player && player.length >= 2 && res?.player !== player ? sugg : []
  const drivers = useMemo(() => Object.entries(res?.drivers || {})
    .map(([k, v]) => [DRIVER_LABEL[k] || k, fmtDriver(k, v)]).filter(([, v]) => v != null).slice(0, 14), [res])

  if (!markets?.length) {
    return <EmptyState title={`No ${label || sport} model yet`}
                       hint="Projections appear here once this sport's model passes its backtest." />
  }
  const leanSide = res?.lean ? res.lean.toLowerCase() : null
  const conf = res?.confidence != null ? res.confidence / 100 : null
  const input = { background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLine}`, borderRadius: 12,
                  padding: '11px 12px', color: T.white, fontSize: 14, outline: 'none', width: '100%', boxSizing: 'border-box' }

  return (
    <div style={{ maxWidth: 860 }}>
      <Glass style={{ padding: 16 }}>
        <div style={{ fontSize: 12, color: T.muted, marginBottom: 10 }}>
          {label || sport} projection — our model's number for any player, market and line.
        </div>
        <div style={{ position: 'relative' }}>
          <input value={player} onChange={e => setPlayer(e.target.value)} placeholder="Player" style={input}
                 onKeyDown={e => { if (e.key === 'Enter') run() }} />
          {shown.length ? (
            <div style={{ position: 'absolute', zIndex: 5, left: 0, right: 0, top: 46, background: '#0B1019',
                          border: `1px solid ${T.glassLine}`, borderRadius: 12, overflow: 'hidden' }}>
              {shown.slice(0, 8).map(s => (
                <button key={s.id || s.name} onClick={() => { setPlayer(s.name); setSugg([]) }} style={{
                  display: 'block', width: '100%', textAlign: 'left', padding: '10px 12px', background: 'transparent',
                  border: 'none', borderBottom: `1px solid ${T.glassLine}`, color: T.white, cursor: 'pointer', fontSize: 14 }}>
                  {s.name} <span style={{ color: T.muted2, fontSize: 12 }}>{s.team || ''}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <div style={{ marginTop: 10 }}>
          <Pills size="sm" options={markets} value={market} onChange={setMarket} />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1.4fr) auto', gap: 8, marginTop: 10 }}>
          <input value={line} onChange={e => setLine(e.target.value)} placeholder="Line" inputMode="decimal" style={input} />
          <input value={opponent} onChange={e => setOpponent(e.target.value)} placeholder="Opponent (optional)" style={input} />
          <button disabled={busy || !player || !market} onClick={() => run()} style={{
            padding: '0 18px', borderRadius: 12, border: 'none', cursor: busy ? 'default' : 'pointer', fontWeight: 900,
            fontSize: 14, background: th.primary, color: th.on, opacity: busy || !player ? 0.6 : 1 }}>
            {busy ? 'Projecting…' : 'Project'}
          </button>
        </div>
        {err ? <div style={{ marginTop: 10, color: T.muted, fontSize: 13 }}>{err}</div> : null}
      </Glass>

      {res ? (
        <>
          <Glass style={{ padding: 16, marginTop: 14, position: 'relative', overflow: 'hidden' }} glow={th.primary}>
            <div style={{ position: 'absolute', inset: 0, background: `radial-gradient(120% 80% at 100% 0%, ${tint(th.primary, 0.14)}, transparent 60%)`, pointerEvents: 'none' }} />
            <div style={{ display: 'flex', alignItems: 'center', gap: 14, position: 'relative' }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 900, fontSize: 20 }}>{res.player}</div>
                <div style={{ color: T.muted, fontSize: 13, marginTop: 2 }}>
                  {[res.team, res.opponent ? `vs ${res.opponent}` : null, res.market_label || res.market].filter(Boolean).join(' · ')}
                </div>
              </div>
              {conf != null ? (
                <Ring value={conf} size={66} stroke={6}>
                  <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 20, lineHeight: 1 }}>{Math.round(conf * 100)}</span>
                  <span style={{ fontSize: 9, color: T.muted, letterSpacing: 0.8 }}>CONF</span>
                </Ring>
              ) : null}
            </div>
            <div style={{ display: 'flex', alignItems: 'flex-end', gap: 18, marginTop: 16, flexWrap: 'wrap', position: 'relative' }}>
              <div>
                <div style={{ fontSize: 10.5, color: T.muted, letterSpacing: 1.2, fontWeight: 700 }}>BASELINE</div>
                <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 38, lineHeight: 1,
                              color: leanSide === 'under' ? LEAN.under : leanSide === 'over' ? LEAN.over : T.white }}>
                  {fmtLine(res.projection)}
                </div>
              </div>
              {res.line != null ? (
                <div>
                  <div style={{ fontSize: 10.5, color: T.muted, letterSpacing: 1.2, fontWeight: 700 }}>LINE</div>
                  <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 28, lineHeight: 1 }}>{fmtLine(res.line)}</div>
                </div>
              ) : null}
              {leanSide ? <SideTag side={leanSide} /> : null}
              {res.edge != null ? (
                <div style={{ fontSize: 13, color: T.muted }}>edge <b style={{ color: res.edge > 0 ? LEAN.over : LEAN.under }}>
                  {res.edge > 0 ? '+' : ''}{res.edge.toFixed(1)}</b></div>
              ) : null}
              {res.p_over != null ? (
                <div style={{ fontSize: 13, color: T.muted }}>P(over) <b style={{ color: T.white }}>{Math.round(res.p_over * 100)}%</b></div>
              ) : null}
            </div>
          </Glass>

          {res.games?.length ? (
            <Section title="Recent games">
              <Glass style={{ padding: 12 }}><Bars games={res.games} line={res.line} /></Glass>
            </Section>
          ) : null}

          {drivers.length ? (
            <Section title="What the model used">
              <Glass style={{ padding: 6 }}>
                {drivers.map(([k, v]) => (
                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', padding: '8px 10px',
                                        borderBottom: `1px solid ${T.glassLine}`, fontSize: 13.5 }}>
                    <span style={{ color: T.muted }}>{k}</span><b style={{ color: T.white }}>{v}</b>
                  </div>
                ))}
                <div style={{ fontSize: 11.5, color: T.muted2, padding: '8px 10px' }}>
                  Model {res.model_version}. The number shown is the fair line: the over and the under are equally likely there.
                </div>
              </Glass>
            </Section>
          ) : null}
        </>
      ) : null}
    </div>
  )
}
