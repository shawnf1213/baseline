// THE PROP PAGE, NBA AND NFL — one player, one prop, everything that bears on
// it on one screen (website revamp, 2026-10-21: "this whole websites setup
// compared to ours looks like real analysis"). A port of PropPage.jsx: the
// call and our number in the header, every recent game against the line with
// the hit rate over each window, the books' lines, what the number is built
// from, and the opponent beside it — the NBA defence by rank, the NFL defence
// on this prop's stat, and the clubs' meetings.
//
// Reads, all memoised in lib/propdata: his last 40 games (NBA) or the NFL log,
// his games against this opponent, the projection (only for a prop still to
// be played — a graded pick keeps the numbers it was posted at), the NBA
// matchup by his position, and the meetings.
import { useEffect, useMemo, useRef, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { BookLine, ChartPanel, LinesPanel, Panel, PanelLoading, PRow, PropChips, Rk, Win,
         one, ordinal, ps } from './PropParts'
import { Fact, ProjectionCard } from './ProjectionCard'
import { NbaDrivers, NflDrivers } from './Drivers'
import { Skeleton } from './Skeleton'
import { F, T, sideTone } from '@/theme'
import { parseStart, propLabel, type PickRow } from '@/lib/picks'
import { gameTime, shortPropLabel } from '@/lib/board'
import { ProjectHandoff, PropGame, PropRow, bookName, clubMeetings, isLive, logPickView, mean, nbaGames, nbaLog,
         nbaMatchup, nbaVs, nflGames, nflLog, nflVs, overRate, seasonLabel, shortDate, teamProjection,
         venueMark } from '@/lib/propdata'

// The NBA defence's rank against this prop's own stat, where the matchup
// table carries one (combined props have none).
const MU_KEY: Record<string, string> = { pts: 'pts', reb: 'reb', ast: 'ast', fg3m: 'fg3m' }
const rankTone = (r: number, of: number) => (r <= of / 3 ? T.red : r > of - of / 3 ? T.green : T.white)

// L5 / L10 / L20, this season and last, and against this opponent. Default L10.
const RANGES = ['L5', 'L10', 'L20', 'CUR', 'PREV', 'H2H'] as const
const FALLBACK_SEASON = { nba: ['26/27', '25/26'], nfl: ['2026', '2025'] }
const POS_GROUP = ['G', 'F', 'C']

type Props = {
  row: PropRow
  result?: any
  siblings: PickRow[]
  lines: BookLine[]
  onPick: (r: PickRow) => void
  onProject?: (h: ProjectHandoff) => void
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function TeamProp({ row, result, siblings, lines, onPick, onProject }: Props) {
  const sport = row.sport === 'nfl' ? 'nfl' : 'nba'
  const { player, propType: prop, line, team } = row
  const live = isLive(row)
  const askedPos = row.position || ''
  // undefined = loading, null = not asked
  const [log, setLog] = useState<any>(undefined)
  const [vs, setVs] = useState<any>(undefined)
  const [res, setRes] = useState<any>(result ?? (live ? undefined : null))
  const [mu, setMu] = useState<any>(undefined)
  const [meet, setMeet] = useState<any>(undefined)
  const [range, setRange] = useState<string>('L10')

  useEffect(() => { logPickView(sport, player, prop, line) }, [sport, player, prop, line])

  useEffect(() => {
    let on = true
    setLog(undefined)
    ;(sport === 'nfl' ? nflLog : nbaLog)(player, prop, line)
      .then(d => { if (on) setLog(d || { games: [] }) })
      .catch(() => { if (on) setLog({ games: [] }) })
    return () => { on = false }
  }, [sport, player, prop, line])

  // The projection: the one handed in (the Project tab's), else read for a
  // prop still to be played. Its drivers fill "what the number is built from".
  useEffect(() => {
    if (result) { setRes(result); return }
    if (!live) { setRes(null); return }
    let on = true
    setRes(undefined)
    teamProjection(sport, { player, prop, line, team: team || undefined, position: askedPos || undefined })
      .then(r => { if (on) setRes(r) })
      .catch(() => { if (on) setRes({}) })
    return () => { on = false }
  }, [sport, player, prop, line, team, askedPos, live, result])

  // An NBA update's row names no opponent; the projection does. The position
  // on the subline is the projection's own (NBA G/F/C, NFL WR/RB/…); the NBA
  // matchup reads the G/F/C group.
  const opponent = row.opponent || (typeof res?.opponent === 'string' ? res.opponent : '')
  const pos = askedPos || (typeof res?.position === 'string' ? res.position : '')
  const group = POS_GROUP.includes(pos.charAt(0).toUpperCase()) ? pos.charAt(0).toUpperCase() : ''

  useEffect(() => {
    let on = true
    setVs(undefined)
    if (!opponent) { setVs(null); return }
    ;(sport === 'nfl' ? nflVs : nbaVs)(player, opponent, prop, line)
      .then(d => { if (on) setVs(d || { games: [] }) })
      .catch(() => { if (on) setVs({ games: [] }) })
    return () => { on = false }
  }, [sport, player, opponent, prop, line])

  // Asked again when the projection names his position — the answer on
  // screen stays until the positional one lands; a new opponent starts over.
  const muFor = useRef('')
  useEffect(() => {
    if (sport !== 'nba' || !opponent) { setMu(null); return }
    if (muFor.current !== `${opponent}|${team}`) { muFor.current = `${opponent}|${team}`; setMu(undefined) }
    let on = true
    nbaMatchup(opponent, team || '', group)
      .then(d => { if (on) setMu(d || { ready: false }) })
      .catch(() => { if (on) setMu((m: any) => m || { ready: false }) })
    return () => { on = false }
  }, [sport, opponent, team, group])

  useEffect(() => {
    if (!team || !opponent) { setMeet(null); return }
    let on = true
    setMeet(undefined)
    clubMeetings(sport, team, opponent)
      .then(d => { if (on) setMeet(d || null) })
      .catch(() => { if (on) setMeet(null) })
    return () => { on = false }
  }, [sport, team, opponent])

  const games = useMemo(() => (sport === 'nfl' ? nflGames(log) : nbaGames(log)), [sport, log])
  const vsGames = useMemo(() => (sport === 'nfl' ? nflGames(vs) : nbaGames(vs)), [sport, vs])
  const seasons = useMemo(() => [...new Set(games.map(g => g.season).filter(Boolean))].sort().reverse(), [games])
  const pick = (k: string): PropGame[] =>
    k === 'L5' ? games.slice(0, 5) : k === 'L10' ? games.slice(0, 10) : k === 'L20' ? games.slice(0, 20)
      : k === 'CUR' ? (seasons[0] ? games.filter(g => g.season === seasons[0]) : [])
      : k === 'PREV' ? (seasons[1] ? games.filter(g => g.season === seasons[1]) : [])
      : vsGames
  const wins: Win[] = RANGES.map(k => ({
    key: k,
    label: k === 'CUR' ? seasonLabel(sport, seasons[0]) || FALLBACK_SEASON[sport][0]
      : k === 'PREV' ? seasonLabel(sport, seasons[1]) || FALLBACK_SEASON[sport][1] : k,
    rate: overRate(pick(k).map(g => g.value), line),
  }))
  const shown = pick(range).slice().reverse()

  const proj = num(res?.projection) ?? row.projection
  const lean = (String(res?.lean || '') || row.lean || '').toUpperCase()
  const st = sideTone(lean)
  const rawConf = row.confidence ?? num(res?.confidence)
  const conf = rawConf != null && rawConf <= 1 ? rawConf * 100 : rawConf
  const l10 = games.slice(0, 10).map(g => g.value)
  const propName = shortPropLabel(sport, prop)

  // Home or away: the NBA projection says so; the NFL one carries its game.
  const game = res?.game && typeof res.game === 'object' ? res.game : null
  const home = typeof res?.home === 'boolean' ? res.home
    : game?.home_abbr && game?.player_team ? game.home_abbr === game.player_team : undefined
  const sub = [team, pos, opponent ? `${venueMark(team, row.matchup, home)} ${opponent}` : '',
               gameTime(parseStart(row.startsAt || String(game?.kickoff || '')))].filter(Boolean).join(' · ')
  const goProject = onProject ? () => onProject({ sport, player, team: team || '', prop,
                                                  line: line != null ? String(line) : '' }) : null

  // THE CARD'S FACTS: minutes and the recent trend (NBA), and the opponent's
  // defence against this stat — the detail sections below carry the rest.
  const facts: Fact[] = []
  if (sport === 'nba') {
    const m5 = mean(games.slice(0, 5).map(g => g.min).filter((v): v is number => typeof v === 'number'))
    if (m5 != null) facts.push({ k: 'Min L5', v: m5.toFixed(1) })
    const a5 = games.length >= 8 ? mean(games.slice(0, 5).map(g => g.value)) : null
    const b15 = games.length >= 8 ? mean(games.slice(5, 20).map(g => g.value)) : null
    if (a5 != null && b15 != null) {
      const up = a5 > b15 + 0.05, down = a5 < b15 - 0.05
      facts.push({ k: 'L5 avg', v: `${a5.toFixed(1)} ${up ? '↑' : down ? '↓' : '→'}`, tone: up ? T.green : down ? T.red : undefined })
    }
    const st2 = MU_KEY[prop] && mu?.ready ? mu?.stats?.[MU_KEY[prop]] : null
    const r = typeof st2?.vs_pos_rank === 'number' && st2.vs_pos_rank ? st2.vs_pos_rank
      : typeof st2?.rank === 'number' && st2.rank ? st2.rank : null
    if (r && opponent) facts.push({ k: `${opponent} D`, v: `${ordinal(r)} of 30`, tone: rankTone(r, 30) })
  } else {
    const orank = res?.opponent_rank || null
    const of = typeof orank?.of === 'number' && orank.of ? orank.of : 32
    if (orank?.rank && opponent) facts.push({ k: `${opponent} D`, v: `${ordinal(orank.rank)} of ${of}`, tone: rankTone(orank.rank, of) })
    const f = typeof res?.opponent_factor === 'number' ? res.opponent_factor : null
    if (f != null && Math.abs(f - 1) >= 0.005) facts.push({ k: 'Matchup', v: `×${f.toFixed(2)}`, tone: f > 1 ? T.green : T.red })
  }

  return (
    <View>
      <ProjectionCard sport={sport} row={row} sub={sub} propLabel={propLabel(sport, prop)} proj={proj} line={line}
                      lineLabel={bookName(row.book)} lean={lean} conf={conf} pOver={num(res?.p_over)}
                      wins={wins.filter(w => ['L5', 'L10', 'L20', 'H2H'].includes(w.key)).map(w => ({ label: w.label, rate: w.rate }))}
                      avg={{ label: 'L10 avg', value: mean(l10) }}
                      games={games.slice(0, 10).reverse()} gamesWord="games"
                      facts={facts} onProject={goProject} />
      <PropChips rows={siblings} current={row} onPick={onPick} />
      <ChartPanel title={`${propName} · last games`} wins={wins} value={range} onChange={setRange}
                  state={log === undefined ? 'loading' : 'ready'} games={shown}
                  line={line} proj={proj} projTone={st.tone} book={row.book}
                  against={range === 'H2H' ? opponent : null} />
      <LinesPanel lines={lines} />
      {res === undefined ? <PanelLoading title="What the number is built from" rows={4} />
        : res?.drivers ? (sport === 'nfl' ? <NflDrivers res={res} /> : <NbaDrivers res={res} opponent={opponent} />)
        : res ? (
          <Panel title="What the number is built from"><Text style={ps.none}>No projection for this line.</Text></Panel>
        ) : null}
      {sport === 'nba'
        ? <NbaMatchup mu={mu} opponent={opponent} team={team || ''} meet={meet} />
        : <NflSide res={res} opponent={opponent} propName={propName} meet={meet} />}
    </View>
  )
}

// The NBA recent trend (L5 against the fifteen before, minutes over the last
// five) is in the projection card's facts since 1.3.

// ── THE NBA MATCHUP COLUMN (P7) ─────────────────────────────────────────────
// The opponent's defence by rank (overall and against his position), the
// shots it allows and its pace, the clubs' last meetings, and both injury
// reports. No crest: the abbreviation.
const MU_STATS: [string, string][] = [['pts', 'Points'], ['reb', 'Rebounds'], ['ast', 'Assists'], ['fg3m', '3PM']]
const MU_SHOTS: [string, string][] = [['fg3a', 'Threes'], ['fg2a', 'Twos'], ['fta', 'Free throws'], ['p2', 'Two-point %']]

function NbaMatchup({ mu, opponent, team, meet }: { mu: any; opponent: string; team: string; meet: any }) {
  if (!opponent) return null
  const stats = mu?.stats || {}
  const posShown = POS_GROUP.includes(mu?.position) ? mu.position : ''
  const meetings: any[] = Array.isArray(meet?.meetings) ? meet.meetings : []
  const inj = mu?.injuries || {}
  const injRows: [string, any][] = [
    ...(Array.isArray(inj.team) ? inj.team.map((e: any) => [team, e] as [string, any]) : []),
    ...(Array.isArray(inj.opponent) ? inj.opponent.map((e: any) => [opponent, e] as [string, any]) : []),
  ]
  return (
    <>
      <Panel>
        <Text style={ps.title}>{opponent} defense</Text>
        <Text style={ps.note}>Rank of 30 · 1st allows the least · per 100 possessions</Text>
        <View style={{ marginTop: 10 }}>
          {mu === undefined ? <Skel rows={4} /> : !mu?.ready ? (
            <Text style={ps.none}>Defensive ranks are not available for this game yet.</Text>
          ) : (
            <>
              <View style={s.tHead}>
                <Text style={[ps.k, { flex: 1 }]}>Stat</Text>
                <Text style={[ps.k, s.tCol]}>{posShown ? `vs ${posShown}` : ''}</Text>
                <Text style={[ps.k, s.tCol]}>All</Text>
              </View>
              {MU_STATS.map(([k, nm]) => {
                const x = stats[k] || {}
                return (
                  <PRow key={k}>
                    <Text style={[ps.cell, { flex: 1 }]}>{nm} <Text style={{ color: T.muted2 }}>{one(x.per_game)}/g</Text></Text>
                    <Text style={s.tCol}>{posShown ? <Rk r={x.vs_pos_rank} /> : null}</Text>
                    <Text style={s.tCol}><Rk r={x.rank} /></Text>
                  </PRow>
                )
              })}
            </>
          )}
        </View>
      </Panel>

      {mu?.ready && mu?.shots ? (
        <Panel title="Shots allowed">
          {MU_SHOTS.map(([k, nm]) => (
            <PRow key={k}>
              <Text style={[ps.cell, { flex: 1 }]}>{nm}</Text>
              <Rk r={mu.shots?.[k]?.rank} />
            </PRow>
          ))}
          {typeof mu.pace?.rank === 'number' && mu.pace.rank ? (
            <PRow>
              <Text style={[ps.cell, { flex: 1 }]}>Pace <Text style={{ color: T.muted2 }}>{one(mu.pace.pace)}</Text></Text>
              <Text style={ps.num}>{mu.pace.rank > 15 ? `${ordinal(31 - mu.pace.rank)} fastest` : `${ordinal(mu.pace.rank)} slowest`}</Text>
            </PRow>
          ) : null}
        </Panel>
      ) : null}

      {meetings.length ? (
        <Panel title="Past meetings">
          {meetings.slice().reverse().slice(0, 5).map((m, i) => {
            const won = m.winner === meet.team_a
            return (
              <PRow key={i}>
                <Text style={[ps.dim, { minWidth: 40 }]}>{shortDate(m.date)}</Text>
                <Text style={[ps.cell, { flex: 1 }]} numberOfLines={1}>{m.matchup}</Text>
                <Text style={[ps.num, { color: won ? T.green : T.red }]}>{won ? 'W' : 'L'} {m.a_pts}-{m.b_pts ?? '?'}</Text>
              </PRow>
            )
          })}
        </Panel>
      ) : null}

      {injRows.length ? (
        <Panel title="Injury report">
          {injRows.map(([abbr, e], i) => (
            <PRow key={`${abbr}-${i}`}>
              <Text style={[ps.dim, { minWidth: 36 }]}>{abbr}</Text>
              <Text style={[ps.cell, { flex: 1 }]} numberOfLines={1}>{e?.player}</Text>
              <Text style={[ps.num, { color: /out/i.test(String(e?.status || '')) ? T.red : T.amber }]}>{e?.status}</Text>
            </PRow>
          ))}
        </Panel>
      ) : null}
    </>
  )
}

// ── THE NFL SIDE COLUMN (P8) ────────────────────────────────────────────────
// The defence's rank on this prop's stat (the projection carries it, from the
// table the board uses), what that does to his rate, and the last meetings.
function NflSide({ res, opponent, propName, meet }: { res: any; opponent: string; propName: string; meet: any }) {
  const orank = res?.opponent_rank || null
  const of = typeof orank?.of === 'number' && orank.of ? orank.of : 32
  const f = typeof res?.opponent_factor === 'number' ? res.opponent_factor : 1
  const meetings: any[] = Array.isArray(meet?.meetings) ? meet.meetings : []
  return (
    <>
      {opponent && res !== null ? (
        <Panel>
          <Text style={ps.title}>{opponent} defense</Text>
          <Text style={ps.note}>Rank of {of} · 1st allows the least</Text>
          <View style={{ marginTop: 10 }}>
            {res === undefined ? <Skel rows={2} /> : orank?.rank ? (
              <>
                <PRow>
                  <Text style={[ps.cell, { flex: 1 }]}>
                    {propName} allowed
                    {typeof orank.raw === 'number' ? <Text style={{ color: T.muted2 }}> {one(orank.raw)} {orank.raw_label || '/g'}</Text> : null}
                  </Text>
                  <Rk r={orank.rank} of={of} />
                </PRow>
                <PRow>
                  <Text style={[ps.cell, { flex: 1 }]}>Effect on his rate</Text>
                  <Text style={[ps.num, { color: f > 1.005 ? T.green : f < 0.995 ? T.red : T.white }]}>×{f.toFixed(2)}</Text>
                </PRow>
              </>
            ) : <Text style={ps.none}>No defensive rating for this opponent.</Text>}
          </View>
        </Panel>
      ) : null}
      {meetings.length ? (
        <Panel title={`Past meetings${meet.total ? ` · ${meet.a_wins}-${meet.b_wins}${meet.ties ? `-${meet.ties}` : ''}` : ''}`}>
          {meetings.slice().reverse().slice(0, 6).map((m, i) => {
            const won = m.winner === meet.team_a
            return (
              <PRow key={i}>
                <Text style={[ps.dim, { minWidth: 64 }]}>{m.season} W{m.week}</Text>
                <Text style={[ps.cell, { flex: 1 }]} numberOfLines={1}>{m.away} @ {m.home}</Text>
                <Text style={[ps.num, { color: m.winner == null ? T.white : won ? T.green : T.red }]}>
                  {m.away_score}-{m.home_score}
                </Text>
              </PRow>
            )
          })}
        </Panel>
      ) : null}
    </>
  )
}

function Skel({ rows }: { rows: number }) {
  return <View>{Array.from({ length: rows }).map((_, i) => <Skeleton key={i} h={14} style={{ marginTop: i ? 10 : 2 }} />)}</View>
}

const s = StyleSheet.create({
  tHead: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingBottom: 6 },
  tCol: { width: 56, textAlign: 'right' },
})
