import { T } from './theme'
import { Card } from './bits'
import { Reveal } from './motion'
import { ordinal } from './data'

// ── WHAT THE NUMBER IS BUILT FROM — AT A GLANCE ──────────────────────────────
// Operator, 2026-10-21: the sentence version was "very wordy … needs to be a
// lot more brief so users can just look and grasp quickly". One row per term:
// a short label, the value, and what it did to the number as a badge
// (▲ green pushes the projection up, ▼ red pushes it down, — no change).
// Opponent ranks: 1st allows the least, coloured by matchup (red tough,
// green soft), said once in the footer.
const NBA_STAT_WORD = { pts: 'Points', reb: 'Rebounds', ast: 'Assists',
                        fg3m: '3PM', nba_fantasy_pts: 'Fantasy' }
const NBA_POS_SHORT = { G: 'G', F: 'F', C: 'C' }
const one = (x) => (typeof x === 'number' ? x.toFixed(1) : '—')
const pctWord = (x) => (typeof x === 'number' ? `${Math.round(x * 100)}%` : '—')

function Fx({ f }) {
  if (typeof f !== 'number' || Math.abs(f - 1) < 0.005) {
    return <span style={{ color: T.muted2, fontWeight: 700 }}>—</span>
  }
  const up = f > 1
  return (
    <span style={{ color: up ? T.green : T.red, fontWeight: 800, whiteSpace: 'nowrap',
                   fontVariantNumeric: 'tabular-nums' }}>
      {up ? '▲' : '▼'} {Math.abs(Math.round((f - 1) * 100))}%
    </span>
  )
}

// A defensive rank, coloured by what it means for the player.
function Rk({ r, of = 30 }) {
  if (!r) return <span style={{ color: T.muted2 }}>—</span>
  const third = of / 3
  const c = r <= third ? T.red : r > of - third ? T.green : T.white
  return <b style={{ color: c, fontVariantNumeric: 'tabular-nums' }}>{ordinal(r)}</b>
}

function FxRow({ k, children, fx }) {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '58px minmax(0, 1fr) auto',
                  alignItems: 'baseline', gap: 10, padding: '5px 0',
                  borderTop: `1px solid ${T.glassLine}`, fontSize: 12.5 }}>
      <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 10, letterSpacing: 1,
                     textTransform: 'uppercase', color: T.muted2 }}>{k}</span>
      <span style={{ color: T.white, fontVariantNumeric: 'tabular-nums', minWidth: 0 }}>{children}</span>
      <span style={{ fontSize: 12 }}>{fx === undefined ? null : <Fx f={fx} />}</span>
    </div>
  )
}

function Chip2({ k, children }) {
  return (
    <div style={{ flex: '1 1 0', minWidth: 0, padding: '7px 9px', borderRadius: 9,
                  background: 'rgba(255,255,255,0.03)', border: `1px solid ${T.glassLine}` }}>
      <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5, letterSpacing: 1,
                    textTransform: 'uppercase', color: T.muted2 }}>{k}</div>
      <div style={{ fontSize: 13, color: T.white, fontWeight: 700, marginTop: 1, whiteSpace: 'nowrap',
                    overflow: 'hidden', textOverflow: 'ellipsis' }}>{children}</div>
    </div>
  )
}

const panelTitle = {
  fontFamily: T.cond, fontWeight: 800, fontSize: 11, letterSpacing: 1.6,
  textTransform: 'uppercase', color: T.muted2, marginBottom: 8,
}
const legend = { color: T.muted2, fontSize: 10.5, marginTop: 8 }

// The net effect of the shot-type defence on his points: each shot type's
// points against what they would be without its defensive factor. Threes
// made read the 3PA term alone (the caller passes it), as Discord's card does.
function shotOppNet(sh) {
  const parts = [
    [sh.pts_from_2, (sh.opp_fg2a_factor || 1) * (sh.opp_p2_factor || 1)],
    [sh.pts_from_3, sh.opp_fg3a_factor || 1],
    [sh.pts_from_ft, sh.opp_fta_factor || 1],
  ].filter(([p]) => typeof p === 'number')
  const withD = parts.reduce((a, [p]) => a + p, 0)
  const without = parts.reduce((a, [p, f]) => a + p / f, 0)
  return without > 0 ? withD / without : 1
}

export function NbaDrivers({ res, opponent }) {
  const d = res.drivers || {}
  const stats = Object.keys(d).filter(k => d[k] && typeof d[k] === 'object')
  if (!stats.length) return null
  const comps = res.components || {}
  const ab = res.absences || {}
  const out = (ab.absent || [])
    .map(x => (typeof x === 'string' ? x : x?.player || x?.name)).filter(Boolean)
  const opp = opponent || 'OPP'
  const pos = NBA_POS_SHORT[res.position] || ''
  const pace = res.pace_rank
    ? <>{opp} {res.pace_rank > 15 ? `${ordinal(31 - res.pace_rank)} fastest` : `${ordinal(res.pace_rank)} slowest`}{' '}<Fx f={res.pace_factor} /></>
    : '—'
  return (
    <Reveal i={1}>
      <Card style={{ padding: 14, marginBottom: T.s2 }}>
        <div style={panelTitle}>What the number is built from</div>
        <div style={{ display: 'flex', gap: 6, marginBottom: 4 }}>
          <Chip2 k="Minutes">{one(res.minutes)}{res.rotation ? <span style={{ color: T.muted2, fontWeight: 500 }}> · {res.rotation}</span> : null}</Chip2>
          <Chip2 k="Pace">{pace}</Chip2>
          <Chip2 k="Out">{out.length ? out.join(', ') : 'none'}{out.length && !ab.applied ? ' (no adj.)' : ''}</Chip2>
        </div>

        {stats.map(st => {
          const dr = d[st]
          const sh = dr.shots
          const val = comps[st] ?? (stats.length === 1 ? (res.projection_mean ?? res.projection) : null)
          const showTotal = !/does not read the market/.test(String(dr.market_basis || ''))
          const mk = String(dr.market_basis || '').match(/implied ([\d.]+).*?vs ([\d.]+) season avg/)
          return (
            <div key={st} style={{ marginTop: 10 }}>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 2 }}>
                <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 13.5, letterSpacing: 1,
                               textTransform: 'uppercase', color: T.green }}>{NBA_STAT_WORD[st] || st}</span>
                {typeof val === 'number'
                  ? <span style={{ color: T.white, fontWeight: 800, fontSize: 15,
                                   fontVariantNumeric: 'tabular-nums' }}>{one(val)}</span> : null}
              </div>
              <FxRow k="Form">{one(dr.baseline)}/g · {typeof dr.per_minute === 'number' ? dr.per_minute.toFixed(2) : '—'}/min</FxRow>
              {sh ? (
                <>
                  <FxRow k="Shots">
                    2s {one(sh.fg2a)}·{pctWord(sh.p2)}{'  '}3s {one(sh.fg3a)}·{pctWord(sh.p3)}{'  '}FT {one(sh.fta)}·{pctWord(sh.pft)}
                  </FxRow>
                  <FxRow k="Opp D" fx={st === 'fg3m' ? (sh.opp_fg3a_factor || 1) : shotOppNet(sh)}>
                    3PA <Rk r={sh.opp_fg3a_rank} /> · 2PA <Rk r={sh.opp_fg2a_rank} /> · FTA <Rk r={sh.opp_fta_rank} /> · 2P% <Rk r={sh.opp_p2_rank} />
                  </FxRow>
                </>
              ) : (
                <FxRow k="Opp D" fx={dr.opponent_factor}>
                  <Rk r={dr.opponent_rank} /> of 30{dr.opponent_by_position && pos ? ` vs ${pos}` : ''}
                </FxRow>
              )}
              <FxRow k="Venue" fx={dr.home_factor}>
                {res.home == null ? '—'
                  : <>{res.home ? 'Home' : 'Away'}{typeof dr.home_avg === 'number' && typeof dr.away_avg === 'number'
                      ? <span style={{ color: T.muted }}> · {one(res.home ? dr.home_avg : dr.away_avg)} vs {one(res.home ? dr.away_avg : dr.home_avg)}</span> : null}</>}
              </FxRow>
              {typeof dr.absence_factor === 'number' && Math.abs(dr.absence_factor - 1) >= 0.005
                ? <FxRow k="Out" fx={dr.absence_factor}>teammates out</FxRow> : null}
              {showTotal ? (
                <FxRow k="Total" fx={dr.market_factor}>
                  {mk ? <>{mk[1]} <span style={{ color: T.muted }}>vs {mk[2]} avg</span></> : <span style={{ color: T.muted2 }}>no line</span>}
                </FxRow>
              ) : null}
            </div>
          )
        })}
        <div style={legend}>Opp D rank: 1st allows the least · ▲▼ = effect on the projection</div>
      </Card>
    </Reveal>
  )
}

// The football inputs, at a glance — volume, rate, the defence and the game
// script, one row each with the effect badge.
export function NflDrivers({ res }) {
  const d = res.drivers || {}
  const v = res.volume || {}
  const or = res.opponent_rank || null
  const rows = []
  if (typeof d.pass_attempts === 'number') {
    rows.push(['Volume', `${one(d.pass_attempts)} att`])
    rows.push(['Rate', `${pctWord(d.completion_pct)} comp · ${one(d.yards_per_completion)} yd/comp · ${typeof d.yards_per_attempt === 'number' ? d.yards_per_attempt.toFixed(1) : '—'} yd/att`])
  }
  if (typeof d.carries === 'number') {
    rows.push(['Volume', `${one(d.carries)} car${typeof d.carry_share === 'number' ? ` · ${pctWord(d.carry_share)} share` : ''}`])
    rows.push(['Rate', `${one(d.yards_per_carry)} yd/car`])
  }
  if (typeof d.targets === 'number') {
    rows.push(['Volume', `${one(d.targets)} tgt${typeof d.target_share === 'number' ? ` · ${pctWord(d.target_share)} share` : ''}`])
    rows.push(['Rate', [typeof d.catch_rate === 'number' ? `${pctWord(d.catch_rate)} catch` : null,
                        typeof d.yards_per_target === 'number' ? `${one(d.yards_per_target)} yd/tgt` : null]
                       .filter(Boolean).join(' · ') || '—'])
  }
  return (
    <Reveal i={1}>
      <Card style={{ padding: 14, marginBottom: T.s2 }}>
        <div style={panelTitle}>What the number is built from</div>
        {rows.map(([k, t], i) => <FxRow key={`${k}-${i}`} k={k}>{t}</FxRow>)}
        <FxRow k="Opp D" fx={res.opponent_factor}>
          {or?.rank ? <><Rk r={or.rank} of={or.of || 32} /> of {or.of || 32}{typeof or.raw === 'number'
            ? <span style={{ color: T.muted }}> · {one(or.raw)} {or.raw_label || '/g'}</span> : null}</> : '—'}
        </FxRow>
        <FxRow k="Script">
          {res.script_applied ? `${one(v.pass_att)} pass · ${one(v.rush_att)} rush (from the line)` : 'team averages (no line)'}
        </FxRow>
        <div style={legend}>Opp D rank: 1st allows the least · ▲▼ = effect on the projection</div>
      </Card>
    </Reveal>
  )
}
