// WHAT THE NUMBER IS BUILT FROM — at a glance (P6; a port of the website's
// drivers.jsx). Operator, 2026-10-21: the sentence version was "very wordy …
// needs to be a lot more brief so users can just look and grasp quickly". One
// row per term: a short label, the value, and what it did to the number as a
// badge — ▲ green pushed the projection up, ▼ red pushed it down, — no change.
// Opponent ranks: 1st allows the least, coloured by matchup (red tough, green
// soft), said once in the legend.
//
// Reads the projection's drivers, components, minutes, rotation, pace,
// absences, venue, volume, opponent rank and script terms — never
// confidence_breakdown or model_inputs, which the same response carries.
import { ReactNode } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { Fx, Panel, Rk, one, ordinal, pctOf, ps } from './PropParts'
import { F, T } from '@/theme'

const TITLE = 'What the number is built from'
const LEGEND = 'Opp D rank: 1st allows the least · ▲▼ = effect on the projection'
const NBA_STAT_WORD: Record<string, string> = {
  pts: 'Points', reb: 'Rebounds', ast: 'Assists', fg3m: '3PM', nba_fantasy_pts: 'Fantasy',
}

// A label, the value, and the effect badge when the term has one.
function FxRow({ k, children, fx }: { k: string; children: ReactNode; fx?: unknown }) {
  return (
    <View style={s.row}>
      <Text style={s.rowK}>{k}</Text>
      <Text style={[ps.cell, s.rowV]}>{children}</Text>
      {fx === undefined ? null : <Fx f={fx} />}
    </View>
  )
}

function Chip({ k, children }: { k: string; children: ReactNode }) {
  return (
    <View style={s.chip}>
      <Text style={s.chipK}>{k}</Text>
      <Text style={s.chipV} numberOfLines={1}>{children}</Text>
    </View>
  )
}

// The net effect of the shot-type defence on his points: each shot type's
// points against what they would be without its defensive factor. Threes made
// read the 3PA term alone (the caller passes it), as Discord's card does.
function shotOppNet(sh: any) {
  const parts: [number, number][] = ([
    [sh.pts_from_2, (sh.opp_fg2a_factor || 1) * (sh.opp_p2_factor || 1)],
    [sh.pts_from_3, sh.opp_fg3a_factor || 1],
    [sh.pts_from_ft, sh.opp_fta_factor || 1],
  ] as [unknown, number][]).filter((p): p is [number, number] => typeof p[0] === 'number')
  const withD = parts.reduce((a, [p]) => a + p, 0)
  const without = parts.reduce((a, [p, f]) => a + p / f, 0)
  return without > 0 ? withD / without : 1
}

// ── NBA ─────────────────────────────────────────────────────────────────────
export function NbaDrivers({ res, opponent }: { res: any; opponent?: string | null }) {
  const d = res?.drivers || {}
  const stats = Object.keys(d).filter(k => d[k] && typeof d[k] === 'object')
  if (!stats.length) return null
  const comps = res.components || {}
  const ab = res.absences || {}
  const out: string[] = (Array.isArray(ab.absent) ? ab.absent : [])
    .map((x: any) => (typeof x === 'string' ? x : x?.player || x?.name)).filter(Boolean)
  const opp = opponent || 'OPP'
  const pos = ['G', 'F', 'C'].includes(res.position) ? res.position : ''
  return (
    <Panel title={TITLE}>
      <View style={s.chips}>
        <Chip k="Minutes">
          {one(res.minutes)}{res.rotation ? <Text style={s.chipDim}> · {res.rotation}</Text> : null}
        </Chip>
        <Chip k="Pace">
          {typeof res.pace_rank === 'number' && res.pace_rank
            ? <>{opp} {res.pace_rank > 15 ? `${ordinal(31 - res.pace_rank)} fastest` : `${ordinal(res.pace_rank)} slowest`} <Fx f={res.pace_factor} /></>
            : '—'}
        </Chip>
        <Chip k="Out">{out.length ? out.join(', ') : 'none'}{out.length && !ab.applied ? ' (no adj.)' : ''}</Chip>
      </View>

      {stats.map(st => {
        const dr = d[st]
        const sh = dr.shots
        const val = comps[st] ?? (stats.length === 1 ? (res.projection_mean ?? res.projection) : null)
        const basis = String(dr.market_basis || '')
        const mk = basis.match(/implied ([\d.]+).*?vs ([\d.]+) season avg/)
        return (
          <View key={st} style={{ marginTop: 12 }}>
            <View style={s.statHead}>
              <Text style={s.statWord}>{NBA_STAT_WORD[st] || st}</Text>
              {typeof val === 'number' ? <Text style={s.statVal}>{one(val)}</Text> : null}
            </View>
            <FxRow k="Form">
              {one(dr.baseline)}/g · {typeof dr.per_minute === 'number' ? dr.per_minute.toFixed(2) : '—'}/min
            </FxRow>
            {sh ? (
              <>
                <FxRow k="Shots">
                  2s {one(sh.fg2a)}·{pctOf(sh.p2)}{'  '}3s {one(sh.fg3a)}·{pctOf(sh.p3)}{'  '}FT {one(sh.fta)}·{pctOf(sh.pft)}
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
              {res.home == null ? '—' : (
                <>
                  {res.home ? 'Home' : 'Away'}
                  {typeof dr.home_avg === 'number' && typeof dr.away_avg === 'number'
                    ? <Text style={{ color: T.muted }}> · {one(res.home ? dr.home_avg : dr.away_avg)} vs {one(res.home ? dr.away_avg : dr.home_avg)}</Text>
                    : null}
                </>
              )}
            </FxRow>
            {typeof dr.absence_factor === 'number' && Math.abs(dr.absence_factor - 1) >= 0.005
              ? <FxRow k="Out" fx={dr.absence_factor}>teammates out</FxRow> : null}
            {/does not read the market/.test(basis) ? null : (
              <FxRow k="Total" fx={dr.market_factor}>
                {mk ? <>implied {mk[1]} <Text style={{ color: T.muted }}>vs {mk[2]} avg</Text></>
                    : <Text style={{ color: T.muted2 }}>no line</Text>}
              </FxRow>
            )}
          </View>
        )
      })}
      <Text style={s.legend}>{LEGEND}</Text>
    </Panel>
  )
}

// ── NFL ─────────────────────────────────────────────────────────────────────
// Volume, rate, the defence and the game script, one row each.
export function NflDrivers({ res }: { res: any }) {
  const d = res?.drivers || {}
  const v = res?.volume || {}
  const or = res?.opponent_rank || null
  const rows: [string, string][] = []
  if (typeof d.pass_attempts === 'number') {
    rows.push(['Volume', `${one(d.pass_attempts)} att`])
    rows.push(['Rate', `${pctOf(d.completion_pct)} comp · ${one(d.yards_per_completion)} yd/comp · ${one(d.yards_per_attempt)} yd/att`])
  }
  if (typeof d.carries === 'number') {
    rows.push(['Volume', `${one(d.carries)} car${typeof d.carry_share === 'number' ? ` · ${pctOf(d.carry_share)} share` : ''}`])
    rows.push(['Rate', `${one(d.yards_per_carry)} yd/car`])
  }
  if (typeof d.targets === 'number') {
    rows.push(['Volume', `${one(d.targets)} tgt${typeof d.target_share === 'number' ? ` · ${pctOf(d.target_share)} share` : ''}`])
    rows.push(['Rate', [typeof d.catch_rate === 'number' ? `${pctOf(d.catch_rate)} catch` : null,
                        typeof d.yards_per_target === 'number' ? `${one(d.yards_per_target)} yd/tgt` : null]
                       .filter(Boolean).join(' · ') || '—'])
  }
  const of = typeof or?.of === 'number' && or.of ? or.of : 32
  return (
    <Panel title={TITLE}>
      {rows.map(([k, t], i) => <FxRow key={`${k}-${i}`} k={k}>{t}</FxRow>)}
      <FxRow k="Opp D" fx={res?.opponent_factor}>
        {or?.rank ? (
          <>
            <Rk r={or.rank} of={of} /> of {of}
            {typeof or.raw === 'number' ? <Text style={{ color: T.muted }}> · {one(or.raw)} {or.raw_label || '/g'}</Text> : null}
          </>
        ) : '—'}
      </FxRow>
      <FxRow k="Script">
        {res?.script_applied ? `${one(v.pass_att)} pass · ${one(v.rush_att)} rush (from the line)` : 'team averages (no line)'}
      </FxRow>
      <Text style={s.legend}>{LEGEND}</Text>
    </Panel>
  )
}

const s = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'baseline', gap: 10, paddingVertical: 6,
         borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  rowK: { width: 50, fontFamily: F.condBold, fontSize: 10, letterSpacing: 1, textTransform: 'uppercase', color: T.muted2 },
  rowV: { flex: 1, minWidth: 0, fontVariant: ['tabular-nums'] },
  chips: { flexDirection: 'row', gap: 6, marginBottom: 2 },
  chip: { flex: 1, minWidth: 0, paddingHorizontal: 9, paddingVertical: 7, borderRadius: 9,
          backgroundColor: 'rgba(255,255,255,0.03)', borderWidth: 1, borderColor: T.glassLine },
  chipK: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 1, textTransform: 'uppercase', color: T.muted2 },
  chipV: { fontFamily: F.bodySemi, fontSize: 13, color: T.white, marginTop: 1 },
  chipDim: { fontFamily: F.body, color: T.muted2 },
  statHead: { flexDirection: 'row', alignItems: 'baseline', gap: 8, marginBottom: 2 },
  statWord: { fontFamily: F.condHeavy, fontSize: 13.5, letterSpacing: 1, textTransform: 'uppercase', color: T.green },
  statVal: { fontFamily: F.condHeavy, fontSize: 16, color: T.white, fontVariant: ['tabular-nums'] },
  legend: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, marginTop: 10 },
})
