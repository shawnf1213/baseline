import { useEffect, useMemo, useState } from 'react'
import { T, useIsWide } from './theme'
import { Spinner, sideTone } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { TeamMark } from './nflviz'
import HitChart from './HitChart'
import { NbaDrivers, NflDrivers } from './drivers'
import { NBA_PROP_LABEL, NFL_PROP_LABEL } from './teamdata'
import { ordinal } from './data'
import { fetchNbaLog, fetchNbaHistory, fetchNbaMatchup, fetchNbaH2h, projectNba,
         fetchNflHistory, fetchNflH2h, projectNfl } from '../utils/api'
import { SlipAdd } from './SlipSheet'
import { teamLeg } from './useSlip'
import { gameTime } from './games'

// ── THE PROP PAGE (website revamp, 2026-10-21) ───────────────────────────────
// Operator: "this whole websites setup compared to ours looks like real
// analysis". One player, one prop, everything that bears on it on one screen:
// the call and our number in the header, every recent game against the line,
// hit rates over each window, the books' lines, and the opponent's defence
// beside it. NBA first; tennis and NFL take the same layout.

const one = (x) => (typeof x === 'number' ? x.toFixed(1) : '—')
const RANGES = [
  { key: 'L5', label: 'L5' }, { key: 'L10', label: 'L10' }, { key: 'L20', label: 'L20' },
  { key: 'CUR', label: '26/27' }, { key: 'PREV', label: '25/26' }, { key: 'H2H', label: 'H2H' },
]
const POS_WORD = { G: 'guards', F: 'forwards', C: 'centers' }

const label = { fontFamily: T.cond, fontWeight: 700, fontSize: 10, letterSpacing: 1.2,
                textTransform: 'uppercase', color: T.muted2 }
const panel = { padding: 14, marginBottom: T.s2, background: '#0f0f0f', border: `1px solid ${T.glassLine}`,
                borderRadius: 14, boxShadow: 'none' }

function Tile({ k, v, tone, sub }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={label}>{k}</div>
      <div style={{ fontSize: 20, fontWeight: 800, color: tone || T.white, lineHeight: 1.15,
                    fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>{v}</div>
      {sub ? <div style={{ color: T.muted2, fontSize: 10.5, whiteSpace: 'nowrap' }}>{sub}</div> : null}
    </div>
  )
}

function Rk({ r, of = 30 }) {
  if (!r) return <span style={{ color: T.muted2 }}>—</span>
  const c = r <= of / 3 ? T.red : r > of - of / 3 ? T.green : T.white
  return <b style={{ color: c, fontVariantNumeric: 'tabular-nums' }}>{ordinal(r)}</b>
}

function rate(vals, line) {
  if (typeof line !== 'number' || !vals.length) return null
  const o = vals.filter(v => v > line).length
  return { o, n: vals.length, pct: Math.round((o / vals.length) * 100) }
}

const shortDate = (d) => {
  const [, m, dd] = String(d || '').split('-')
  return m ? `${Number(m)}/${Number(dd)}` : ''
}


// ── ONE PAGE, PER-SPORT DATA ─────────────────────────────────────────────────
// What differs by sport is only where the numbers come from and what a game
// is called; the page is the same.
const shortDateOf = (d) => {
  const [, m, dd] = String(d || '').split('-')
  return m ? `${Number(m)}/${Number(dd)}` : ''
}
const ADAPT = {
  nba: {
    labels: NBA_PROP_LABEL, photo: 'nba', startKey: 'tipoff', Drivers: NbaDrivers, of: 30,
    log: (p, prop, line, sig) => fetchNbaLog(p, prop, line, 40, sig),
    h2h: (p, opp, prop, line, sig) => fetchNbaHistory(p, opp, prop, line, sig),
    project: (b) => projectNba(b),
    matchup: (opp, team, pos, sig) => fetchNbaMatchup(opp, team, pos, sig),
    meetings: (team, opp, sig) => fetchNbaH2h(team, opp, sig),
    norm: (g) => ({ value: g.value, min: g.min, wl: g.wl, date: g.game_date, matchup: g.matchup,
                    label: shortDateOf(g.game_date), season: g.season,
                    sub: `${g.home === false ? '@' : 'vs'} ${g.opponent || String(g.matchup || '').split(/\s+(?:vs\.?|@)\s+/i).pop()}` }),
    order: (gs) => gs,
    seasonLabel: (s) => (s && s.length >= 7 ? `${s.slice(2, 4)}/${s.slice(-2)}` : s || ''),
  },
  nfl: {
    labels: NFL_PROP_LABEL, photo: 'nfl', startKey: 'kickoff', Drivers: NflDrivers, of: 32,
    log: (p, prop, line, sig) => fetchNflHistory(p, null, prop, line, sig),
    h2h: (p, opp, prop, line, sig) => fetchNflHistory(p, opp, prop, line, sig),
    project: (b) => projectNfl(b),
    matchup: null,
    meetings: (team, opp, sig) => fetchNflH2h(team, opp, sig),
    norm: (g) => ({ value: g.value, date: `${g.season} week ${g.week}`, matchup: `${g.team || ''} vs ${g.opponent || ''}`,
                    label: `W${g.week}`, season: String(g.season || ''), sub: `vs ${g.opponent || ''}` }),
    order: (gs) => gs.slice().sort((a, b) => ((b.season || 0) - (a.season || 0)) || ((b.week || 0) - (a.week || 0))),
    seasonLabel: (s) => s || '',
  },
}

export default function PropPage({ ctx, rows = [], book = 'prizepicks', onBack, onSwitchProp }) {
  const wide = useIsWide()
  const sport = ctx.sport === 'nfl' ? 'nfl' : 'nba'
  const A = ADAPT[sport]
  const player = ctx.player
  // His rows on the board for this slate and book, and the one this page is about.
  const slate = useMemo(() => ctx.slate_date || (rows.filter(r => r.player === player)
    .map(r => r.slate_date).filter(Boolean).sort()[0]) || null, [rows, player, ctx.slate_date])
  const mine = useMemo(() => rows.filter(r => r.player === player && r.slate_date === slate
                                           && (!r.book || r.book === book))
    .sort((a, b) => (b.confidence || 0) - (a.confidence || 0)), [rows, player, slate, book])
  const prop = ctx.prop || mine[0]?.prop_type || 'pts'
  const row = mine.find(r => r.prop_type === prop) || null
  const other = rows.find(r => r.player === player && r.slate_date === slate && r.prop_type === prop
                               && r.book && r.book !== book) || null
  const line = typeof row?.line === 'number' ? row.line : (typeof ctx.line === 'number' ? ctx.line : null)
  const team = row?.team || ctx.team || ''
  const opponent = row?.opponent || ctx.opponent || ''
  const position = row?.position || ctx.position || ''

  const [log, setLog] = useState(null)
  const [h2h, setH2h] = useState(null)
  const [mu, setMu] = useState(null)
  const [meet, setMeet] = useState(null)
  const [res, setRes] = useState(null)
  const [range, setRange] = useState('L10')

  useEffect(() => {
    const c = new AbortController()
    setLog(null); setH2h(null); setRes(null)
    A.log(player, prop, line, c.signal).then(setLog).catch(() => setLog({ games: [] }))
    if (opponent) A.h2h(player, opponent, prop, line, c.signal).then(setH2h).catch(() => setH2h({ games: [] }))
    A.project({ player, prop, line, team: team || undefined, position: position || undefined })
      .then(setRes).catch(() => setRes({}))
    return () => c.abort()
  }, [A, player, prop, line, opponent, team, position])

  useEffect(() => {
    if (!opponent) return undefined
    const c = new AbortController()
    if (A.matchup) A.matchup(opponent, team, position, c.signal).then(setMu).catch(() => setMu({ ready: false }))
    if (team) A.meetings(team, opponent, c.signal).then(setMeet).catch(() => setMeet(null))
    return () => c.abort()
  }, [A, opponent, team, position])

  const games = useMemo(() => A.order(log?.games || []).filter(g => typeof g.value === 'number').map(A.norm), [A, log])
  const seasons = useMemo(() => [...new Set(games.map(g => g.season).filter(Boolean))].sort().reverse(), [games])
  const pick = (key) => {
    if (key === 'L5') return games.slice(0, 5)
    if (key === 'L10') return games.slice(0, 10)
    if (key === 'L20') return games.slice(0, 20)
    if (key === 'CUR') return games.filter(g => g.season === seasons[0])
    if (key === 'PREV') return games.filter(g => g.season === seasons[1])
    return A.order(h2h?.games || []).filter(g => typeof g.value === 'number').map(A.norm)
  }
  const rates = Object.fromEntries(RANGES.map(r => [r.key, rate(pick(r.key).map(g => g.value), line)]))
  const shown = pick(range).slice().reverse()
  const l10 = games.slice(0, 10).map(g => g.value)
  const avg10 = l10.length ? l10.reduce((a, b) => a + b, 0) / l10.length : null
  const last5 = games.slice(0, 5).map(g => g.value)
  const prior = games.slice(5, 20).map(g => g.value)
  const mean = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null)

  const proj = typeof res?.projection === 'number' ? res.projection
    : typeof row?.model_projection === 'number' ? row.model_projection : null
  const lean = String(res?.lean || row?.lean || '').toUpperCase()
  const st = sideTone(lean)
  const rawConf = typeof row?.confidence === 'number' ? row.confidence
    : typeof res?.confidence === 'number' ? res.confidence : null
  const conf = rawConf != null && rawConf <= 1 ? rawConf * 100 : rawConf
  const edge = proj != null && line != null ? proj - line : null
  const pOver = typeof res?.p_over === 'number' ? res.p_over : null
  const propName = A.labels[prop] || prop
  const leg = row ? teamLeg({ player, propType: propName, line: row.line, projection: proj, confidence: conf,
                              edge, _pick: row }, sport, book) : null

  const header = (
    <div style={{ ...panel, padding: '14px 16px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: wide ? 'nowrap' : 'wrap' }}>
        <PlayerPhoto name={player} size={60} sport={A.photo} />
        <div style={{ minWidth: 0, flex: wide ? '0 0 220px' : '1 1 auto' }}>
          <div style={{ fontSize: 22, fontWeight: 800, color: T.white, lineHeight: 1.1 }}>{player}</div>
          <div style={{ color: T.muted, fontSize: 12.5, marginTop: 3 }}>
            {[team, position, opponent ? `${res?.home === false ? '@' : res?.home ? 'vs' : 'vs'} ${opponent}` : '',
              gameTime(row?.[A.startKey] || ctx.tipoff)].filter(Boolean).join(' · ')}
          </div>
        </div>
        <div style={{ flex: 1, display: 'grid', gap: 14,
                      gridTemplateColumns: wide ? 'repeat(6, minmax(0, 1fr))' : 'repeat(3, minmax(0, 1fr))',
                      width: wide ? 'auto' : '100%' }}>
          <Tile k="Proj" v={one(proj)} tone={st.tone} sub={lean || ' '} />
          <Tile k="Line" v={line ?? '—'} sub={book === 'underdog' ? 'Underdog' : 'PrizePicks'} />
          <Tile k="Edge" v={edge != null ? `${edge > 0 ? '+' : ''}${edge.toFixed(1)}` : '—'} tone={st.tone} />
          <Tile k="Conf" v={conf != null ? Math.round(conf) : '—'} sub={pOver != null ? `P(over) ${Math.round(pOver * 100)}%` : ' '} />
          <Tile k="L10 avg" v={one(avg10)} />
          <Tile k="Over L10" v={rates.L10 ? `${rates.L10.o}/${rates.L10.n}` : '—'}
                tone={rates.L10 ? (rates.L10.pct >= 60 ? T.green : rates.L10.pct <= 40 ? T.red : T.white) : T.white}
                sub={rates.L10 ? `${rates.L10.pct}%` : ' '} />
        </div>
        {leg ? <SlipAdd leg={leg} size={34} /> : null}
      </div>
    </div>
  )

  const propTabs = mine.length > 1 ? (
    <div className="no-scrollbar" style={{ display: 'flex', gap: 4, overflowX: 'auto', marginBottom: T.s2 }}>
      {mine.map(r => {
        const on = r.prop_type === prop
        return (
          <button key={`${r.prop_type}-${r.line}`} onClick={() => onSwitchProp?.(r.prop_type)} style={{
            flexShrink: 0, minHeight: 34, padding: '0 12px', borderRadius: 9, cursor: 'pointer', whiteSpace: 'nowrap',
            border: `1px solid ${on ? `${T.green}66` : T.glassLine}`,
            background: on ? 'rgba(0,230,118,0.10)' : 'rgba(255,255,255,0.03)',
            color: on ? T.white : T.muted, fontSize: 12.5, fontWeight: on ? 700 : 500,
          }}>
            {A.labels[r.prop_type] || r.prop_type} <span style={{ color: T.muted2 }}>{r.line}</span>
          </button>
        )
      })}
    </div>
  ) : null

  const chart = (
    <div style={panel}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8, flexWrap: 'wrap' }}>
        <span style={{ ...label, fontSize: 11 }}>{propName} · last games</span>
        <span style={{ flex: 1 }} />
        <div className="no-scrollbar" style={{ display: 'flex', gap: 4, overflowX: 'auto' }}>
          {RANGES.map(r0 => {
            const r = r0.key === 'CUR' ? { ...r0, label: A.seasonLabel(seasons[0]) || r0.label }
              : r0.key === 'PREV' ? { ...r0, label: A.seasonLabel(seasons[1]) || r0.label } : r0
            const rr = rates[r.key]
            const on = range === r.key
            const tone = !rr ? T.muted2 : rr.pct >= 60 ? T.green : rr.pct <= 40 ? T.red : T.white
            return (
              <button key={r.key} onClick={() => setRange(r.key)} disabled={!rr} style={{
                flexShrink: 0, padding: '4px 9px', borderRadius: 8, cursor: rr ? 'pointer' : 'default',
                border: `1px solid ${on ? T.glassLineHi : 'transparent'}`,
                background: on ? 'rgba(255,255,255,0.08)' : 'transparent', textAlign: 'center',
              }}>
                <div style={{ fontSize: 10.5, color: T.muted2, fontWeight: 600 }}>{r.label}</div>
                <div style={{ fontSize: 13, fontWeight: 800, color: tone, fontVariantNumeric: 'tabular-nums' }}>
                  {rr ? `${rr.pct}%` : '—'}
                </div>
              </button>
            )
          })}
        </div>
      </div>
      {!log ? <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><Spinner /></div>
        : <HitChart games={shown} line={line} proj={proj} projTone={st.tone} />}
      {rates[range] ? (
        <div style={{ color: T.muted, fontSize: 12, marginTop: 6 }}>
          Over {line} in <b style={{ color: T.white }}>{rates[range].o} of {rates[range].n}</b>
          {range === 'H2H' && opponent ? ` against ${opponent}` : ''}.
        </div>
      ) : null}
    </div>
  )

  const trendTxt = last5.length >= 3 && prior.length >= 5 ? (() => {
    const a = mean(last5), b = mean(prior)
    const dir = a > b + 0.05 ? 'up' : a < b - 0.05 ? 'down' : 'level'
    return `${one(a)} a game over his last ${last5.length}, ${dir === 'level' ? 'level with' : `${dir} from`} ${one(b)} in the ${prior.length} before.`
  })() : null
  const minutes5 = mean(games.slice(0, 5).map(g => g.min).filter(v => typeof v === 'number'))

  const detail = (
    <div style={{ display: 'grid', gap: T.s2, gridTemplateColumns: wide ? 'repeat(2, minmax(0, 1fr))' : '1fr',
                  alignItems: 'start' }}>
      <div>
        <div style={panel}>
          <div style={{ ...label, marginBottom: 6 }}>Recent trend</div>
          <div style={{ color: T.white, fontSize: 13.5 }}>{trendTxt || 'Not enough games yet.'}</div>
          {minutes5 != null ? <div style={{ color: T.muted, fontSize: 12, marginTop: 4 }}>{one(minutes5)} minutes a game over his last 5.</div> : null}
        </div>
        <div style={panel}>
          <div style={{ ...label, marginBottom: 6 }}>Lines</div>
          {[[book, row], [other?.book, other]].filter(([, r]) => r).map(([b, r]) => {
            const t = sideTone(String(r.lean || '').toUpperCase())
            return (
              <div key={b} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 0',
                                    borderTop: `1px solid ${T.glassLine}`, fontSize: 13 }}>
                <span style={{ flex: 1, color: T.white, fontWeight: 600 }}>{b === 'underdog' ? 'Underdog' : 'PrizePicks'}</span>
                <span style={{ color: T.white, fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>{r.line}</span>
                <span style={{ color: t.tone, fontWeight: 800, fontFamily: T.cond, letterSpacing: 0.5, minWidth: 52, textAlign: 'right' }}>
                  {String(r.lean || '').toUpperCase() || '—'}
                </span>
              </div>
            )
          })}
        </div>
      </div>
      <div>
        {res && res.drivers ? <A.Drivers res={res} opponent={opponent} />
          : <div style={panel}><Spinner size={18} /></div>}
      </div>
    </div>
  )

  // NFL: the defence's rank on this prop's stat (the projection carries it,
  // from the same table the board uses) and the clubs' meetings.
  const orank = res?.opponent_rank || null
  const nflMatchup = (
    <div>
      <div style={panel}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
          {opponent ? <TeamMark abbr={opponent} size={34} /> : null}
          <div style={{ flex: 1 }}>
            <div style={{ color: T.white, fontWeight: 800, fontSize: 15 }}>{opponent || 'Opponent'} defense</div>
            <div style={{ color: T.muted2, fontSize: 11 }}>Rank of {orank?.of || 32} · 1st allows the least</div>
          </div>
        </div>
        {!res ? <Spinner size={18} /> : orank?.rank ? (
          <>
            <div style={{ display: 'flex', padding: '6px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
              <span style={{ flex: 1, color: T.white }}>{propName} allowed
                {typeof orank.raw === 'number' ? <span style={{ color: T.muted2 }}> {one(orank.raw)} {orank.raw_label || '/g'}</span> : null}</span>
              <Rk r={orank.rank} of={orank.of || 32} />
            </div>
            <div style={{ display: 'flex', padding: '6px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
              <span style={{ flex: 1, color: T.white }}>Effect on his rate</span>
              <b style={{ color: (res.opponent_factor || 1) > 1.005 ? T.green : (res.opponent_factor || 1) < 0.995 ? T.red : T.white }}>
                ×{(res.opponent_factor || 1).toFixed(2)}</b>
            </div>
          </>
        ) : <div style={{ color: T.muted2, fontSize: 12 }}>No defensive rating for this opponent.</div>}
      </div>
      {meet?.meetings?.length ? (
        <div style={panel}>
          <div style={{ ...label, marginBottom: 6 }}>Past meetings{meet.total ? ` · ${meet.a_wins}-${meet.b_wins}${meet.ties ? `-${meet.ties}` : ''}` : ''}</div>
          {meet.meetings.slice().reverse().slice(0, 6).map((m, i) => {
            const won = m.winner === meet.team_a
            return (
              <div key={i} style={{ display: 'flex', gap: 8, padding: '5px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
                <span style={{ color: T.muted2, minWidth: 64 }}>{m.season} W{m.week}</span>
                <span style={{ flex: 1, color: T.white }}>{m.away} @ {m.home}</span>
                <span style={{ color: m.winner == null ? T.white : won ? T.green : T.red, fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>
                  {m.away_score}-{m.home_score}
                </span>
              </div>
            )
          })}
        </div>
      ) : null}
    </div>
  )

  const stats = mu?.stats || {}
  const posWord = POS_WORD[mu?.position] || ''
  const matchup = (
    <div>
      <div style={panel}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
          {opponent ? <TeamMark abbr={opponent} size={34} sport="nba" /> : null}
          <div style={{ flex: 1 }}>
            <div style={{ color: T.white, fontWeight: 800, fontSize: 15 }}>{opponent || 'Opponent'} defense</div>
            <div style={{ color: T.muted2, fontSize: 11 }}>Rank of 30 · 1st allows the least · per 100 possessions</div>
          </div>
        </div>
        {!mu ? <Spinner size={18} /> : !mu.ready ? (
          <div style={{ color: T.muted2, fontSize: 12 }}>Defensive ranks are not available for this game yet.</div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr auto auto', columnGap: 14, rowGap: 0, fontSize: 12.5 }}>
            <span style={label}>Stat</span>
            <span style={{ ...label, textAlign: 'right' }}>{posWord ? `vs ${mu.position}` : ''}</span>
            <span style={{ ...label, textAlign: 'right' }}>All</span>
            {[['pts', 'Points'], ['reb', 'Rebounds'], ['ast', 'Assists'], ['fg3m', '3PM']].map(([k, nm]) => {
              const s = stats[k] || {}
              return [
                <span key={`${k}a`} style={{ padding: '6px 0', borderTop: `1px solid ${T.glassLine}`, color: T.white }}>
                  {nm} <span style={{ color: T.muted2 }}>{one(s.per_game)}/g</span></span>,
                <span key={`${k}b`} style={{ padding: '6px 0', borderTop: `1px solid ${T.glassLine}`, textAlign: 'right' }}>
                  {posWord ? <Rk r={s.vs_pos_rank} /> : null}</span>,
                <span key={`${k}c`} style={{ padding: '6px 0', borderTop: `1px solid ${T.glassLine}`, textAlign: 'right' }}>
                  <Rk r={s.rank} /></span>,
              ]
            })}
          </div>
        )}
      </div>
      {mu?.shots ? (
        <div style={panel}>
          <div style={{ ...label, marginBottom: 6 }}>Shots allowed</div>
          {[['fg3a', 'Threes'], ['fg2a', 'Twos'], ['fta', 'Free throws'], ['p2', 'Two-point %']].map(([k, nm]) => (
            <div key={k} style={{ display: 'flex', padding: '5px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
              <span style={{ flex: 1, color: T.white }}>{nm}</span><Rk r={mu.shots[k]?.rank} />
            </div>
          ))}
          {mu.pace?.rank ? (
            <div style={{ display: 'flex', padding: '5px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
              <span style={{ flex: 1, color: T.white }}>Pace <span style={{ color: T.muted2 }}>{one(mu.pace.pace)}</span></span>
              <b style={{ color: T.white }}>{mu.pace.rank > 15 ? `${ordinal(31 - mu.pace.rank)} fastest` : `${ordinal(mu.pace.rank)} slowest`}</b>
            </div>
          ) : null}
        </div>
      ) : null}
      {meet?.meetings?.length ? (
        <div style={panel}>
          <div style={{ ...label, marginBottom: 6 }}>Past meetings</div>
          {meet.meetings.slice().reverse().slice(0, 5).map((m, i) => {
            const won = m.winner === meet.team_a
            return (
              <div key={i} style={{ display: 'flex', gap: 8, padding: '5px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
                <span style={{ color: T.muted2, minWidth: 40 }}>{shortDate(m.date)}</span>
                <span style={{ flex: 1, color: T.white }}>{m.matchup}</span>
                <span style={{ color: won ? T.green : T.red, fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>
                  {won ? 'W' : 'L'} {m.a_pts}-{m.b_pts ?? '?'}
                </span>
              </div>
            )
          })}
        </div>
      ) : null}
      {mu?.injuries && (mu.injuries.team?.length || mu.injuries.opponent?.length) ? (
        <div style={panel}>
          <div style={{ ...label, marginBottom: 6 }}>Injury report</div>
          {[['team', team], ['opponent', opponent]].map(([side, abbr]) => (mu.injuries[side] || []).map((e, i) => (
            <div key={`${side}-${i}`} style={{ display: 'flex', gap: 8, padding: '5px 0', borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
              <span style={{ color: T.muted2, minWidth: 34 }}>{abbr}</span>
              <span style={{ flex: 1, color: T.white }}>{e.player}</span>
              <span style={{ color: /out/i.test(e.status || '') ? T.red : T.amber, fontWeight: 700 }}>{e.status}</span>
            </div>
          )))}
        </div>
      ) : null}
    </div>
  )

  return (
    <div>
      <button onClick={onBack} style={{
        background: 'transparent', border: 'none', color: T.muted, cursor: 'pointer', padding: '0 0 10px',
        fontFamily: T.cond, fontWeight: 700, fontSize: 13, letterSpacing: 1, textTransform: 'uppercase',
      }}>← Back to props</button>
      <div style={{ display: 'grid', gap: T.s3, alignItems: 'start',
                    gridTemplateColumns: wide ? 'minmax(0, 1fr) 340px' : '1fr' }}>
        <div style={{ minWidth: 0 }}>
          {header}
          {propTabs}
          {chart}
          {detail}
        </div>
        <div style={{ minWidth: 0, position: wide ? 'sticky' : 'static', top: 120 }}>
          {sport === 'nfl' ? nflMatchup : matchup}
        </div>
      </div>
    </div>
  )
}
