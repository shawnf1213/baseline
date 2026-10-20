import { useEffect, useMemo, useState } from 'react'
import { T, SAFE_TOP } from './theme'
import { Card, SectionLabel, Empty, Spinner, sideTone, tier, TierBadge,
         SideRail, ConfBar, BigStat, tierCardStyle } from './bits'
import { TeamMark } from './nflviz'
import { GameLogChart, HitRing, FormStrip, StatPill } from './viz'
import PlayerPhoto from './PlayerPhoto'
import { fetchNbaPlayer, fetchNbaBoard } from '../utils/api'
import { NBA_PROP_LABEL, nbaValue, startLabel } from './teamdata'
import { H2HBlock, VsOpponentBlock } from './H2H'

// ── NBA PLAYER SHEET ─────────────────────────────────────────────────────────
// The NBA counterpart of NflPlayerSheet, in the same order: the game at the
// top, every prop priced on this player for it, his game log against each
// line, how he has done against TONIGHT'S opponent, the two clubs' recent
// meetings, and every time he has been posted. Tennis is the format
// (operator, 2026-10-12); this is that format on a basketball player.
//
// The game log comes from /api/nba/player (the cached stats.nba.com log,
// computed on request), the props from the board the bot published, and the
// opponent blocks from /api/nba/history and /api/nba/h2h.

const fmt = (v, nd = 1) => (typeof v === 'number' ? v.toFixed(nd) : '—')

function tally(vals, line) {
  const o = vals.filter(v => v > line).length
  const u = vals.filter(v => v < line).length
  return { o, u, p: vals.length - o - u, n: vals.length }
}

// One prop on this player, in detail — the same card PropDetail draws for
// NFL: the call, the edge against the projection, the game log against the
// line and the hit rate on our side.
function PropDetail({ r, posted, games, index = 0, onProject }) {
  const lean = String(r.lean || '').toUpperCase()
  const over = lean === 'OVER'
  const { tone, rgb } = sideTone(lean)
  const conf = typeof r.confidence === 'number' ? r.confidence : null
  const line = typeof r.line === 'number' ? r.line : null
  const played = (games || [])
    .map(g => ({ v: nbaValue(g, r.prop_type),
                 opp: String(g.matchup || '').split(/\s+(?:vs\.?|@)\s+/i).pop() || '',
                 wk: (g.game_date || '').slice(5) }))
    .filter(g => typeof g.v === 'number')
    .reverse()   // the log arrives newest first; the chart reads oldest → newest
  const vals = played.map(g => g.v)
  const all = line != null ? tally(vals, line) : null
  const avg = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null
  const hits = all ? (over ? all.o : all.u) : null
  const res = posted && posted.result

  const goProject = onProject ? () => onProject({
    sport: 'nba', player: r.player, team: r.team,
    prop: r.prop_type, line: r.line,
  }) : undefined

  return (
    <Card index={index} onClick={goProject} style={{
      padding: '13px 14px 14px 17px', marginBottom: 10,
      position: 'relative', overflow: 'hidden',
      ...tierCardStyle(conf, rgb),
    }}>
      <SideRail rgb={rgb} weight={tier(conf).weight} />

      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 14,
                       letterSpacing: 1, textTransform: 'uppercase',
                       color: T.white, flex: 1 }}>
          {NBA_PROP_LABEL[r.prop_type] || r.prop_type}
        </span>
        <TierBadge conf={conf} tone={tone} rgb={rgb} />
        {posted && posted.is_star ? <span style={{ fontSize: 13 }}>⭐</span> : null}
        {res === 'W' || res === 'L' ? (
          <span style={{ fontSize: 10.5, fontWeight: 800, padding: '2.5px 7px',
                         borderRadius: 6,
                         color: res === 'W' ? T.green : T.red,
                         background: res === 'W' ? 'rgba(0,230,118,0.14)'
                                                 : 'rgba(255,68,68,0.14)',
                         border: `1px solid ${res === 'W' ? 'rgba(0,230,118,0.5)'
                                                          : 'rgba(255,68,68,0.5)'}` }}>
            {res}{typeof posted.result_value === 'number'
              ? ` · ${posted.result_value}` : ''}
          </span>
        ) : null}
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 12,
                    marginTop: 9, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 7 }}>
          <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 25,
                         letterSpacing: 0.5, color: tone,
                         textShadow: `0 0 20px rgba(${rgb},0.4)` }}>{lean || '—'}</span>
          <span style={{ fontSize: 25, fontWeight: 800, color: T.white,
                         fontVariantNumeric: 'tabular-nums',
                         letterSpacing: -0.5 }}>{fmt(r.line)}</span>
        </div>
        <div style={{ marginLeft: 'auto' }}>
          <BigStat value={typeof r.edge === 'number'
                     ? `${r.edge > 0 ? '+' : ''}${fmt(r.edge)}` : '—'}
                   label="EDGE" proj={fmt(r.model_projection)}
                   tone={tone} rgb={rgb} />
        </div>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 9, marginTop: 9,
                    flexWrap: 'wrap' }}>
        {conf != null && (
          <>
            <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5,
                           letterSpacing: 1.1, color: T.muted2 }}>CONFIDENCE</span>
            <ConfBar conf={conf} tone={tone} max={160} />
          </>
        )}
        {typeof r.minutes === 'number' ? (
          <span style={{ marginLeft: 'auto', fontSize: 11, color: T.muted2 }}>
            <b style={{ color: T.white }}>{r.minutes.toFixed(0)}</b> min
            {r.rotation && r.rotation !== 'stable' ? ` · ${r.rotation}` : ''}
          </span>
        ) : null}
      </div>

      {played.length ? (
        <>
          <div style={{ marginTop: 13, padding: '4px 2px 0',
                        borderTop: `1px solid ${T.border}` }}>
            <div style={{ display: 'flex', justifyContent: 'space-between',
                          alignItems: 'baseline', marginTop: 9, marginBottom: 2 }}>
              <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 10,
                             letterSpacing: 1.1, color: T.muted2 }}>
                LAST {played.length} GAMES
              </span>
              <span style={{ fontSize: 10.5, color: tone, fontWeight: 700 }}>
                — — line {fmt(line)}
              </span>
            </div>
            <GameLogChart games={played} line={line} over={over} accent={tone} />
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 14,
                        marginTop: 10 }}>
            <HitRing hits={hits} n={all ? all.n : 0} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5,
                            letterSpacing: 1.1, color: T.muted2,
                            marginBottom: 5 }}>LAST 8</div>
              <FormStrip games={played} line={line} over={over} />
              {avg != null && line != null ? (
                <div style={{ marginTop: 9, fontSize: 12, color: T.muted }}>
                  <b style={{ color: T.white, fontSize: 14 }}>{avg.toFixed(1)}</b>{' '}
                  <span style={{ color: avg > line ? T.green : T.red,
                                 fontWeight: 700 }}>
                    ({avg > line ? '+' : ''}{(avg - line).toFixed(1)})
                  </span>
                </div>
              ) : null}
            </div>
          </div>
        </>
      ) : (
        <div style={{ color: T.muted2, fontSize: 11.5, marginTop: 10 }}>
          No game log for this player yet.
        </div>
      )}
    </Card>
  )
}

// Season averages from the log, as tinted wells.
function AveragesBlock({ games, usage }) {
  const avg = (k) => {
    const v = (games || []).map(g => g?.[k]).filter(x => typeof x === 'number')
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null
  }
  const rows = [
    { label: 'Minutes', value: fmt(typeof usage?.minutes === 'number' ? usage.minutes : avg('min'), 0) },
    { label: 'Points', value: fmt(avg('pts')) },
    { label: 'Rebounds', value: fmt(avg('reb')) },
    { label: 'Assists', value: fmt(avg('ast')) },
    { label: '3PM', value: fmt(avg('fg3m')) },
    { label: 'Fantasy', value: fmt(avg('nba_fantasy_pts')) },
  ]
  return (
    <div style={{ display: 'grid', gap: 7, marginBottom: 9,
                  gridTemplateColumns: 'repeat(auto-fit, minmax(104px, 1fr))' }}>
      {rows.map(s => <StatPill key={s.label} label={s.label} value={s.value} />)}
    </div>
  )
}

export default function NbaPlayerSheet({ player, rows: shellRows, posted, focusProp,
                                         onClose, onProject }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  // THE BOARD AS IT STANDS NOW (2026-10-19). The shell reads /api/nba/board
  // once, at launch; the board tab reads its own copy when it mounts. Opened
  // before the bot published a slate, the board showed Tyrese Maxey's nine
  // props while this sheet — on the launch copy — said "0 priced". It reads
  // the board itself on open, and the shell's copy is only the first paint.
  const [freshRows, setFreshRows] = useState(null)
  useEffect(() => {
    let alive = true
    fetchNbaBoard().then(d => { if (alive && Array.isArray(d?.rows)) setFreshRows(d.rows) })
      .catch(() => {})
    return () => { alive = false }
  }, [])
  const rows = freshRows || shellRows

  useEffect(() => {
    let alive = true
    if (!player || !player.player) return undefined
    setLoading(true)
    fetchNbaPlayer(player.player)
      .then(d => { if (alive) setData(d && Array.isArray(d.games) ? d : null) })
      .catch(() => { if (alive) setData(null) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [player])

  // The slate this sheet is about: the one tapped, else the player's next
  // game on the board (a search opens him with no slate at all).
  const slate = useMemo(() => {
    if (player?.slate_date) return player.slate_date
    const mine = (rows || []).filter(r => r.player === player?.player)
      .map(r => r.slate_date).filter(Boolean).sort()
    return mine[0] || null
  }, [rows, player])

  const mine = useMemo(
    () => (rows || []).filter(r => r.player === player?.player && r.slate_date === slate)
      .sort((a, b) => {
        if (focusProp) {
          const fa = a.prop_type === focusProp ? 1 : 0
          const fb = b.prop_type === focusProp ? 1 : 0
          if (fa !== fb) return fb - fa
        }
        return (b.confidence || 0) - (a.confidence || 0)
      }),
    [rows, player, slate, focusProp])

  const postedFor = useMemo(() => {
    const m = new Map()
    for (const p of (posted || [])) {
      if (p.player === player?.player) m.set(`${p.slate_date}|${p.prop_type}`, p)
    }
    return m
  }, [posted, player])

  const history = useMemo(
    () => (posted || []).filter(p => p.player === player?.player
                                  && ['W', 'L', 'PUSH'].includes(p.result))
      .sort((a, b) => String(b.slate_date).localeCompare(String(a.slate_date))),
    [posted, player])
  const rec = useMemo(() => ({
    w: history.filter(p => p.result === 'W').length,
    l: history.filter(p => p.result === 'L').length,
  }), [history])

  if (!player) return null
  const head = mine[0] || {}
  const games = (data && data.games) || []
  const usage = (data && data.usage) || {}
  const teamAbbr = head.team || player.team
    || (games[0]?.matchup ? String(games[0].matchup).split(/\s+/)[0] : '')
  const opponent = head.opponent || player.opponent || ''
  const tip = startLabel(head.tipoff || player.tipoff)
  // The lead prop decides which stat the opponent block charts.
  const lead = mine[0] || null

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 100,
      background: T.ground,
      backgroundImage:
        `radial-gradient(900px 480px at 12% -6%, ${T.green}14, transparent 62%),`
        + `radial-gradient(760px 440px at 96% 6%, ${T.blue}0F, transparent 66%)`,
      overflowY: 'auto', WebkitOverflowScrolling: 'touch',
      paddingTop: SAFE_TOP, paddingBottom: 40,
    }}>
      <div style={{ maxWidth: 760, margin: '0 auto', padding: '12px 14px' }}>
        <button onClick={onClose} style={{
          minHeight: 44, padding: '0 16px', marginBottom: 14,
          background: T.glass, color: T.white,
          border: `1px solid ${T.glassLine}`,
          borderRadius: 12, fontFamily: T.cond, fontWeight: 700, fontSize: 14,
          letterSpacing: 0.8, textTransform: 'uppercase', cursor: 'pointer',
        }}>← Back</button>

        <Card style={{ padding: '15px 16px', marginBottom: 11, position: 'relative',
                       overflow: 'hidden' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 13 }}>
            <PlayerPhoto name={player.player} size={54} sport="nba" />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 31,
                            color: T.white, letterSpacing: 0.3, lineHeight: 1.02 }}>
                {player.player}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 7,
                            marginTop: 6, flexWrap: 'wrap' }}>
                {teamAbbr ? (
                  <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 13,
                                 letterSpacing: 0.8, color: T.white }}>{teamAbbr}</span>
                ) : null}
                {opponent ? (
                  <>
                    <span style={{ color: T.muted2, fontSize: 11 }}>vs</span>
                    <span style={{ fontFamily: T.cond, fontWeight: 800,
                                   fontSize: 13, letterSpacing: 0.8,
                                   color: T.white }}>{opponent}</span>
                  </>
                ) : null}
                {tip ? (
                  <span style={{ color: T.muted2, fontSize: 11.5,
                                 paddingLeft: 4 }}>· {tip}</span>
                ) : null}
                {usage.position ? (
                  <span style={{ color: T.muted2, fontSize: 11.5 }}>· {usage.position}</span>
                ) : null}
              </div>
            </div>
            {opponent ? <TeamMark abbr={opponent} size={40} sport="nba" /> : null}
          </div>

          {rec.w + rec.l > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8,
                          marginTop: 12, paddingTop: 10,
                          borderTop: `1px solid ${T.border}` }}>
              <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 10,
                             letterSpacing: 1.1, color: T.muted2 }}>
                POSTED RECORD
              </span>
              <span style={{ fontSize: 15, fontWeight: 800, color: T.white,
                             fontVariantNumeric: 'tabular-nums' }}>
                {rec.w}<span style={{ color: T.muted2 }}>-</span>{rec.l}
              </span>
              <span style={{ fontSize: 12, fontWeight: 700,
                             color: rec.w > rec.l ? T.green : T.red }}>
                {Math.round((rec.w / (rec.w + rec.l)) * 100)}%
              </span>
            </div>
          )}
        </Card>

        {loading && (
          <div style={{ display: 'flex', justifyContent: 'center', padding: 20 }}>
            <Spinner size={20} />
          </div>
        )}

        <SectionLabel right={`${mine.length} priced`}>Props on this game</SectionLabel>
        {mine.length
          ? mine.map((r, i) => (
              <PropDetail key={`${r.prop_type}-${r.id}`} r={r} index={i}
                          posted={postedFor.get(`${r.slate_date}|${r.prop_type}`)}
                          games={games} onProject={onProject} />
            ))
          : <Empty icon="🏀" title="No priced props"
                   hint="Nothing on this player for the current board." />}

        {opponent ? (
          <>
            <SectionLabel>Against {opponent}</SectionLabel>
            <VsOpponentBlock sport="nba" player={player.player} opponent={opponent}
                             prop={lead ? lead.prop_type : 'pts'}
                             line={lead ? lead.line : null}
                             lean={lead ? lead.lean : ''} />
            {teamAbbr ? <H2HBlock sport="nba" team={teamAbbr} opponent={opponent} /> : null}
          </>
        ) : null}

        {!loading && games.length ? (
          <>
            <SectionLabel right={usage.window || `last ${games.length} games`}>
              Averages
            </SectionLabel>
            <AveragesBlock games={games} usage={usage} />
            <SectionLabel>Game log</SectionLabel>
            <Card style={{ padding: '5px 0', marginBottom: 9, overflow: 'hidden' }}>
              {games.slice(0, 12).map((g, i) => (
                <div key={i} style={{
                  display: 'flex', alignItems: 'center', gap: 10,
                  padding: '7px 13px', fontSize: 12,
                  background: i % 2 ? 'rgba(255,255,255,0.018)' : 'transparent',
                }}>
                  <span style={{ color: T.muted2, fontSize: 10.5, minWidth: 42,
                                 fontFamily: T.cond, fontWeight: 700 }}>
                    {(g.game_date || '').slice(5)}
                  </span>
                  <span style={{ color: T.muted, minWidth: 86, fontSize: 11.5,
                                 whiteSpace: 'nowrap' }}>{g.matchup}</span>
                  <span style={{ color: g.wl === 'W' ? T.green : T.red,
                                 fontWeight: 800, fontSize: 11, minWidth: 14 }}>{g.wl}</span>
                  <span style={{ color: T.white, flex: 1, textAlign: 'right',
                                 fontVariantNumeric: 'tabular-nums' }}>
                    {typeof g.min === 'number' ? `${Math.round(g.min)} min · ` : ''}
                    {g.pts ?? 0} pts · {g.reb ?? 0} reb · {g.ast ?? 0} ast
                    {typeof g.fg3m === 'number' ? ` · ${g.fg3m} 3pm` : ''}
                  </span>
                </div>
              ))}
            </Card>
          </>
        ) : null}

        {history.length > 0 && (
          <>
            <SectionLabel right={`${rec.w}-${rec.l}`}>Previously posted</SectionLabel>
            <Card style={{ padding: '5px 0', marginBottom: 9, overflow: 'hidden' }}>
              {history.map((p, i) => {
                const w = p.result === 'W'
                const tn = w ? T.green : p.result === 'L' ? T.red : T.muted2
                const st = sideTone(p.lean)
                return (
                  <div key={p.id} style={{
                    display: 'flex', alignItems: 'center', gap: 9,
                    padding: '8px 13px',
                    background: i % 2 ? 'rgba(255,255,255,0.018)' : 'transparent',
                  }}>
                    <span style={{
                      width: 20, height: 20, borderRadius: 5, flexShrink: 0,
                      display: 'flex', alignItems: 'center',
                      justifyContent: 'center', fontSize: 10, fontWeight: 800,
                      color: tn, background: `${tn}22`,
                      border: `1px solid ${tn}88`,
                    }}>{p.result}</span>
                    <span style={{ color: T.muted2, fontSize: 11, minWidth: 62,
                                   fontVariantNumeric: 'tabular-nums' }}>
                      {p.slate_date}
                    </span>
                    <span style={{ fontSize: 12.5, color: T.white, flex: 1 }}>
                      <b style={{ color: st.tone, fontFamily: T.cond,
                                  fontSize: 13, letterSpacing: 0.5 }}>
                        {(p.lean || '').toUpperCase()}
                      </b>{' '}{fmt(p.line)}{' '}
                      <span style={{ color: T.muted }}>
                        {NBA_PROP_LABEL[p.prop_type] || p.prop_type}
                      </span>
                    </span>
                    {typeof p.result_value === 'number' ? (
                      <span style={{ fontSize: 12.5, fontWeight: 800, color: tn,
                                     fontVariantNumeric: 'tabular-nums' }}>
                        {p.result_value}
                      </span>
                    ) : null}
                  </div>
                )
              })}
            </Card>
          </>
        )}
      </div>
    </div>
  )
}
