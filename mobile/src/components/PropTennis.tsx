// THE PROP PAGE, TENNIS — the same page as the NBA and NFL (PropTeam), with
// tennis's windows and its side column: the website's TennisPropPage.
//
// The board's tennis rows arrive priced by the backend (lib/board), so the
// header's numbers are the row's own and nothing here prices. A record row
// carries names rather than ids: the player is looked up exact-name first,
// never the first search hit (lib/picks resolvePlayer), and a name that cannot
// be matched says so rather than charting a stranger.
//
// Windows: his last 5 and 10 on the match surface, and the last 10 on every
// surface — GET /api/history twice. The side column is the opponent: the
// head-to-head (POST /api/h2h over every surface), what the two have served in
// their meetings, the last six, and the surface and event the row is priced on.
import { ReactNode, useEffect, useMemo, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { BookLine, ChartPanel, LinesPanel, Panel, PRow, PropChips, Win, one, ps } from './PropParts'
import { Fact, KeyStat, ProjectionCard } from './ProjectionCard'
import { statRows } from './ServeReturn'
import { PlayerAvatar } from './Avatar'
import { Skeleton } from './Skeleton'
import { T, sideTone } from '@/theme'
import { Found, PickRow, shortProp } from '@/lib/picks'
import { gameTime } from '@/lib/board'
import { ProjectHandoff, PropGame, PropRow, bookName, h2hOnSurface, logPickView, mean, overRate, tennisGames,
         tennisH2h, tennisLog, tennisWho } from '@/lib/propdata'

// The serve & return labels, cut to fit half the projection card's width.
const SHORT: [RegExp, string][] = [
  [/Break points? /g, 'BP '], [/ per match/g, ' / match'], [/points won/g, 'pts won'], [/^Return /, 'Ret. '],
  [/^Projected /, 'Proj. '], [/Double faults/g, 'DFs'], [/double faults/g, 'DFs'], [/opponent/g, 'opp.'],
  [/Service games held/, 'Service holds'], [/, quality-adjusted/, ' (quality adj.)'],
]
const shortLabel = (l: string) => SHORT.reduce((x, [re, to]) => x.replace(re, to), l)
const lastName = (n: string) => (n || '').trim().split(/\s+/).slice(-1)[0] || n

type Props = {
  row: PropRow
  result?: any
  siblings: PickRow[]
  lines: BookLine[]
  onPick: (r: PickRow) => void
  onProject?: (h: ProjectHandoff) => void
  // Drawn between the header and the bar chart: the Project tab's Serve &
  // return card (website 2026-10-29, operator: "serve and return should be
  // shown before last 5 bar graphs").
  between?: ReactNode
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const tourOf = (t: string): 'ATP' | 'WTA' => (t === 'WTA' ? 'WTA' : 'ATP')
// "2023-05-12" → "5/12/23": meetings run back years.
const meetDate = (d: unknown) => {
  const [y, m, dd] = String(d || '').slice(0, 10).split('-')
  return y && m && dd ? `${Number(m)}/${Number(dd)}/${y.slice(2)}` : ''
}

export function TennisProp({ row, result, siblings, lines, onPick, onProject, between }: Props) {
  const { player, propType: prop, line, opponent } = row
  const surface = row.surface || ''
  // undefined = looking, null = not found
  const [who, setWho] = useState<Found | null | undefined>(
    row.playerId ? { id: row.playerId, name: player, tour: tourOf(row.tour), currentRank: null } : undefined)
  const [oid, setOid] = useState<string | null | undefined>(row.opponentId || undefined)
  const [hs, setHs] = useState<any>(undefined)
  const [ha, setHa] = useState<any>(undefined)
  const [h2h, setH2h] = useState<any>(undefined)
  const [range, setRange] = useState<string>('L10')

  useEffect(() => { logPickView('tennis', player, prop, line) }, [player, prop, line])

  useEffect(() => {
    if (row.playerId) {
      const id = row.playerId
      setWho(w => (w && w.id === id ? w : { id, name: player, tour: tourOf(row.tour), currentRank: null }))
      return
    }
    let on = true
    setWho(undefined)
    tennisWho(player, row.tour).then(w => { if (on) setWho(w) }).catch(() => { if (on) setWho(null) })
    return () => { on = false }
  }, [player, row.playerId, row.tour])

  const pid = who?.id || ''
  const tour = who?.tour || tourOf(row.tour)
  const lost = who === null          // no profile matches the name

  useEffect(() => {
    if (row.opponentId) { setOid(row.opponentId); return }
    if (!pid) { setOid(lost ? null : undefined); return }
    if (!opponent) { setOid(null); return }
    let on = true
    setOid(undefined)
    tennisWho(opponent, tour).then(o => { if (on) setOid(o?.id || null) }).catch(() => { if (on) setOid(null) })
    return () => { on = false }
  }, [pid, tour, lost, opponent, row.opponentId])

  useEffect(() => {
    if (!pid || !prop) { setHs(lost ? null : undefined); setHa(lost ? null : undefined); return }
    let on = true
    setHs(undefined); setHa(undefined)
    tennisLog(pid, tour, prop, surface, line).then(d => { if (on) setHs(d || {}) }).catch(() => { if (on) setHs({}) })
    tennisLog(pid, tour, prop, '', line).then(d => { if (on) setHa(d || {}) }).catch(() => { if (on) setHa({}) })
    return () => { on = false }
  }, [pid, tour, lost, prop, surface, line])

  useEffect(() => {
    if (!pid || !oid) { setH2h(lost || oid === null ? null : undefined); return }
    let on = true
    setH2h(undefined)
    tennisH2h(tour, pid, oid).then(d => { if (on) setH2h(d || null) }).catch(() => { if (on) setH2h(null) })
    return () => { on = false }
  }, [pid, tour, lost, oid])

  const surf = useMemo(() => tennisGames(hs), [hs])
  const all = useMemo(() => tennisGames(ha), [ha])
  const pick = (k: string): PropGame[] => (k === 'L5' ? surf.slice(0, 5) : k === 'L10' ? surf.slice(0, 10) : all.slice(0, 10))
  const wins: Win[] = [
    { key: 'L5', label: surface ? `L5 ${surface}` : 'L5', rate: overRate(pick('L5').map(g => g.value), line) },
    { key: 'L10', label: surface ? `L10 ${surface}` : 'L10', rate: overRate(pick('L10').map(g => g.value), line) },
    { key: 'ALL', label: 'All surf.', rate: overRate(pick('ALL').map(g => g.value), line) },
  ]
  const shown = pick(range).slice().reverse()

  const proj = num(result?.model_projection) ?? num(result?.projection) ?? row.projection
  const conf = num(result?.confidence) ?? row.confidence
  const edge = proj != null && line != null ? proj - line : null
  const lean = (String(result?.lean || '') || row.lean || (edge == null || edge === 0 ? '' : edge > 0 ? 'OVER' : 'UNDER')).toUpperCase()
  const st = sideTone(lean)
  const l10 = surf.slice(0, 10).map(g => g.value)
  const shownTour = who?.tour || (row.tourInferred ? '' : row.tour)

  const sub = [shownTour, opponent ? `vs ${opponent}` : '', surface,
               gameTime(row.startTs != null ? row.startTs * 1000 : Date.parse(row.startsAt))].filter(Boolean).join(' · ')
  // Only with his id: the Project tab auto-runs on the two ids.
  const goProject = onProject && who ? () => onProject({
    sport: 'tennis', player, opponent, playerId: who.id, opponentId: oid || '', tour: who.tour,
    surface: surface || 'Hard', court: row.tournament || '', prop, line: line != null ? String(line) : '',
  }) : null

  const chartState = who === null ? 'none' : who === undefined || hs === undefined ? 'loading' : 'ready'
  const n20 = num(hs?.player_matches)
  const foot = n20 ? `Last ${n20} on ${hs?.surface || 'all surfaces'} · ${Number(hs?.over || 0)}/${n20} over · avg ${one(hs?.average)}` : null

  // THE CARD'S KEY NUMBERS: each player's first three serve & return rows for
  // this prop (the same rows the Discord card prints), when a projection has
  // been run. The full comparison is the Serve & return section below.
  const keyStats = useMemo(() => {
    if (!result || !opponent) return null
    const [pr, or] = statRows(prop, result, surface)
    const k = (r: { label: string; text: string }): KeyStat => ({ label: shortLabel(r.label), text: r.text,
                                                                accent: /^Projected/.test(r.label) })
    return { left: { name: lastName(player), rows: pr.slice(0, 3).map(k) },
             right: { name: lastName(opponent), rows: or.slice(0, 3).map(k) } }
  }, [result, prop, surface, player, opponent])
  // At most three, so they hold one line: the win probability the props are
  // priced on, the head-to-head (with this surface's), and the expected sets.
  // The market's own price is in Ratings & market below.
  const facts: Fact[] = []
  const wp = num(result?.p1_win_prob)
  if (wp != null) facts.push({ k: 'Win prob', v: `${Math.round(wp)}%`, tone: wp >= 50 ? T.green : T.red })
  if (h2h && Number(h2h.total || 0) > 0) {
    const os = h2hOnSurface(h2h, surface)
    facts.push({ k: 'H2H', v: `${h2h.p1_wins}–${h2h.p2_wins}${os ? ` · ${surface} ${os.w}–${os.l}` : ''}` })
  }
  const sets = num(result?.expected_sets)
  if (sets != null) facts.push({ k: 'Exp. sets', v: sets.toFixed(2) })

  return (
    <View>
      <ProjectionCard sport="tennis" row={row} sub={sub} propLabel={prop} proj={proj} line={line}
                      lineLabel={bookName(row.book)} lean={lean} conf={conf}
                      wins={wins.map(w => ({ label: w.label, rate: w.rate }))}
                      avg={{ label: surface ? `Avg ${surface}` : 'L10 avg', value: mean(l10) }}
                      games={surf.slice(0, 10).reverse()} gamesWord={surface ? `on ${surface}` : 'matches'}
                      keyStats={keyStats} facts={facts} onProject={goProject} />
      <PropChips rows={siblings} current={row} onPick={onPick} />
      {between}
      <ChartPanel title={`${shortProp(prop)} · last matches`} wins={wins} value={range} onChange={setRange}
                  state={chartState} none="This player could not be matched to a profile." games={shown}
                  line={line} proj={proj} projTone={st.tone} book={row.book} foot={foot} />
      <LinesPanel lines={lines} />
      <TennisSide opponent={opponent} h2h={h2h} surface={surface}
                  pricedOn={[surface, row.tournament].filter(Boolean).join(' · ')} />
    </View>
  )
}

// ── THE HEAD-TO-HEAD COLUMN (P9) ────────────────────────────────────────────
function TennisSide({ opponent, h2h, surface, pricedOn }:
  { opponent: string; h2h: any; surface: string; pricedOn: string }) {
  const onSurf = h2hOnSurface(h2h, surface)
  const meetings: any[] = (Array.isArray(h2h?.matches) ? h2h.matches : []).slice(0, 6)
  const met = !!h2h && Number(h2h.total || 0) > 0
  return (
    <>
      {opponent ? (
        <Panel>
          <View style={s.opp}>
            <PlayerAvatar sport="tennis" name={opponent} size={36} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={ps.title} numberOfLines={1}>{opponent}</Text>
              <Text style={ps.note}>Head-to-head</Text>
            </View>
          </View>
          <View style={{ marginTop: 8 }}>
            {h2h === undefined ? (
              <View>{[0, 1, 2].map(i => <Skeleton key={i} h={14} style={{ marginTop: i ? 10 : 2 }} />)}</View>
            ) : !met ? <Text style={ps.none}>No head-to-head data.</Text> : (
              <>
                <PRow>
                  <Text style={[ps.cell, { flex: 1 }]}>Overall</Text>
                  <Text style={ps.num}>{h2h.p1_wins}–{h2h.p2_wins}</Text>
                </PRow>
                {onSurf ? (
                  <PRow>
                    <Text style={[ps.cell, { flex: 1 }]}>On {surface}</Text>
                    <Text style={ps.num}>{onSurf.w}–{onSurf.l}</Text>
                  </PRow>
                ) : null}
                {typeof h2h.ace_avg === 'number' || typeof h2h.df_avg === 'number' ? (
                  <PRow>
                    <Text style={[ps.cell, { flex: 1 }]}>In their meetings</Text>
                    <Text style={[ps.cell, { color: T.muted }]}>{one(h2h.ace_avg)} aces · {one(h2h.df_avg)} DFs</Text>
                  </PRow>
                ) : null}
                {meetings.map((m, i) => (
                  <PRow key={i}>
                    <Text style={[ps.dim, { minWidth: 58 }]}>{meetDate(m['Match Date'])}</Text>
                    <Text style={[ps.cell, { flex: 1 }]} numberOfLines={1}>{m.Tournament}</Text>
                    <Text style={[ps.num, { color: m.Result === 'W' ? T.green : T.red }]} numberOfLines={1}>
                      {m.Result} {m.Score}
                    </Text>
                  </PRow>
                ))}
              </>
            )}
          </View>
        </Panel>
      ) : null}
      <Panel title="Priced on">
        <Text style={ps.cell}>{pricedOn || '—'}</Text>
      </Panel>
    </>
  )
}

const s = StyleSheet.create({
  opp: { flexDirection: 'row', alignItems: 'center', gap: 10 },
})
