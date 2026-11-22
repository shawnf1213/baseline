// Match context, under every tennis mode on the Project tab (website port
// 2026-10-27, J3): each player's Elo and the market's price, each player's
// recent schedule, and the conditions at the venue.
//
// READINGS ONLY (operator ruling 2026-10-15). The backend publishes these as
// `match_context` on /api/prop/calculate (src/match_context.py), built after
// the projection, lean and confidence are final and fed back into nothing. A
// section the request did not have is absent; a missing value is a dash. No
// adjustment, signal verdict or signal-only number is ever shown.
//
// THE FORECAST IS MET NORWAY'S (CC BY 4.0): its credit line prints under the
// card whenever a forecast does — the licence's condition, not decoration.
import { useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { PlayerAvatar } from './Avatar'
import { Duel, DuelRow, Evidence, MiniTile, SplitBar, Tag, VsHead } from './charts'
import { F, G, T } from '@/theme'
import { select } from '@/lib/haptics'

// Each section in its own colour (1.3): the market and ratings violet, the
// schedule gold, the conditions sky.
const SKY = ['#22D3EE', '#4F8CFF'] as const

const MET_CREDIT = 'Weather data from MET Norway (CC BY 4.0)'

const elo = (v: unknown) => (typeof v === 'number' ? String(Math.round(v)) : '—')
const cnt = (v: unknown) => (typeof v === 'number' ? String(v) : '—')
const days = (v: unknown) => (typeof v === 'number' ? v.toFixed(1) : '—')
const pct = (v: unknown) => (typeof v === 'number' ? `${v.toFixed(0)}%` : '—')
const mins = (m: unknown) => {
  if (typeof m !== 'number') return '—'
  const h = Math.floor(m / 60), r = Math.round(m % 60)
  return h ? `${h}h ${String(r).padStart(2, '0')}m` : `${r}m`
}
const lastMatch = (lm: any) => {
  if (!lm) return '—'
  const parts: string[] = []
  if (typeof lm.minutes === 'number') parts.push(mins(lm.minutes))
  if (typeof lm.sets === 'number') parts.push(`${lm.sets} sets`)
  return parts.length ? parts.join(' · ') : '—'
}
// An ISO time in Eastern time, as every time in the app reads.
const etTime = (iso: unknown, weekday = false) => {
  const d = typeof iso === 'string' && iso ? new Date(iso) : null
  if (!d || isNaN(d.getTime())) return null
  return d.toLocaleString('en-US', { ...(weekday ? { weekday: 'short' as const } : {}),
                                     hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' })
}

function Players({ playerName, opponentName }: { playerName: string; opponentName: string }) {
  return (
    <VsHead left={{ name: playerName, avatar: <PlayerAvatar sport="tennis" name={playerName} size={30} ring={T.green} /> }}
            right={{ name: opponentName, avatar: <PlayerAvatar sport="tennis" name={opponentName} size={30} ring={T.violet} /> }} />
  )
}

// ── RATINGS & MARKET ────────────────────────────────────────────────────────
function Ratings({ ratings, market, playerName, opponentName }:
  { ratings: any; market: any; playerName: string; opponentName: string }) {
  if (!ratings && !market) return null
  const p = ratings?.player || {}, o = ratings?.opponent || {}
  const sfc = ratings?.surface ? ` (${ratings.surface})` : ''
  const rank = (r: any) => (r.inactive ? 'inactive' : r.rank ? `#${r.rank}` : '—')
  const win = typeof p.elo === 'number' && typeof o.elo === 'number' && p.elo !== o.elo
    ? (p.elo > o.elo ? 'a' : 'b') : null
  const side = (r: any, sd: 'a' | 'b') => {
    const right = sd === 'b'
    return (
      <View style={{ flex: 1, minWidth: 0, alignItems: right ? 'flex-end' : 'flex-start' }}>
        <Text style={[s.elo, { color: win && win !== sd ? T.muted : T.white }]}>{elo(r.elo)}</Text>
        <View style={[s.eloMeta, right && { justifyContent: 'flex-end' }]}>
          <Tag lit={win === sd}>{rank(r)}</Tag>
          <Text style={s.rated}>{cnt(r.matches)} rated</Text>
        </View>
      </View>
    )
  }
  return (
    <Evidence title="Ratings & market" accent={G.violet}>
      <Players playerName={playerName} opponentName={opponentName} />
      {ratings ? (
        <View style={s.eloRow}>
          {side(p, 'a')}
          <Text style={s.mid}>{`Elo${sfc}`}</Text>
          {side(o, 'b')}
        </View>
      ) : null}
      {ratings ? <SplitBar label="Elo win prob" p={ratings.elo_win_prob} /> : null}
      {market ? <SplitBar label="Market win prob" p={market.win_prob} /> : null}
    </Evidence>
  )
}

// ── SCHEDULE & WORKLOAD ─────────────────────────────────────────────────────
// Every bar here is neutral — more rest or more court time is drawn, never
// scored.
function Schedule({ schedule, playerName, opponentName }:
  { schedule: any; playerName: string; opponentName: string }) {
  const [all, setAll] = useState(false)
  if (!schedule) return null
  const a = schedule.player || {}, b = schedule.opponent || {}
  const row = (label: string, get: (x: any) => unknown, f: (v: unknown) => string) => {
    const av = get(a), bv = get(b)
    const side = (v: unknown): Duel => ({ text: f(v), raw: typeof v === 'number' ? v : null, kind: 'num' })
    return { label, a: side(av), b: side(bv) }
  }
  const rows = [
    row('Days rest', x => x.rest_days, days),
    row('Matches · 3 days', x => x.matches_72h, cnt),
    row('Court time · 3 days', x => x.minutes_72h, mins),
    row('Matches · 7 days', x => x.matches_7d, cnt),
    row('Sets · 7 days', x => x.sets_7d, cnt),
    row('Weeks in a row', x => x.consecutive_weeks, cnt),
  ]
  if (a.qualifying_this_week > 0 || b.qualifying_this_week > 0) {
    rows.push(row('Qualifying this week', x => (x.qualifying_this_week > 0 ? x.qualifying_this_week : null), cnt))
  }
  if (a.tz_hours_crossed >= 1 || b.tz_hours_crossed >= 1) {
    rows.push(row('Time zones crossed', x => (x.tz_hours_crossed >= 1 ? Math.round(x.tz_hours_crossed) : null),
                  v => (typeof v === 'number' ? `${v}h` : '—')))
  }
  // THE FIRST THREE, THEN THE REST ON A TAP (1.3): eight rows of workload was
  // a screen of its own under every projection.
  const shown = all ? rows : rows.slice(0, 3)
  return (
    <Evidence title="Schedule & workload" accent={G.gold}>
      <Players playerName={playerName} opponentName={opponentName} />
      {shown.map(r => <DuelRow key={r.label} label={r.label} a={r.a} b={r.b} />)}
      {all ? <DuelRow label="Last match" a={{ text: lastMatch(a.last_match) }} b={{ text: lastMatch(b.last_match) }} /> : null}
      <Pressable onPress={() => { select(); setAll(v => !v) }} accessibilityRole="button" style={s.more}>
        <Text style={s.moreText}>{all ? 'Show less' : `Show all ${rows.length + 1} rows`}</Text>
      </Pressable>
    </Evidence>
  )
}

// ── CONDITIONS ──────────────────────────────────────────────────────────────
function Conditions({ conditions }: { conditions: any }) {
  if (!conditions?.setting) return null
  const f = conditions.forecast
  const indoor = conditions.setting === 'indoor'
  const court = indoor ? 'Indoor' : conditions.roof ? 'Outdoor · retractable roof' : 'Outdoor'
  const tiles: { label: string; text: string }[] = []
  let when: string | null = null
  if (f) {
    const start = etTime(f.window_start, true), end = etTime(f.window_end)
    when = start ? `${start}${end ? `–${end}` : ''} ET` : null
    const mph = (ms: number) => Math.round(ms * 2.23694)
    tiles.push(
      { label: 'Temperature', text: typeof f.temp_c === 'number'
          ? `${Math.round(f.temp_c * 9 / 5 + 32)}°F · ${Math.round(f.temp_c)}°C` : '—' },
      { label: 'Wind', text: typeof f.wind_ms === 'number'
          ? `${mph(f.wind_ms)} mph${typeof f.gust_ms === 'number' ? ` · gusts ${mph(f.gust_ms)}` : ''}` : '—' },
      { label: 'Humidity', text: pct(f.humidity_pct) },
      { label: 'Rain', text: typeof f.precip_prob_pct === 'number' ? `${Math.round(f.precip_prob_pct)}% chance`
          : typeof f.precip_mm_h === 'number' ? (f.precip_mm_h > 0 ? `${f.precip_mm_h.toFixed(1)} mm/h` : 'None')
          : '—' },
      { label: 'Cloud cover', text: pct(f.cloud_pct) },
    )
  }
  return (
    <Evidence title="Conditions" footer={f ? (conditions.credit || MET_CREDIT) : null} accent={SKY}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <View style={s.icon}><Text style={{ fontSize: 22 }}>{indoor ? '\u{1F3DF}️' : conditions.roof ? '⛅' : '☀️'}</Text></View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={s.venue} numberOfLines={1}>{conditions.venue || 'Venue'}</Text>
          <View style={{ flexDirection: 'row', marginTop: 5 }}><Tag lit>{court}</Tag></View>
        </View>
      </View>
      {tiles.length ? (
        <View style={s.tiles}>
          {tiles.map(t => <MiniTile key={t.label} label={t.label} text={t.text} style={s.tile} />)}
        </View>
      ) : null}
      {when ? <Text style={s.when}>Forecast for {when}</Text> : null}
    </Evidence>
  )
}

export function MatchContext({ ctx, playerName, opponentName }:
  { ctx: any; playerName: string; opponentName: string }) {
  if (!ctx || typeof ctx !== 'object') return null
  return (
    <>
      <Ratings ratings={ctx.ratings} market={ctx.market} playerName={playerName} opponentName={opponentName} />
      <Schedule schedule={ctx.schedule} playerName={playerName} opponentName={opponentName} />
      <Conditions conditions={ctx.conditions} />
    </>
  )
}

const s = StyleSheet.create({
  eloRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 9,
            borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  elo: { fontFamily: F.condHeavy, fontSize: 24, lineHeight: 26, fontVariant: ['tabular-nums'] },
  eloMeta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginTop: 5 },
  more: { minHeight: 40, marginTop: 4, alignItems: 'center', justifyContent: 'center', borderRadius: T.r1,
          borderWidth: 1, borderColor: T.glassLine, backgroundColor: T.glass },
  moreText: { fontFamily: F.bodySemi, fontSize: 12.5, color: T.amber },
  rated: { fontFamily: F.body, fontSize: 10.5, color: T.muted2 },
  mid: { fontFamily: F.condBold, fontSize: 10.5, letterSpacing: 1.1, textTransform: 'uppercase', color: T.muted2,
         textAlign: 'center', maxWidth: '40%' },
  icon: { width: 42, height: 42, borderRadius: 13, alignItems: 'center', justifyContent: 'center',
          backgroundColor: `${T.cyan}14`, borderWidth: 1, borderColor: `${T.cyan}4D` },
  venue: { fontFamily: F.condBlack, fontSize: 16, color: T.white },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 14 },
  tile: { flexGrow: 1, flexBasis: '45%' },
  when: { fontFamily: F.body, fontSize: 11, color: T.muted2, marginTop: 9 },
})
