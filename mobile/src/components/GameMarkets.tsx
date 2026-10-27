// Spread and Moneyline for the team sports on the Project tab (website port
// 2026-10-27, J7/J8; operator 2026-10-24: "nfl and nba do not have a
// moneyline or spread subtab"). The NBA reads OUR team model — the numbers
// /nbaspread and /nbamoneyline print. The NFL reads the MARKET's own spread
// and total, as /nflspread and /nflgame do, and says so: a reading aid, not
// an edge.
//
// ONE RUN ANSWERS EVERY MODE. The backend sends the cover chance at every
// half point, so another spread, the moneyline, or the same game from the
// other bench reads off the answer already here; the Run button says
// "Answered below" rather than price the same game twice.
//
// NO CRESTS (App Store trademark ruling): every club is its abbreviation.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { Button, Card, Disclaimer, Empty, Muted } from './ui'
import { Skeleton } from './Skeleton'
import { OptionSheet } from './OptionSheet'
import { TeamLogo } from './Avatar'
import { CardGlow } from './Glow'
import { BigVerdict, Divider, DuelRow, Evidence, Figures, Tag, VsHead } from './charts'
import { FactTile, NumField, SelectField, pb } from './projectBits'
import { NbaGame, NbaSlate, NflGame, NflSlate, Venue, coverRule, errorText, fetchNbaSlate, fetchNflSlate,
         flipLine, flipVenue, halfPoint, impliedProb, lineText, mirrorGame, nbaVenueText, nflGameText, ordinal,
         priceText, pricingStart, projectNbaGame, projectNflGame, usePricingBusy } from '@/lib/projectdata'
import { kickoffLabel } from '@/lib/picks'
import type { SportKey } from '@/lib/sports'
import { F, T } from '@/theme'
import { select, success, tap, warn } from '@/lib/haptics'

export type GameMode = 'spread' | 'moneyline'

const NBA_NOTE = '⚠️ Team ratings only — tonight\'s injury report, rest and recent trades are not in this number.'
const NFL_NOTE = 'From the posted spread and total — a reading aid, not an edge.'

export function GameMarkets({ sport, mode }: { sport: SportKey; mode: GameMode }) {
  return sport === 'nfl' ? <NflGames mode={mode} /> : <NbaGames mode={mode} />
}

// ── NBA ─────────────────────────────────────────────────────────────────────
// Two clubs (the team model prices any pairing, as /nbaspread can), where it
// is played, and the spread or the book's price. Picking a game off the
// schedule fills the pair.
function NbaGames({ mode }: { mode: GameMode }) {
  const [slate, setSlate] = useState<NbaSlate | null>(null)   // null = still asking
  const [tick, setTick] = useState(0)
  const [team, setTeam] = useState('')
  const [opp, setOpp] = useState('')
  const [venue, setVenue] = useState<Venue>('')               // '' = read it off the schedule
  const [spread, setSpread] = useState('')
  const [odds, setOdds] = useState('')
  const [busy, setBusy] = useState(false)
  const [ans, setAns] = useState<{ key: string; res?: NbaGame; err?: string } | null>(null)
  const [sheet, setSheet] = useState<'game' | 'team' | 'opp' | 'venue' | null>(null)
  const anyBusy = usePricingBusy()
  const ctl = useRef<AbortController | null>(null)
  useEffect(() => () => { ctl.current?.abort() }, [])

  useEffect(() => {
    let alive = true
    fetchNbaSlate()
      .then(d => { if (alive) setSlate(d || { available: false }) })
      .catch(() => { if (alive) setSlate({ failed: true }) })
    return () => { alive = false }
  }, [tick])

  const names = useMemo(() => Object.fromEntries((slate?.teams || []).map(t => [t.abbr, t.name])) as Record<string, string>,
                        [slate])
  const teamOptions = useMemo(() => (slate?.teams || []).map(t => ({ value: t.abbr, label: `${t.name} (${t.abbr})` })),
                              [slate])
  const games = slate?.games || []
  const gameKey = (g: { home: string; away: string }) => `${g.away}@${g.home}`
  const picked = games.find(g => (g.away === team && g.home === opp) || (g.home === team && g.away === opp))

  // An answer shows only under the question it answers; the same game asked
  // from the other bench reads off its mirror image.
  const key = JSON.stringify([team, opp, venue])
  const flipped = JSON.stringify([opp, team, flipVenue(venue)])
  const res = useMemo(() => (ans?.res && ans.key === key ? ans.res
    : ans?.res && ans.key === flipped ? mirrorGame(ans.res) : null), [ans, key, flipped])
  const err = ans?.key === key ? ans.err ?? null : null

  const sp = spread === '' ? NaN : halfPoint(spread)
  const spOk = Number.isFinite(sp) && sp !== 0 && Math.abs(sp) <= 40
  const od = odds === '' || odds === '-' ? null : Number(odds)
  const odOk = od == null || (Number.isFinite(od) && Math.abs(od) >= 100)
  const ready = !!team && !!opp && team !== opp && (mode === 'spread' ? spOk : odOk)
  const missing = !team ? 'Pick a team' : !opp ? 'Pick the opponent'
    : team === opp ? 'Pick two different teams'
    : mode === 'spread' ? (spread === '' ? 'Enter the point spread' : 'Spread: -40 to 40, not 0')
    : 'Odds: 100 or more either way'
  const fresh = !!res
  const on = ready && !busy && !fresh && !anyBusy

  const pickGame = (k: string) => {
    const g = games.find(x => gameKey(x) === k)
    if (!g) return
    setTeam(g.away); setOpp(g.home); setVenue(''); setSpread(''); setOdds('')
  }
  // ⇄ flips the venue and the spread's sign with the sides; a price belongs
  // to one side, so it goes.
  const swap = () => {
    if (!team || !opp) return
    setTeam(opp); setOpp(team); setVenue(flipVenue(venue)); setSpread(flipLine(spread)); setOdds('')
  }

  const run = async () => {
    if (!on) return
    tap()
    const asked = key
    const done = pricingStart()
    setBusy(true)
    const c = new AbortController()
    ctl.current = c
    try {
      const d = await projectNbaGame({ team, opponent: opp, ...(venue ? { venue } : {}) }, c.signal)
      if (c.signal.aborted) return
      if (!d || d.available === false) { warn(); setAns({ key: asked, err: 'NBA pricing is not available right now.' }) }
      else if (d.error) { warn(); setAns({ key: asked, err: String(d.error) }) }
      else { setAns({ key: asked, res: d }); success() }
    } catch (e: any) {
      if (c.signal.aborted) return
      warn()
      setAns({ key: asked, err: errorText(e) })
    } finally {
      done()
      if (ctl.current === c) { setBusy(false); ctl.current = null }
    }
  }

  if (slate?.available === false) return <Empty title="NBA pricing unavailable" />
  if (slate?.failed) return <SlateRetry onRetry={() => { setSlate(null); setTick(t => t + 1) }} />
  if (!slate) return <SlateSkeleton />

  const venueOptions: { value: Venue; label: string }[] = [
    { value: '', label: 'From the schedule' },
    { value: 'home', label: `${team || 'Team'} at home` },
    { value: 'away', label: `${team || 'Team'} on the road` },
    { value: 'neutral', label: 'Neutral court' },
  ]
  return (
    <>
      <Card>
        {games.length ? (
          <SelectField label="Game · optional" style={{ marginBottom: T.s3 }} onPress={() => setSheet('game')}
                       value={picked ? `${picked.away} @ ${picked.home}${kickoffLabel(picked.tipoff) ? ` · ${kickoffLabel(picked.tipoff)}` : ''}`
                                     : 'Pick from the schedule'} />
        ) : null}
        <View style={{ flexDirection: 'row', alignItems: 'stretch', gap: 10 }}>
          <TeamTile label="Team" sport="nba" abbr={team} sub={names[team]} onPress={() => setSheet('team')} />
          <Swap can={!!team && !!opp} onSwap={swap} />
          <TeamTile label="Opponent" sport="nba" abbr={opp} sub={names[opp]} onPress={() => setSheet('opp')} />
        </View>
        <Divider />
        <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
          {mode === 'spread'
            ? <NumField label="Point spread" value={spread} onChange={setSpread} placeholder="-4.5" signed width={140} />
            : <NumField label="Odds · optional" value={odds} onChange={setOdds} placeholder="-150" signed width={140} />}
          <Muted size={12} style={{ flex: 1, lineHeight: 17 }}>
            {mode === 'spread' ? `From ${team || 'the team'}'s side: negative lays points, positive gets them.`
                               : `${team || 'The team'}'s American odds, for the edge. Blank = fair price only.`}
          </Muted>
        </View>
        <SelectField label="Venue" value={venueOptions.find(o => o.value === venue)?.label || 'From the schedule'}
                     onPress={() => setSheet('venue')} style={{ marginTop: 10 }} />
        <Button label={runLabel(busy, fresh, ready, anyBusy, missing)} onPress={run} disabled={!on} busy={busy}
                style={{ marginTop: T.s4 }} />
      </Card>

      {busy ? <ResultSkeleton /> : null}
      {err && !busy ? <Empty title="Couldn't project this one" hint={err} /> : null}
      {res && !busy ? (
        <>
          {mode === 'spread'
            ? <NbaSpread res={res} spread={spOk ? sp : null} />
            : <NbaMoneyline res={res} odds={odOk ? od : null} />}
          <NbaRatings res={res} />
          <Disclaimer />
        </>
      ) : null}

      <OptionSheet open={sheet === 'game'} title="Game" value={picked ? gameKey(picked) : ''}
                   options={games.map(gm => ({ value: gameKey(gm), label: `${gm.away} @ ${gm.home}`, sub: kickoffLabel(gm.tipoff) }))}
                   onSelect={pickGame} onClose={() => setSheet(null)} />
      <OptionSheet open={sheet === 'team'} title="Team" options={teamOptions} value={team}
                   onSelect={setTeam} onClose={() => setSheet(null)} />
      <OptionSheet open={sheet === 'opp'} title="Opponent" options={teamOptions} value={opp}
                   onSelect={setOpp} onClose={() => setSheet(null)} />
      <OptionSheet open={sheet === 'venue'} title="Venue" options={venueOptions} value={venue}
                   onSelect={setVenue} onClose={() => setSheet(null)} />
    </>
  )
}

// /nbaspread: the chance `team` covers, the push on a whole number, what
// covering takes in points, and the margin it all comes from.
function NbaSpread({ res, spread }: { res: NbaGame; spread: number | null }) {
  const tm = res.team, op = res.opponent
  const row = spread == null ? null : (res.covers || []).find(r => r[0] === spread) || null
  const pc = row && typeof row[1] === 'number' ? row[1] * 100 : null
  const pp = pc != null ? (row?.[2] || 0) * 100 : 0
  const po = pc != null ? (row?.[3] || 0) * 100 : null
  const covers = pc != null && po != null && pc >= po
  const tone = pc == null ? T.muted2 : covers ? T.green : T.red
  const m = res.margin || 0
  const pw = (res.p_win || 0) * 100
  return (
    <Card style={[pb.verdict, { borderColor: `${tone}55` }]}>
      <CardGlow color={tone} strength={0.24} />
      <GameHead sport="nba" team={tm} opp={op} name={res.team_name} sub={`vs ${res.opponent_name || op}`} />
      <Text style={g.venue}>{nbaVenueText(res)}</Text>
      <BigVerdict label={spread == null ? 'Point spread' : `Point spread · ${tm} ${lineText(spread)}`}
                  value={pc} tone={tone} ring="cover"
                  badge={pc == null ? 'Enter spread' : covers ? 'Covers' : 'No cover'}
                  sub={<>Projected margin <Text style={g.b}>{tm} {m >= 0 ? 'wins' : 'loses'} by {Math.abs(m).toFixed(1)}</Text></>} />
      {spread != null ? <Text style={g.rule}>{coverRule(spread, tm)}</Text> : null}
      <Divider />
      <Figures cells={[
        pc != null && po != null && spread != null ? [`${op} ${lineText(-spread)}`, `${po.toFixed(0)}%`, T.white, po] : null,
        pc != null && pp > 0 ? ['Push', `${pp.toFixed(0)}%`, T.muted, null] : null,
        ['Win prob', `${pw.toFixed(0)}%`, T.white, pw],
        ['Projected', typeof res.pts_team === 'number' && typeof res.pts_opp === 'number'
          ? `${res.pts_team.toFixed(0)}–${res.pts_opp.toFixed(0)}` : '—', T.white, null],
      ]} />
      <Text style={g.note}>{NBA_NOTE}</Text>
    </Card>
  )
}

// /nbamoneyline: each side's chance to win and the price that breaks even on it.
function NbaMoneyline({ res, odds }: { res: NbaGame; odds: number | null }) {
  const tm = res.team, op = res.opponent
  const pw = (res.p_win || 0) * 100, po = 100 - pw
  const fav = pw >= 50
  const tone = fav ? T.green : T.red
  const m = res.margin || 0
  return (
    <Card style={[pb.verdict, { borderColor: `${tone}55` }]}>
      <CardGlow color={tone} strength={0.24} />
      <GameHead sport="nba" team={tm} opp={op} name={res.team_name} sub={`vs ${res.opponent_name || op}`} />
      <Text style={g.venue}>{nbaVenueText(res)}</Text>
      <BigVerdict label={`To win · ${tm}`} value={pw} tone={tone} ring="win" badge={fav ? 'Favoured' : 'Underdog'}
                  sub={<>Fair price <Text style={g.b}>{priceText(res.fair_team)}</Text></>} />
      <Divider />
      <Figures cells={[
        [`${op} wins`, `${po.toFixed(0)}%`, T.white, po],
        [`${op} fair`, priceText(res.fair_opp), T.muted, null],
        [`${tm} margin`, `${m > 0 ? '+' : m < 0 ? '−' : ''}${Math.abs(m).toFixed(1)}`, T.white, null],
        ['Total', typeof res.total === 'number' ? res.total.toFixed(0) : '—', T.white, null],
      ]} />
      {odds != null ? <EdgePanel team={tm} odds={odds} pWin={res.p_win || 0} /> : null}
      <Text style={g.note}>{NBA_NOTE}</Text>
    </Card>
  )
}

// The typed price against the model. One price cannot be de-vigged, so the
// book's chance keeps its margin and the cell says so.
function EdgePanel({ team, odds, pWin }: { team: string; odds: number; pWin: number }) {
  const imp = impliedProb(odds)
  if (imp == null) return null
  const edge = (pWin - imp) * 100
  const up = edge > 0
  const cells: [string, string, string][] = [
    ['Book · with vig', `${(imp * 100).toFixed(1)}%`, T.white],
    ['Model', `${(pWin * 100).toFixed(1)}%`, T.white],
    ['Edge', `${up ? '+' : edge < 0 ? '−' : ''}${Math.abs(edge).toFixed(1)} pts`, up ? T.green : T.red],
  ]
  return (
    <View style={[g.edge, up && { backgroundColor: `${T.green}0F`, borderColor: `${T.green}4D` }]}>
      <Text style={pb.k}>Against {team} {priceText(odds)}</Text>
      <View style={{ flexDirection: 'row', gap: 10, marginTop: 8 }}>
        {cells.map(([k, v, tn]) => (
          <View key={k} style={{ flex: 1, minWidth: 0 }}>
            <Text style={g.cellK} numberOfLines={1}>{k}</Text>
            <Text style={[g.cellV, { color: tn }]} numberOfLines={1}>{v}</Text>
          </View>
        ))}
      </View>
    </View>
  )
}

// /nbaspread's "Where it comes from", as duel rows: offence and defence per
// 100 possessions and pace, each with its rank of 30. THE BARS ARE THE RANK
// (1st = full): the ratings sit within a few points of one another and would
// draw as two equal bars.
function NbaRatings({ res }: { res: NbaGame }) {
  const tm = res.team, op = res.opponent
  const a: any = res.team_ratings || {}, b: any = res.opp_ratings || {}
  const side = (r: any, k: string) => {
    const rank = r[`${k}_rank`]
    return { text: typeof r[k] === 'number' ? r[k].toFixed(1) : '—', sub: ordinal(rank),
             raw: typeof rank === 'number' ? ((31 - rank) / 30) * 100 : null, kind: 'pct' as const }
  }
  const played = (r: any) => ({ text: String(r.games ?? 0), sub: r.games === 1 ? 'game' : 'games' })
  const hca = res.hca || 0
  const prior = Math.max(a.prior_weight || 0, b.prior_weight || 0)
  return (
    <Evidence title="Where it comes from"
              footer="Per 100 possessions · ranks of 30: 1st = most scored / fewest allowed / fastest">
      <VsHead left={{ name: tm, sub: res.team_name, avatar: <TeamLogo sport="nba" team={tm} size={36} /> }}
              right={{ name: op, sub: res.opponent_name, avatar: <TeamLogo sport="nba" team={op} size={36} /> }} />
      <DuelRow label="Offense" a={side(a, 'ortg')} b={side(b, 'ortg')} dir={1} />
      <DuelRow label="Defense" a={side(a, 'drtg')} b={side(b, 'drtg')} dir={1} />
      <DuelRow label="Pace" a={side(a, 'pace')} b={side(b, 'pace')} />
      <DuelRow label="This season" a={played(a)} b={played(b)} />
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 12 }}>
        <Tag lit={!!hca}>{hca ? `Home court ${Math.abs(hca).toFixed(1)} pts to ${hca > 0 ? tm : op}` : 'Home court: none (neutral)'}</Tag>
        <Tag>{`Game pace ${typeof res.pace === 'number' ? res.pace.toFixed(1) : '—'} possessions`}</Tag>
        <Tag>{prior > 0 ? `Last season counts as ${prior} more games` : 'This season only'}</Tag>
      </View>
    </Evidence>
  )
}

// ── NFL ─────────────────────────────────────────────────────────────────────
// ONE club, as on the Prop mode: the opponent, the kick-off and the market's
// line are facts off the week's schedule, shown the moment the team is picked.
function NflGames({ mode }: { mode: GameMode }) {
  const [slate, setSlate] = useState<NflSlate | null>(null)
  const [tick, setTick] = useState(0)
  const [team, setTeam] = useState('')
  const [spread, setSpread] = useState('')    // the handicap, from the team's side
  const [busy, setBusy] = useState(false)
  const [ans, setAns] = useState<{ key: string; res?: NflGame; err?: string } | null>(null)
  const [sheet, setSheet] = useState(false)
  const anyBusy = usePricingBusy()
  const ctl = useRef<AbortController | null>(null)
  useEffect(() => () => { ctl.current?.abort() }, [])

  useEffect(() => {
    let alive = true
    fetchNflSlate()
      .then(d => { if (alive) setSlate(d || { ready: false }) })
      .catch(() => { if (alive) setSlate({ failed: true }) })
    return () => { alive = false }
  }, [tick])

  const names = useMemo(() => Object.fromEntries((slate?.teams || []).map(t => [t.abbr, t.name])) as Record<string, string>,
                        [slate])
  // Every club with a game this week, in kick-off order; every club when the
  // schedule could not be read, so the picker is never empty.
  const options = useMemo(() => {
    const gs = slate?.games || []
    if (!gs.length) return (slate?.teams || []).map(t => ({ value: t.abbr, label: `${t.name} (${t.abbr})`, sub: '' }))
    const out: { value: string; label: string; sub: string }[] = []
    const seen = new Set<string>()
    for (const gm of gs) {
      const when = kickoffLabel(gm.kickoff)
      for (const [t, o, at] of [[gm.away, gm.home, '@'], [gm.home, gm.away, 'vs']]) {
        if (seen.has(t)) continue
        seen.add(t)
        out.push({ value: t, label: `${names[t] || t} ${at} ${o}`, sub: when })
      }
    }
    return out
  }, [slate, names])
  // Soonest first, as the backend's lookup takes it: the team's NEXT game.
  const next = team ? (slate?.games || []).find(gm => gm.home === team || gm.away === team) || null : null
  const opp = next ? (next.home === team ? next.away : next.home) : ''
  const mkt = next && typeof next.spread_home === 'number' ? (next.home === team ? next.spread_home : -next.spread_home) : null

  const res = ans?.key === team ? ans.res ?? null : null
  const err = ans?.key === team ? ans.err ?? null : null
  const sp = spread === '' ? NaN : halfPoint(spread)
  const spOk = Number.isFinite(sp) && sp !== 0 && Math.abs(sp) <= 30
  const ready = !!team && (mode === 'moneyline' || spOk)
  const missing = !team ? 'Pick a team' : spread === '' ? 'Enter the handicap' : 'Handicap: -30 to 30, not 0'
  const fresh = !!res
  const on = ready && !busy && !fresh && !anyBusy

  const run = async () => {
    if (!on) return
    tap()
    const asked = team
    const done = pricingStart()
    setBusy(true)
    const c = new AbortController()
    ctl.current = c
    try {
      const d = await projectNflGame({ team }, c.signal)
      if (c.signal.aborted) return
      if (!d || d.ready === false) { warn(); setAns({ key: asked, err: 'NFL pricing is not available right now.' }) }
      else if (d.error) { warn(); setAns({ key: asked, err: String(d.error) }) }
      else { setAns({ key: asked, res: d }); success() }
    } catch (e: any) {
      if (c.signal.aborted) return
      warn()
      setAns({ key: asked, err: errorText(e) })
    } finally {
      done()
      if (ctl.current === c) { setBusy(false); ctl.current = null }
    }
  }

  if (slate?.ready === false) return <Empty title="NFL pricing unavailable" />
  if (slate?.failed) return <SlateRetry onRetry={() => { setSlate(null); setTick(t => t + 1) }} />
  if (!slate) return <SlateSkeleton />

  const when = next ? kickoffLabel(next.kickoff) : ''
  return (
    <>
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'stretch', gap: 10 }}>
          <TeamTile label="Team" sport="nfl" abbr={team} sub={names[team]} onPress={() => setSheet(true)} />
          <View style={pb.vs}><Text style={pb.vsText}>VS</Text></View>
          <FactTile label="Opponent comes from the schedule" name={opp || null} sport="nfl" sub={names[opp] || 'opponent'} />
        </View>
        {team ? (
          <Text style={g.market}>
            {next ? (
              <>
                {next.away} @ {next.home}{when ? ` · ${when}` : ''}
                {' · '}{mkt != null ? <>market <Text style={g.b}>{team} {lineText(mkt)}</Text></> : 'no spread posted yet'}
                {typeof next.total === 'number' ? ` · total ${next.total}` : ''}
              </>
            ) : 'No game on this week\'s schedule.'}
          </Text>
        ) : null}
        <Divider />
        {mode === 'spread' ? (
          <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
            <NumField label="Handicap" value={spread} onChange={setSpread} placeholder="-3.5" signed width={140} />
            <Muted size={12} style={{ flex: 1, lineHeight: 17 }}>
              From {team || 'the team'}'s side: negative lays points, positive gets them.
            </Muted>
          </View>
        ) : (
          <Muted size={12.5}>No line needed.</Muted>
        )}
        <Button label={runLabel(busy, fresh, ready, anyBusy, missing)} onPress={run} disabled={!on} busy={busy}
                style={{ marginTop: T.s4 }} />
      </Card>

      {busy ? <ResultSkeleton /> : null}
      {err && !busy ? <Empty title="Couldn't project this one" hint={err} /> : null}
      {res && !busy ? (
        <>
          {mode === 'spread' ? <NflSpread res={res} spread={spOk ? sp : null} /> : <NflMoneyline res={res} />}
          <Disclaimer />
        </>
      ) : null}

      <OptionSheet open={sheet} title="Team" options={options} value={team}
                   onSelect={setTeam} onClose={() => setSheet(false)} />
    </>
  )
}

// /nflspread: the chance `team` covers a handicap, Normal around the market's
// own margin — about 50% at the posted number BY CONSTRUCTION, which the card
// says rather than dressing it up.
function NflSpread({ res, spread }: { res: NflGame; spread: number | null }) {
  const tm = res.team, op = res.opponent
  const row = spread == null ? null : (res.covers || []).find(r => r[0] === spread) || null
  const pc = row && typeof row[1] === 'number' ? row[1] * 100 : null
  const covers = pc != null && pc >= 50
  const tone = pc == null ? T.muted2 : covers ? T.green : T.red
  const em = res.expected_margin || 0
  const wp = (res.win_prob || 0) * 100
  return (
    <Card style={[pb.verdict, { borderColor: `${tone}55` }]}>
      <CardGlow color={tone} strength={0.24} />
      <GameHead sport="nfl" team={tm} opp={op} name={res.team_name} sub={nflGameText(res)} />
      <BigVerdict label={spread == null ? 'Handicap' : `Handicap · ${tm} ${lineText(spread)}`}
                  value={pc} tone={tone} ring="cover"
                  badge={pc == null ? 'Enter spread' : covers ? 'Covers' : 'No cover'}
                  sub={<>Market margin <Text style={g.b}>{tm} {em >= 0 ? 'wins' : 'loses'} by {Math.abs(em).toFixed(1)}</Text></>} />
      <Divider />
      <Figures cells={[
        pc != null && spread != null ? [`${op} ${lineText(-spread)}`, `${(100 - pc).toFixed(0)}%`, T.white, 100 - pc] : null,
        ['Market spread', lineText(res.spread), T.white, null],
        ['Win prob', `${wp.toFixed(0)}%`, T.white, wp],
        ['Total', typeof res.total === 'number' ? String(res.total) : '—', T.white, null],
      ]} />
      <Text style={g.note}>
        {`sd ${typeof res.margin_sd === 'number' ? res.margin_sd : '—'} around the market's margin, so the posted number reads ≈50% · ${NFL_NOTE}`}
      </Text>
    </Card>
  )
}

// /nflgame: the market's spread as each side's chance to win, the price that
// breaks even on it, and the score the spread and total imply.
function NflMoneyline({ res }: { res: NflGame }) {
  const tm = res.team, op = res.opponent
  const wp = (res.win_prob || 0) * 100
  const fav = wp >= 50
  const tone = fav ? T.green : T.red
  return (
    <Card style={[pb.verdict, { borderColor: `${tone}55` }]}>
      <CardGlow color={tone} strength={0.24} />
      <GameHead sport="nfl" team={tm} opp={op} name={res.team_name} sub={nflGameText(res)} />
      <BigVerdict label={`To win · ${tm} · market`} value={wp} tone={tone} ring="win" badge={fav ? 'Favoured' : 'Underdog'}
                  sub={<>Fair price <Text style={g.b}>{priceText(res.fair_team)}</Text></>} />
      <Divider />
      <Figures cells={[
        [`${op} wins`, `${(100 - wp).toFixed(0)}%`, T.white, 100 - wp],
        [`${op} fair`, priceText(res.fair_opp), T.muted, null],
        ['Projected', typeof res.proj_for === 'number' && typeof res.proj_against === 'number'
          ? `${res.proj_for.toFixed(1)}–${res.proj_against.toFixed(1)}` : '—', T.white, null],
        ['Market', `${lineText(res.spread)}${typeof res.total === 'number' ? ` · ${res.total}` : ''}`, T.muted, null],
      ]} />
      <Text style={g.note}>{NFL_NOTE}</Text>
    </Card>
  )
}

// ── pieces ──────────────────────────────────────────────────────────────────
function runLabel(busy: boolean, fresh: boolean, ready: boolean, anyBusy: boolean, missing: string) {
  if (busy) return 'Projecting…'
  if (fresh) return ready ? 'Answered below' : missing
  if (!ready) return missing
  return anyBusy ? 'Another projection is running' : 'Run projection'
}

// A club, as a tile: its abbreviation in the circle, never a crest. A tap
// opens the picker, empty or filled.
function TeamTile({ label, abbr, sub, sport, onPress }:
  { label: string; abbr: string; sub?: string; sport: SportKey; onPress: () => void }) {
  return (
    <Pressable onPress={() => { tap(); onPress() }}
               style={({ pressed }) => [g.tile, abbr ? g.tileOn : g.tileEmpty, pressed && { opacity: 0.75 }]}>
      {abbr ? <TeamLogo sport={sport} team={abbr} size={58} ring={T.green} />
            : <View style={g.plus}><Text style={g.plusText}>+</Text></View>}
      <Text style={[g.tileName, !abbr && { color: T.muted }]} numberOfLines={1}>{abbr || label}</Text>
      <Text style={g.tileSub} numberOfLines={1}>{abbr ? sub || label : 'tap to choose'}</Text>
    </Pressable>
  )
}

// The VS medallion, which swaps the two sides once both are picked.
function Swap({ can, onSwap }: { can: boolean; onSwap: () => void }) {
  return (
    <Pressable onPress={() => { if (can) { select(); onSwap() } }} disabled={!can} hitSlop={8}
               style={[pb.vs, can && { borderColor: `${T.green}55` }]}>
      <Text style={[pb.vsText, can && { color: T.green, fontSize: 16 }]}>{can ? '⇄' : 'VS'}</Text>
    </Pressable>
  )
}

// The verdict's head for clubs: the abbreviation, the club's name and the
// matchup under it, the other club's abbreviation.
function GameHead({ sport, team, opp, name, sub }:
  { sport: SportKey; team: string; opp: string; name?: string; sub: string }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 11 }}>
      <TeamLogo sport={sport} team={team} size={44} ring={T.green} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={pb.headName} numberOfLines={1}>{name || team}</Text>
        <Text style={g.headSub} numberOfLines={1}>{sub}</Text>
      </View>
      <TeamLogo sport={sport} team={opp} size={34} />
    </View>
  )
}

function SlateRetry({ onRetry }: { onRetry: () => void }) {
  return (
    <View style={{ alignItems: 'center' }}>
      <Empty title="Couldn't load the teams" hint="The connection dropped before the clubs arrived." />
      <Button label="Try again" kind="ghost" onPress={() => { tap(); onRetry() }} style={{ minWidth: 180 }} />
    </View>
  )
}

function SlateSkeleton() {
  return (
    <Card>
      <View style={{ flexDirection: 'row', gap: 10 }}>
        <Skeleton h={124} r={14} style={{ flex: 1 }} />
        <Skeleton h={124} r={14} style={{ flex: 1 }} />
      </View>
      <Skeleton h={56} r={10} style={{ marginTop: 14 }} />
      <Skeleton h={52} r={14} style={{ marginTop: 20 }} />
    </Card>
  )
}

function ResultSkeleton() {
  return (
    <Card style={{ marginTop: T.s3 }}>
      <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
        <View style={{ flex: 1, gap: 8 }}>
          <Skeleton w={90} h={10} /><Skeleton w="60%" h={44} r={8} /><Skeleton w="45%" h={12} />
        </View>
        <Skeleton w={76} h={76} r={38} />
      </View>
    </Card>
  )
}

const g = StyleSheet.create({
  venue: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, lineHeight: 16, marginTop: 10 },
  b: { color: T.white, fontFamily: F.bodySemi },
  rule: { fontFamily: F.body, fontSize: 12, color: T.muted, lineHeight: 17, marginTop: 8 },
  note: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, lineHeight: 16, marginTop: T.s3 },
  market: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, lineHeight: 16, textAlign: 'center', marginTop: 10 },
  headSub: { fontFamily: F.body, fontSize: 12, color: T.muted2, marginTop: 1 },
  edge: { marginTop: T.s3, paddingHorizontal: 14, paddingVertical: 12, borderRadius: T.r2, borderWidth: 1,
          borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.03)' },
  cellK: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 1.1, textTransform: 'uppercase', color: T.muted2 },
  cellV: { fontFamily: F.condHeavy, fontSize: 19, marginTop: 3, fontVariant: ['tabular-nums'] },
  tile: { flex: 1, minWidth: 0, minHeight: 124, paddingVertical: 14, paddingHorizontal: 8, borderRadius: T.r2,
          alignItems: 'center', justifyContent: 'center' },
  tileOn: { backgroundColor: 'rgba(255,255,255,0.04)', borderWidth: 1, borderColor: T.glassLine },
  tileEmpty: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: T.glassLine },
  plus: { width: 50, height: 50, borderRadius: 25, alignItems: 'center', justifyContent: 'center',
          borderWidth: 1.5, borderStyle: 'dashed', borderColor: T.glassLineHi },
  plusText: { fontFamily: F.condBold, fontSize: 22, color: T.muted2 },
  tileName: { fontFamily: F.bodySemi, fontSize: 14, color: T.white, marginTop: 8, textAlign: 'center', lineHeight: 18 },
  tileSub: { fontFamily: F.body, fontSize: 11, color: T.muted2, marginTop: 2, textAlign: 'center' },
})
