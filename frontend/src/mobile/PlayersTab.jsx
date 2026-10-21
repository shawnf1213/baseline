import { useEffect, useMemo, useState } from 'react'
import { T, useIsWide } from './theme'
import { Spinner, GlassTabs } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { TeamMark } from './nflviz'
import { mergedBoardRows, shortProp } from './data'
import { SPORT_TABS, teamBoardPlayers, NBA_PROP_LABEL, NFL_PROP_LABEL } from './teamdata'
import { useRecentPlayers } from './useRecent'
import { projectRow, cachedProjection } from './project'
import { gameTime } from './games'

// ── PLAYERS, IN THE NEW FORMAT (website revamp, 2026-10-21) ──────────────────
// Everyone on the live board for the chosen sport, as the screener draws its
// props: who, the matchup, how many props, and the player's best play with our
// confidence. A name filter on top. Tennis opens the player dashboard; NBA and
// NFL open the prop page on that best line.
const HEAD = { fontSize: 10.5, fontWeight: 700, letterSpacing: 0.8, textTransform: 'uppercase', color: T.muted2 }
const panelStyle = { background: '#0f0f0f', border: `1px solid ${T.glassLine}`, borderRadius: 14, overflow: 'hidden' }

// A tennis row's price lives in project.js, which caches on player, prop and
// line and joins anything already in flight — so when the board has queued
// these rows this asks for nothing new, and when the reader came here first
// it queues them the way the board would. Prices that land after the tab opens
// are kept here so the list re-renders as they arrive.
function useTennisPrices(rows) {
  const [landed, setLanded] = useState({})
  useEffect(() => {
    let alive = true
    for (const r of rows) {
      if (cachedProjection(r) !== undefined) continue
      projectRow(r).then(res => { if (alive) setLanded(m => ({ ...m, [r.key]: res || null })) })
    }
    return () => { alive = false }
  }, [rows])
  return landed
}

function tennisPlayers(rows, landed) {
  const m = new Map()
  for (const r of rows) {
    if (!r.player) continue
    if (!m.has(r.player)) {
      m.set(r.player, { player: r.player, tour: r.tour || '', opponent: r.opponent || '', start: r.startTs || null,
                        props: 0, best: null, pending: 0 })
    }
    const e = m.get(r.player)
    e.props += 1
    if (!e.start && r.startTs) e.start = r.startTs
    const p = landed[r.key] ?? cachedProjection(r)
    if (p === undefined) e.pending += 1
    if (p && typeof p.confidence === 'number' && typeof p.edge === 'number'
        && (!e.best || p.confidence > e.best.confidence)) {
      e.best = { label: shortProp(r.propType), line: r.line, lean: p.edge > 0 ? 'OVER' : p.edge < 0 ? 'UNDER' : '',
                 confidence: p.confidence }
    }
  }
  return [...m.values()].sort((a, b) => (b.best?.confidence || 0) - (a.best?.confidence || 0) || b.props - a.props)
}

function teamPlayers(sport, rows) {
  const labels = sport === 'nba' ? NBA_PROP_LABEL : NFL_PROP_LABEL
  return teamBoardPlayers(rows || []).map(p => {
    const b = p.best
    const conf = b && typeof b.confidence === 'number' ? (sport === 'nfl' && b.confidence <= 1 ? b.confidence * 100 : b.confidence) : null
    const t = Date.parse(p.kickoff || '')
    return { ...p, start: Number.isFinite(t) ? Math.floor(t / 1000) : null,
             best: b ? { key: b.prop_type, label: labels[b.prop_type] || b.prop_type, line: b.line,
                         lean: String(b.lean || '').toUpperCase(), confidence: conf } : null }
  })
}

function Best({ b, pending }) {
  if (!b) return <span style={{ color: T.muted2, fontSize: 12 }}>{pending ? 'pricing…' : '—'}</span>
  const lt = b.lean === 'OVER' ? T.green : b.lean === 'UNDER' ? T.red : T.muted2
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
      <span style={{ color: T.muted, fontSize: 12.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
        <b style={{ color: lt }}>{b.lean ? b.lean[0] : ''}</b> {b.line} {b.label}
      </span>
      {typeof b.confidence === 'number' ? (
        <b style={{ color: b.confidence >= 72 ? T.green : T.white, fontVariantNumeric: 'tabular-nums' }}>
          {Math.round(b.confidence)}</b>
      ) : null}
    </span>
  )
}

export default function PlayersTab({ boards, loading, onOpenPlayer, sport = 'tennis', setSport, teamData }) {
  const wide = useIsWide()
  const [q, setQ] = useState('')
  const { list: recentAll } = useRecentPlayers()
  const recent = recentAll.filter(p => (p.sport || 'tennis') === sport)
  const team = teamData?.[sport] || {}
  const isTennis = sport === 'tennis'
  const tennisRows = useMemo(() => (isTennis ? mergedBoardRows(boards) : []), [isTennis, boards])
  const landed = useTennisPrices(tennisRows)
  const all = useMemo(() => (isTennis ? tennisPlayers(tennisRows, landed) : teamPlayers(sport, team.rows)),
                      [isTennis, tennisRows, landed, sport, team.rows])
  const list = q.trim() ? all.filter(p => p.player.toLowerCase().includes(q.trim().toLowerCase())) : all
  const busy = isTennis ? loading : team.rows == null && !team.error
  const sportName = sport === 'nba' ? 'NBA' : sport === 'nfl' ? 'NFL' : 'Tennis'

  const open = (p) => (isTennis
    ? onOpenPlayer({ name: p.player, tour: p.tour })
    : onOpenPlayer({ sport, name: p.player, team: p.team, opponent: p.opponent, slate_date: p.slate_date,
                     position: p.position, tipoff: p.kickoff, prop: p.best?.key, line: p.best?.line }))
  const openRecent = (p) => onOpenPlayer(isTennis
    ? { name: p.name, id: p.id, tour: p.tour, currentRank: p.currentRank }
    : { sport, name: p.name, team: p.team })

  const matchup = (p) => (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
      {p.opponent ? (isTennis ? <PlayerPhoto name={p.opponent} size={22} ring={false} sport="tennis" />
        : <TeamMark abbr={p.opponent} size={22} sport={sport} />) : null}
      <span style={{ minWidth: 0 }}>
        <span style={{ display: 'block', color: T.white, fontSize: 12.5, fontWeight: 600, whiteSpace: 'nowrap',
                       overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {p.opponent ? (isTennis ? `vs ${p.opponent}` : `vs ${p.opponent}`) : '—'}</span>
        <span style={{ display: 'block', color: T.muted2, fontSize: 10.5 }}>{gameTime(p.start)}</span>
      </span>
    </span>
  )
  const tag = (p) => (isTennis ? p.tour : [p.team, p.position].filter(Boolean).join(' · '))

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 12, flexWrap: 'wrap' }}>
        <div style={{ flex: 1, minWidth: 180 }}>
          <h1 style={{ margin: 0, fontFamily: T.font, fontWeight: 800, fontSize: wide ? 26 : 22, color: T.white, letterSpacing: -0.3 }}>
            {sportName} Players</h1>
          <div style={{ color: T.muted, fontSize: 13, marginTop: 4 }}>{all.length} on the board</div>
        </div>
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="Filter by name" aria-label="Filter players by name"
               style={{ height: 38, minWidth: wide ? 240 : '100%', boxSizing: 'border-box', padding: '0 12px', borderRadius: 10,
                        background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLine}`, color: T.white,
                        fontSize: 16, fontFamily: T.font }} />
      </div>

      {wide ? null : (
        <GlassTabs value={sport} onChange={k => setSport?.(k)} style={{ marginBottom: 12 }} options={SPORT_TABS} />
      )}

      {recent.length > 0 ? (
        <div style={{ marginBottom: 14 }}>
          <div style={{ ...HEAD, marginBottom: 8 }}>Recently viewed</div>
          <div className="no-scrollbar" style={{ display: 'flex', gap: 8, overflowX: 'auto' }}>
            {recent.map(p => (
              <button key={p.id || p.name} onClick={() => openRecent(p)} style={{
                flexShrink: 0, display: 'flex', alignItems: 'center', gap: 8, padding: '6px 12px 6px 6px', borderRadius: 999,
                background: '#0f0f0f', border: `1px solid ${T.glassLine}`, cursor: 'pointer',
              }}>
                <PlayerPhoto id={p.id} name={p.name} size={26} ring={false} sport={sport} />
                <span style={{ color: T.white, fontSize: 12.5, fontWeight: 600, whiteSpace: 'nowrap' }}>{p.name}</span>
              </button>
            ))}
          </div>
        </div>
      ) : null}

      <div style={panelStyle}>
        {wide ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(220px, 2fr) minmax(150px, 1.2fr) 70px minmax(200px, 1.6fr) 24px',
                        gap: 10, padding: '10px 14px', borderBottom: `1px solid ${T.glassLine}` }}>
            <span style={HEAD}>Player</span><span style={HEAD}>Matchup</span><span style={HEAD}>Props</span>
            <span style={HEAD}>Best play · conf</span><span />
          </div>
        ) : null}
        {busy ? <div style={{ display: 'flex', justifyContent: 'center', padding: 36 }}><Spinner /></div>
          : !list.length ? (
            <div style={{ color: T.muted, padding: 24, textAlign: 'center' }}>
              {q ? 'No player matches that name.' : `No ${sportName} players on the board yet.`}</div>
          ) : list.map(p => (wide ? (
            <div key={p.player} onClick={() => open(p)} className="tap-press" style={{
              display: 'grid', gridTemplateColumns: 'minmax(220px, 2fr) minmax(150px, 1.2fr) 70px minmax(200px, 1.6fr) 24px',
              gap: 10, alignItems: 'center', padding: '9px 14px', cursor: 'pointer',
              borderBottom: '1px solid rgba(255,255,255,0.05)',
            }}
            onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.03)' }}
            onMouseLeave={e => { e.currentTarget.style.background = 'transparent' }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                <PlayerPhoto name={p.player} size={36} ring={false} sport={sport} />
                <span style={{ minWidth: 0 }}>
                  <span style={{ display: 'block', color: T.white, fontWeight: 700, fontSize: 14, whiteSpace: 'nowrap',
                                 overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.player}{p.posted ? ' ⭐' : ''}</span>
                  <span style={{ display: 'block', color: T.muted2, fontSize: 11 }}>{tag(p)}</span>
                </span>
              </span>
              {matchup(p)}
              <b style={{ color: T.white, fontSize: 14 }}>{p.props}</b>
              <Best b={p.best} pending={p.pending} />
              <span style={{ color: T.muted2 }}>›</span>
            </div>
          ) : (
            <div key={p.player} onClick={() => open(p)} className="tap-press" style={{
              display: 'grid', gridTemplateColumns: '40px minmax(0, 1fr) auto', gap: 10, alignItems: 'center',
              padding: '10px 12px', cursor: 'pointer', borderBottom: '1px solid rgba(255,255,255,0.05)',
            }}>
              <PlayerPhoto name={p.player} size={40} ring={false} sport={sport} />
              <span style={{ minWidth: 0 }}>
                <span style={{ display: 'flex', alignItems: 'baseline', gap: 6, minWidth: 0 }}>
                  <span style={{ color: T.white, fontWeight: 700, fontSize: 14, whiteSpace: 'nowrap', overflow: 'hidden',
                                 textOverflow: 'ellipsis' }}>{p.player}{p.posted ? ' ⭐' : ''}</span>
                  <span style={{ color: T.muted2, fontSize: 10.5, whiteSpace: 'nowrap' }}>{tag(p)}</span>
                </span>
                <span style={{ display: 'block', color: T.muted, fontSize: 12, whiteSpace: 'nowrap', overflow: 'hidden',
                               textOverflow: 'ellipsis' }}>
                  {p.opponent ? `vs ${p.opponent}` : ''}{p.start ? ` · ${gameTime(p.start)}` : ''} · {p.props} prop{p.props === 1 ? '' : 's'}
                </span>
                <span style={{ display: 'block', marginTop: 2 }}><Best b={p.best} pending={p.pending} /></span>
              </span>
              <span style={{ color: T.muted2, fontSize: 18 }}>›</span>
            </div>
          )))}
      </div>
    </div>
  )
}
