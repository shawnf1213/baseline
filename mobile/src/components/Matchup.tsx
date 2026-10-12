// Head to head, for the team sports — the two cards the tennis player page
// has always had and the NFL/NBA screens did not: how the two clubs have
// met, and how THIS player has done against THIS opponent. Read from
// /api/{sport}/h2h and /api/{sport}/history (three NFL seasons, two NBA).
//
// NUMBERS, NOT SENTENCES. Every explanatory line was removed from the app on
// 2026-10-12; these say what happened and nothing about what to make of it.
import { useEffect, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { Card, Muted } from './ui'
import { Skeleton } from './Skeleton'
import { TeamLogo } from './Avatar'
import { GameChart, HitWindows } from './charts'
import { fetchNbaH2h, fetchNbaHistory, fetchNflH2h, fetchNflHistory } from '@/lib/api'
import { Hist, fmt, fmtLine, propLabel } from '@/lib/picks'
import type { SportKey } from '@/lib/sports'
import { F, T } from '@/theme'

type Loaded<T> = T | null | undefined   // undefined = loading, null = nothing

function K({ children, right }: { children: string; right?: string }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', marginBottom: 8 }}>
      <Text style={s.k}>{children}</Text>
      {right ? <Text style={s.kRight}>{right}</Text> : null}
    </View>
  )
}

// ── THE TWO CLUBS ───────────────────────────────────────────────────────────
export function H2HCard({ sport, team, opponent }: { sport: SportKey; team?: string | null; opponent?: string | null }) {
  const [d, setD] = useState<Loaded<any>>(undefined)
  // Ten most recent meetings by default; divisional rivals have fifty-odd
  // since 1999 and the whole list is one tap away rather than a wall.
  const [all, setAll] = useState(false)
  useEffect(() => {
    let alive = true
    setD(undefined); setAll(false)
    if (!team || !opponent) { setD(null); return undefined }
    ;(sport === 'nba' ? fetchNbaH2h(team, opponent) : fetchNflH2h(team, opponent))
      .then(r => { if (alive) setD(r && r.ready !== false ? r : null) })
      .catch(() => { if (alive) setD(null) })
    return () => { alive = false }
  }, [sport, team, opponent])
  if (!team || !opponent) return null
  if (d === undefined) return <Card style={{ marginTop: 10 }}><K>Head to head</K><Skeleton h={54} r={10} /></Card>
  const meetings: any[] = d?.meetings || []
  const aw = d?.a_wins || 0, bw = d?.b_wins || 0, ties = d?.ties || 0
  const total = aw + bw + ties
  const tone = aw > bw ? T.green : aw < bw ? T.red : T.muted
  return (
    <Card style={{ marginTop: 10 }}>
      <K right={total ? `${total} ${total === 1 ? 'meeting' : 'meetings'}` : undefined}>Head to head</K>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flex: 1 }}>
          <TeamLogo sport={sport} team={team} size={34} />
          <Text style={s.abbr}>{team}</Text>
        </View>
        <View style={{ alignItems: 'center' }}>
          <Text style={[s.record, { color: tone }]}>{total ? `${aw}–${bw}${ties ? `–${ties}` : ''}` : '—'}</Text>
          <Text style={s.k}>{sport === 'nba' ? 'last two seasons' : `since ${d?.since || 1999}`}</Text>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flex: 1, justifyContent: 'flex-end' }}>
          <Text style={s.abbr}>{opponent}</Text>
          <TeamLogo sport={sport} team={opponent} size={34} />
        </View>
      </View>
      {meetings.length ? (
        <View style={{ marginTop: 10, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine, paddingTop: 6 }}>
          {[...meetings].reverse().slice(0, all ? meetings.length : 10).map((m, i) => {
            let mine: number | null, theirs: number | null, won: boolean, when: string
            if (sport === 'nba') {
              mine = m.a_pts ?? null; theirs = m.b_pts ?? null; won = m.winner === team
              when = `${m.date || ''} · ${m.home ? 'home' : 'away'}`
            } else {
              const home = m.home === team
              mine = home ? m.home_score : m.away_score
              theirs = home ? m.away_score : m.home_score
              won = m.winner === team
              const gt = m.game_type && m.game_type !== 'REG' ? ` ${m.game_type}` : ''
              when = `${m.season} wk ${m.week}${gt} · ${home ? 'home' : 'away'}`
            }
            const tn = m.winner == null ? T.muted2 : won ? T.green : T.red
            return (
              <View key={i} style={s.row}>
                <View style={[s.wl, { borderColor: `${tn}66`, backgroundColor: `${tn}22` }]}>
                  <Text style={[s.wlText, { color: tn }]}>{m.winner == null ? 'T' : won ? 'W' : 'L'}</Text>
                </View>
                <Muted size={11.5} style={{ flex: 1 }}>{when}</Muted>
                <Text style={s.score}>{mine ?? '—'}<Text style={{ color: T.muted2 }}>–</Text>{theirs ?? '—'}</Text>
              </View>
            )
          })}
          {meetings.length > 10 ? (
            <Pressable onPress={() => setAll(v => !v)} hitSlop={6} style={{ paddingVertical: 8, alignItems: 'center' }}>
              <Text style={s.more}>{all ? 'Show less' : `All ${meetings.length} meetings`}</Text>
            </Pressable>
          ) : null}
        </View>
      ) : <Muted size={12} style={{ marginTop: 8 }}>No meetings on record.</Muted>}
    </Card>
  )
}

// ── THE PLAYER AGAINST THIS OPPONENT ────────────────────────────────────────
export function VsOpponentCard({ sport, player, opponent, prop, line, lean }:
  { sport: SportKey; player: string; opponent?: string | null; prop: string; line?: number | null; lean?: string }) {
  const [d, setD] = useState<Loaded<any>>(undefined)
  useEffect(() => {
    let alive = true
    setD(undefined)
    if (!player || !opponent) { setD(null); return undefined }
    const ln = typeof line === 'number' ? line : null
    ;(sport === 'nba' ? fetchNbaHistory(player, opponent, prop, ln) : fetchNflHistory(player, opponent, prop, ln))
      .then(r => { if (alive) setD(r && r.ready !== false ? r : null) })
      .catch(() => { if (alive) setD(null) })
    return () => { alive = false }
  }, [sport, player, opponent, prop, line])
  if (!player || !opponent) return null
  const label = propLabel(sport, prop)
  const title = `${player.split(' ').slice(-1)[0]} vs ${opponent}`
  if (d === undefined) return <Card style={{ marginTop: 10 }}><K>{title}</K><Skeleton h={90} r={10} /></Card>
  const games: any[] = d?.games || []
  const rows = games.filter(g => typeof g.value === 'number')
  if (!rows.length) {
    return <Card style={{ marginTop: 10 }}><K>{title}</K><Muted size={12}>No games against {opponent} on record.</Muted></Card>
  }
  // Newest first, as every Hist is. NFL arrives oldest first; NBA newest first.
  const ordered = sport === 'nfl' ? [...rows].reverse() : rows
  const side = (lean || '').toUpperCase() === 'UNDER' ? 'UNDER' : 'OVER'
  const ln = typeof line === 'number' ? line : null
  const hist: Hist = {
    average: typeof d.mean === 'number' ? d.mean : null,
    sample: ordered.length,
    games: ordered.map(g => ({
      date: sport === 'nfl' ? `W${g.week}` : String(g.game_date || ''),
      opponent: sport === 'nfl' ? String(g.season || '') : String(g.opponent || ''),
      value: Number(g.value),
    })),
    season: { over: d.over || 0, under: d.under || 0, push: d.push || 0, n: ordered.length },
  }
  const seasons: number[] = Array.isArray(d.seasons) ? d.seasons : []
  return (
    <Card style={{ marginTop: 10 }}>
      <K right={`${ordered.length} ${ordered.length === 1 ? 'game' : 'games'}${seasons.length ? ` · ${seasons[0]}–${seasons[seasons.length - 1]}` : ''}`}>
        {`${title} · ${label}`}
      </K>
      <View style={{ flexDirection: 'row', gap: 16, marginBottom: 10 }}>
        <View>
          <Text style={s.k}>vs {opponent}</Text>
          <Text style={s.big}>{fmt(d.mean)}</Text>
        </View>
        {typeof d.overall_mean === 'number' ? (
          <View>
            <Text style={s.k}>all games</Text>
            <Text style={[s.big, { color: T.muted }]}>{fmt(d.overall_mean)}</Text>
          </View>
        ) : null}
        {ln != null ? (
          <View>
            <Text style={s.k}>line</Text>
            <Text style={[s.big, { color: side === 'UNDER' ? T.red : T.green }]}>{fmtLine(ln)}</Text>
          </View>
        ) : null}
      </View>
      {ln != null ? (
        <>
          <HitWindows hist={hist} lean={side} line={ln} gamesWord="games" season={false} />
          <View style={{ height: 12 }} />
          <GameChart hist={hist} line={ln} lean={side} gamesWord="games" />
        </>
      ) : (
        <View>
          {ordered.slice(0, 8).map((g, i) => (
            <View key={i} style={s.row}>
              <Muted size={11.5} style={{ minWidth: 70 }}>{sport === 'nfl' ? `${g.season} W${g.week}` : String(g.game_date || '').slice(5)}</Muted>
              <Muted size={11.5} style={{ flex: 1 }}>{sport === 'nfl' ? nflLine(g) : nbaLine(g)}</Muted>
              <Text style={s.score}>{g.value}</Text>
            </View>
          ))}
        </View>
      )}
    </Card>
  )
}

function nflLine(g: any) {
  const bits: string[] = []
  if (g.attempts) bits.push(`${g.completions || 0}/${g.attempts} · ${g.passing_yards || 0} pass yds`)
  if (g.carries) bits.push(`${g.carries} car · ${g.rushing_yards || 0} yds`)
  if (g.targets != null && !g.attempts) bits.push(`${g.receptions || 0}/${g.targets} · ${g.receiving_yards || 0} yds`)
  return bits.join('  ')
}
function nbaLine(g: any) {
  const bits: string[] = []
  if (typeof g.min === 'number') bits.push(`${Math.round(g.min)} min`)
  if (typeof g.pts === 'number') bits.push(`${g.pts} pts`)
  if (typeof g.reb === 'number') bits.push(`${g.reb} reb`)
  if (typeof g.ast === 'number') bits.push(`${g.ast} ast`)
  return bits.join(' · ')
}

const s = StyleSheet.create({
  k: { fontFamily: F.condBold, fontSize: 10.5, letterSpacing: 1.3, textTransform: 'uppercase', color: T.muted2 },
  kRight: { fontFamily: F.bodyMed, fontSize: 11.5, color: T.muted2 },
  abbr: { fontFamily: F.condBlack, fontSize: 14, color: T.white, letterSpacing: 0.8 },
  record: { fontFamily: F.condHeavy, fontSize: 26, lineHeight: 28 },
  big: { fontFamily: F.condHeavy, fontSize: 22, color: T.white, lineHeight: 24, marginTop: 2 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 5 },
  wl: { width: 20, height: 20, borderRadius: 5, borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  wlText: { fontFamily: F.condBlack, fontSize: 10 },
  score: { fontFamily: F.bodySemi, fontSize: 13, color: T.white, fontVariant: ['tabular-nums'] },
  more: { fontFamily: F.condBold, fontSize: 11, letterSpacing: 1, textTransform: 'uppercase', color: T.muted },
})
