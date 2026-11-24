// Project — price any matchup with the same engine that builds the board.
// Tennis: /api/prop/calculate (the bot's /prop). NFL and NBA: their own
// pricing endpoints, in TeamProject (Prop / Spread / Moneyline). One card to
// set it up, one button, one verdict card, and the evidence under it.
//
// ONE PRICING REQUEST IN FLIGHT PER SESSION (operator ruling 7): the Run
// button is disabled while a request is out (lib/projectdata), and leaving
// the screen aborts it. A cold player can take up to a minute on the backend,
// so the wait has its own placeholder and a line saying why.
//
// PRICED THE BOT'S WAY (website port 2026-10-27, J4; the website's FREEZE_LOG
// 28 work). Every hand-off re-checks the scheduled match and its auto-run
// waits for that check; the request carries the scheduled venue (as given
// when the picker does not list it), `qualifying` read off the raw tournament
// string, `indoor` only when the schedule says TRUE, and the scheduled start —
// pick_of_day._evaluate's payload. An answer is shown only while the form
// still asks the question it answers.
import { ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Text, View } from 'react-native'
import { useLocalSearchParams } from 'expo-router'
import { Screen } from '@/components/Screen'
import { Button, Card, Chip, EdgeCard, Empty, Muted, PageTitle, Segmented } from '@/components/ui'
import { Skeleton } from '@/components/Skeleton'
import { PlayerPicker, PickedPlayer } from '@/components/PlayerPicker'
import { OptionSheet } from '@/components/OptionSheet'
import { TeamProject } from '@/components/TeamProject'
import { ServeReturn } from '@/components/ServeReturn'
import { MatchContext } from '@/components/MatchContext'
import { BigLine, ConfRing, NumField, QueryBar, SelectField, Tile, pb } from '@/components/projectBits'
import { HeaderAccount } from '@/components/HeaderAccount'
import { PropBody } from '@/components/PropBody'
import { BigVerdict, Divider, EdgeScale, Evidence, Figures, GameChart, HitWindows } from '@/components/charts'
import { calcProp, fetchHistory, fetchNextMatch } from '@/lib/api'
import { resolveCourtName, useCourts, venueFor } from '@/lib/courts'
import { Hist, PROP_TYPES, SURFACES, fmt, fmtLine, fmtSigned, propHasHistory, shapeHistory,
         shortProp } from '@/lib/picks'
import { errorText, lineText, pricingStart, usePricingBusy } from '@/lib/projectdata'
import { blankRow, Book } from '@/lib/picks'
import { SportSwitch, useSport } from '@/lib/sports'
import { F, G, T, sideTone } from '@/theme'
import { success, tap, warn } from '@/lib/haptics'

const lastName = (n?: string | null) => (n || '').trim().split(/\s+/).slice(-1)[0] || ''

type Mode = 'prop' | 'spread' | 'match'
type Tour = 'ATP' | 'WTA'
// The scheduled match one check found, for one pair and one hand-off.
type Sched = { key: string; pair: string; surface: string; tournament: string; indoor: boolean | null;
               court: string; start: number | null }
const MODES: { key: Mode; label: string }[] = [
  { key: 'prop', label: 'Prop' }, { key: 'spread', label: 'Spread' }, { key: 'match', label: 'Match' }]
const TOURS: { key: Tour; label: string }[] = [{ key: 'ATP', label: 'ATP' }, { key: 'WTA', label: 'WTA' }]
const PROP_OPTIONS = PROP_TYPES.map(p => ({ value: p.key, label: p.key }))

const isNum = (v: string) => v !== '' && !isNaN(Number(v))
// Competitiveness arrives as a LABEL ("Clear favorite"), not a number; a
// rounded label printed "NaN%" (J10).
const compText = (v: unknown) => (typeof v === 'number' ? `${Math.round(v)}%` : typeof v === 'string' && v ? v : '—')

export default function Project() {
  const params = useLocalSearchParams<Record<string, string>>()
  const { sport } = useSport()
  return (
    <Screen>
      <PageTitle right={<HeaderAccount />}>Project</PageTitle>
      <SportSwitch />
      {/* Keyed by sport, so the NFL and NBA builders never share one prop,
          player or answer. */}
      {sport === 'tennis' ? <TennisProject params={params} /> : <TeamProject key={sport} sport={sport} params={params} />}
    </Screen>
  )
}

// The same tool without its own page frame, for the 1.4 shell's Projections
// sub-tab (a prop's "Full projection →" lands here with its hand-off params).
export function ProjectBody({ params }: { params: Record<string, string | undefined> }) {
  const { sport } = useSport()
  return sport === 'tennis' ? <TennisProject params={params} /> : <TeamProject key={sport} sport={sport} params={params} />
}

function TennisProject({ params }: { params: Record<string, string | undefined> }) {
  const courts = useCourts()
  const [mode, setMode] = useState<Mode>('prop')
  const [tour, setTour] = useState<Tour>('ATP')
  const [player, setPlayer] = useState<PickedPlayer | null>(null)
  const [opponent, setOpponent] = useState<PickedPlayer | null>(null)
  const [prop, setProp] = useState<string>(PROP_TYPES[0].key)
  const [surface, setSurface] = useState<string>('Hard')
  // '' = no specific venue: the generic surface pace, the bot's court=None.
  const [court, setCourt] = useState('')
  // The raw tournament string a handed-over or scheduled court was resolved
  // FROM. The picker shows the venue's name, and the name drops the draw — a
  // qualifying event's "…, Qualifying" resolves to the main event's venue —
  // while the bot reads `qualifying` off the raw string.
  const [courtFrom, setCourtFrom] = useState({ value: '', raw: '' })
  const [line, setLine] = useState('')
  const [spread, setSpread] = useState('')
  const [picking, setPicking] = useState<'player' | 'opponent' | null>(null)
  const [sheet, setSheet] = useState<'prop' | 'court' | null>(null)
  const [busy, setBusy] = useState(false)
  // Held with the question they answer, and shown only under it (askKey).
  const [ans, setAns] = useState<{ key: string; res?: any; err?: string } | null>(null)
  const [histRaw, setHist] = useState<{ key: string; hist: Hist } | null>(null)
  // A hand-off — or a Run tapped while the schedule check is out — waiting.
  const [autoRun, setAutoRun] = useState(false)
  // Which hand-off filled the form (its `t` stamp). Each one re-checks the
  // scheduled match, even for the pair already on screen.
  const [handoff, setHandoff] = useState('')
  const [scheduled, setScheduled] = useState<Sched | null>(null)
  // The last check (pair + hand-off) that FINISHED, found or not.
  const [checkedFor, setCheckedFor] = useState<string | null>(null)
  // The form is folded into a bar while an answer (or a run) is on screen,
  // until Edit opens it again (1.3, QueryBar).
  const [editing, setEditing] = useState(false)
  const anyBusy = usePricingBusy()
  const ctl = useRef<AbortController | null>(null)

  // Leaving the screen cancels whatever is in flight.
  useEffect(() => () => { ctl.current?.abort() }, [])

  const switchTour = (t: Tour) => {
    if (t === tour) return
    setTour(t); setCourt(''); setPlayer(null); setOpponent(null); setAutoRun(false)
  }

  // ── ARRIVED FROM A PICK ───────────────────────────────────────────────────
  // The sheet hands over names, ids (when it could resolve them), surface,
  // tournament, prop and line. With both ids and a line the projection runs
  // on its own — once the scheduled match has been checked (below).
  useEffect(() => {
    if (!params?.t || (params.sport && params.sport !== 'tennis')) return
    const t: Tour = params.tour === 'WTA' ? 'WTA' : 'ATP'
    const sf = params.surface || surface
    setMode('prop'); setTour(t)
    if (params.surface) setSurface(params.surface)
    // RESOLVED TO A PICKER NAME, else SENT AS GIVEN — never as no venue. The
    // slate's string ("Shanghai, China") is what the backend resolves to its
    // pace index; an empty court throws that away.
    const handed = venueFor(params.court || '', courts, t, sf)
    setCourt(handed)
    setCourtFrom({ value: handed, raw: params.court || '' })
    if (params.prop) setProp(params.prop)
    setLine(params.line || '')
    setPlayer(params.playerId ? { id: params.playerId, name: params.player || '', tour: t, currentRank: null } : null)
    setOpponent(params.opponentId ? { id: params.opponentId, name: params.opponent || '', tour: t, currentRank: null } : null)
    setAns(null); setHist(null)
    // Without both ids the form arrives filled and the reader picks the
    // players: nothing fires a projection against someone we guessed at.
    setAutoRun(Boolean(params.playerId && params.opponentId && params.line))
    setHandoff(params.t)
    setEditing(false)
  }, [params?.t])   // eslint-disable-line react-hooks/exhaustive-deps

  // ── THE SURFACE AND VENUE COME FROM THE SCHEDULED MATCH ───────────────────
  // Once per pair per hand-off, so a deliberate change afterwards sticks (the
  // chips still answer "what would this be on clay").
  const pairKey = player?.id && opponent?.id ? `${player.id}|${opponent.id}` : ''
  const checkKey = pairKey ? `${pairKey}|${handoff}` : ''
  // A scheduled match only ever describes the pair it was fetched for.
  const sched = scheduled?.pair === pairKey ? scheduled : null
  const courtRaw = court && court === courtFrom.value ? courtFrom.raw : court
  // The bot's two venue flags. `indoor` holds only while the form still
  // prices the scheduled surface and venue: a what-if at another court is not
  // that court's roof.
  const qualifying = /qualif/i.test(courtRaw)
  const indoor = sched?.indoor === true && court === sched.court && (!sched.surface || sched.surface === surface)
  const start = sched?.start ?? null

  useEffect(() => {
    if (!checkKey || !player || !opponent) return undefined
    if (scheduled?.key === checkKey) return undefined
    let alive = true
    const t = player.tour || tour
    fetchNextMatch(player.id, t).then(nm => {
      if (!alive) return
      // Only trusted when it is THIS matchup — after a withdrawal the
      // player's next match is someone else's.
      if (nm && String(nm.opponent_id || '') === String(opponent.id)) {
        const sf = nm.surface || surface
        // The scheduled match's own venue, resolved for its own surface and
        // sent as given when the picker does not list it. With no venue named
        // at all, a changed surface re-resolves the court on screen for the
        // new surface (cleared if nothing resolves there) — never a court left
        // over from the other surface.
        let venue = venueFor(nm.tournament || '', courts, t, sf)
        let raw = nm.tournament || ''
        if (!venue) {
          venue = sf === surface ? court : resolveCourtName(courtRaw, courts, t, sf)
          raw = courtRaw
        }
        setScheduled({ key: checkKey, pair: pairKey, surface: nm.surface || '', tournament: nm.tournament || '',
                       indoor: typeof nm.indoor === 'boolean' ? nm.indoor : null, court: venue,
                       start: typeof nm.start_timestamp === 'number' && nm.start_timestamp > 0 ? nm.start_timestamp : null })
        if (sf !== surface) setSurface(sf)
        setCourt(venue)
        setCourtFrom({ value: venue, raw })
      }
      setCheckedFor(checkKey)
    }).catch(() => { if (alive) setCheckedFor(checkKey) })
    return () => { alive = false }
  }, [checkKey])   // eslint-disable-line react-hooks/exhaustive-deps
  const checking = !!checkKey && checkedFor !== checkKey && scheduled?.key !== checkKey

  const courtOptions = useMemo(() => {
    const list = courts?.[tour]?.[surface] || []
    const opts = [{ value: '', label: 'No specific venue', sub: 'generic surface pace' }]
      .concat(list.map(c => ({ value: c.name, label: c.name, sub: c.cpr != null ? `pace ${c.cpr}` : '' })))
    // A handed-over or scheduled venue the list spells differently is still
    // what will be sent, so it is listed: what is shown is what is sent.
    if (court && !opts.some(o => o.value === court)) opts.push({ value: court, label: court, sub: 'as scheduled' })
    return opts
  }, [courts, tour, surface, court])

  const ready = !!player && !!opponent && (mode === 'prop' ? isNum(line) : mode === 'spread' ? isNum(spread) : true)
  const missing = !player ? 'Add a player' : !opponent ? 'Add an opponent'
    : mode === 'prop' && !isNum(line) ? 'Enter the book line'
    : mode === 'spread' && !isNum(spread) ? 'Enter the games spread' : 'Run projection'

  // ── AN ANSWER IS SHOWN ONLY UNDER ITS OWN QUESTION (J4) ───────────────────
  // A hand-off used to auto-run before the schedule check finished, so a
  // number priced on the handed-over surface could land after the check had
  // corrected it and sit under the corrected surface. Everything the request
  // carries is in the key: an answer, error or game log whose matchup, venue,
  // flags, mode, prop or line no longer match the form is not displayed — and
  // shows again if the form returns to that question.
  const askKey = JSON.stringify([mode, pairKey, player?.tour || tour, surface, court, indoor, qualifying,
    mode === 'prop' ? prop : '', mode === 'prop' ? (isNum(line) ? Number(line) : line) : '',
    mode === 'spread' ? (isNum(spread) ? Number(spread) : spread) : ''])
  const res = ans?.key === askKey ? ans.res ?? null : null
  const err = ans?.key === askKey ? ans.err ?? null : null
  const hist = histRaw?.key === askKey ? histRaw.hist : null

  const run = async () => {
    if (!ready || busy || anyBusy || !player || !opponent) return
    setAutoRun(false)
    setEditing(false)
    const asked = askKey
    const done = pricingStart()
    setBusy(true)
    const c = new AbortController()
    ctl.current = c
    const ln = Number(line)
    try {
      const data = await calcProp({
        player_id: player.id, opponent_id: opponent.id,
        player_name: player.name, opponent_name: opponent.name,
        tour: player.tour || tour, surface, court,
        qualifying,
        ...(indoor ? { indoor: true } : {}),
        // The scheduled start of THIS pair's match, as the bot sends it — the
        // backend reads it for its schedule and weather readings only.
        ...(start != null ? { start_timestamp: start } : {}),
        // Total Games is the family the match and spread answers settle on, so
        // those modes ask for it and read the match-level fields off it.
        prop_type: mode === 'prop' ? prop : 'Total Games',
        prop_line: mode === 'prop' ? ln : 0,
        ...(mode === 'spread' ? { spread: Number(spread) } : {}),
      }, c.signal)
      if (c.signal.aborted) return
      // The match history is the prop page's own read now (J1): nothing here
      // fetches it a second time (review of 94ae927).
      setAns({ key: asked, res: data }); success()
    } catch (e: any) {
      if (c.signal.aborted) return
      warn()
      setAns({ key: asked, err: errorText(e) })
    } finally {
      done()
      if (ctl.current === c) { setBusy(false); ctl.current = null }
    }
  }
  // A Run tapped while this pair's schedule check is still out waits for it,
  // as a hand-off does, so the number is priced on the scheduled surface and
  // venue rather than on whatever the form held a moment before.
  const go = () => {
    if (!ready || busy || anyBusy) return
    tap()
    if (checking) { setAutoRun(true); return }
    run()
  }
  // AFTER run(), and not before the schedule check for this pair and hand-off
  // has finished, found or not. `busy` is watched too, so a hand-off that
  // lands mid-run still runs once that run ends.
  useEffect(() => {
    if (autoRun && ready && !busy && !anyBusy && !checking) { setAutoRun(false); run() }
  }, [autoRun, ready, busy, anyBusy, checking])  // eslint-disable-line react-hooks/exhaustive-deps
  // A waiting run belongs to the question as it stood. A form the reader has
  // since emptied does not fire it later, half-typed, when it fills again.
  useEffect(() => { if (autoRun && !ready) setAutoRun(false) }, [autoRun, ready])

  const waiting = autoRun && checking
  const runLabel = busy ? 'Projecting…' : !ready ? missing : waiting ? 'Checking the schedule…'
    : anyBusy ? 'Another projection is running' : 'Run projection'
  const folded = !editing && !!player && !!opponent && (busy || !!res)
  const askedText = mode === 'prop' ? `${prop} ${isNum(line) ? fmtLine(Number(line)) : line}`
    : mode === 'spread' ? `Spread ${isNum(spread) ? lineText(Number(spread)) : spread}` : 'Match'

  return (
    <>
      <Segmented options={MODES} value={mode} onChange={setMode} compact />

      {/* ── THE MATCHUP ── folded into one bar while an answer is shown */}
      {folded ? (
        <QueryBar sport="tennis" names={[player?.name, opponent?.name]}
                  title={`${lastName(player?.name)} vs ${lastName(opponent?.name)}`}
                  sub={[askedText, surface, court].filter(Boolean).join(' · ')}
                  busy={busy} onEdit={() => setEditing(true)} />
      ) : (
      <Card>
        <Segmented options={TOURS} value={tour} onChange={switchTour} compact />
        <View style={{ flexDirection: 'row', alignItems: 'stretch', gap: 10 }}>
          <Tile label="Player" name={player?.name} sport="tennis" sub={player?.currentRank ? `#${player.currentRank}` : undefined}
                onPress={() => setPicking('player')} onClear={() => { setPlayer(null); setAutoRun(false) }} />
          <View style={pb.vs}><Text style={pb.vsText}>VS</Text></View>
          <Tile label="Opponent" name={opponent?.name} sport="tennis" sub={opponent?.currentRank ? `#${opponent.currentRank}` : undefined}
                onPress={() => setPicking('opponent')} onClear={() => { setOpponent(null); setAutoRun(false) }} />
        </View>

        <Divider />

        {mode === 'prop' ? (
          <View style={{ flexDirection: 'row', gap: 10 }}>
            <SelectField label="Prop" value={prop} onPress={() => setSheet('prop')} style={{ flex: 1 }} />
            <NumField label="Book line" value={line} onChange={setLine} placeholder="4.5" />
          </View>
        ) : mode === 'spread' ? (
          <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
            <NumField label="Games spread" value={spread} onChange={setSpread} placeholder="-4.5" signed width={140} />
            <Muted size={12} style={{ flex: 1, lineHeight: 17 }}>
              From {player ? player.name.split(' ').slice(-1)[0] : 'the player'}'s side: negative gives games, positive gets them.
            </Muted>
          </View>
        ) : (
          <Muted size={12.5} style={{ lineHeight: 18 }}>
            No line needed. This prices the match itself — who wins, how long it runs and how close it should be.
          </Muted>
        )}

        <View style={{ flexDirection: 'row', gap: 8, marginTop: T.s3, flexWrap: 'wrap' }}>
          {SURFACES.map(sf => (
            <Chip key={sf} active={surface === sf} onPress={() => { setSurface(sf); setCourt('') }}>{sf}</Chip>
          ))}
        </View>
        <SelectField label="Venue" value={court || 'No specific venue'} onPress={() => setSheet('court')} style={{ marginTop: 10 }} />
        {sched?.surface ? (
          <Text style={[pb.sched, sched.surface !== surface && { color: T.amber }]}>
            {sched.surface === surface
              ? `Scheduled: ${sched.surface}${sched.tournament ? ` · ${sched.tournament}` : ''}`
              : `This match is scheduled on ${sched.surface}${sched.tournament ? ` (${sched.tournament})` : ''} — you are projecting it on ${surface}.`}
          </Text>
        ) : null}

        <Button label={runLabel} onPress={go} disabled={!ready || anyBusy || waiting} busy={busy}
                style={{ marginTop: T.s4 }} />
      </Card>
      )}

      {busy ? (
        <Card style={{ marginTop: T.s3 }}>
          <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
            <View style={{ flex: 1, gap: 8 }}>
              <Skeleton w={90} h={10} /><Skeleton w="60%" h={44} r={8} /><Skeleton w="45%" h={12} />
            </View>
            <Skeleton w={76} h={76} r={38} />
          </View>
          <Muted size={11.5} style={{ marginTop: 12 }}>A player not seen today can take a minute to pull.</Muted>
        </Card>
      ) : null}

      {err && !busy ? <Empty title="Couldn't project this one" hint={err} /> : null}

      {res && !busy && player && opponent ? (
        <>
          {mode === 'spread' ? <SpreadVerdict res={res} spread={spread} player={player} opponent={opponent} surface={surface} court={court} />
           : mode === 'match' ? <MatchVerdict res={res} player={player} opponent={opponent} surface={surface} court={court} />
           : <PropResult res={res} hist={hist} prop={prop} line={line} player={player} opponent={opponent}
                         surface={surface} court={court}>
               {/* The evidence behind the number, the rows Discord shows,
                   between the verdict and the bar chart (website 2026-10-29,
                   operator: "serve and return should be shown before last 5
                   bar graphs"). PROP ONLY: a serve table under a match verdict
                   answers a question that verdict did not ask. */}
               <ServeReturn prop={prop} res={res} surface={surface} playerName={player.name} opponentName={opponent.name} />
             </PropResult>}

          {/* Ratings, market, schedule and conditions — in every mode, since
              they describe the match rather than one prop. Readings only. */}
          <MatchContext ctx={res.match_context} playerName={player.name} opponentName={opponent.name} />

          {res.explanation ? (
            <Evidence title="The read" accent={G.brand}>
              <Text style={pb.read}>{res.explanation}</Text>
            </Evidence>
          ) : null}
          <Muted size={10.5} style={{ textAlign: 'center', marginTop: 16 }}>Projections are for informational purposes only.</Muted>
        </>
      ) : null}

      {!res && !busy && !err && (!player || !opponent) ? (
        <Empty title="Pick a matchup"
               hint={mode === 'prop' ? 'Choose both players, a prop and the book line.' : 'Choose both players.'} />
      ) : null}

      <PlayerPicker open={picking !== null} label={picking === 'opponent' ? 'Opponent' : 'Player'} tour={tour}
                    onClose={() => setPicking(null)}
                    onPick={p => {
                      // Not switchTour: that clears both players, and this
                      // fires BECAUSE one was just chosen.
                      if (picking === 'player') { setPlayer(p); if (p.tour !== tour) { setTour(p.tour); setCourt('') } }
                      else setOpponent(p)
                      setAutoRun(false); setPicking(null)
                    }} />
      <OptionSheet open={sheet === 'prop'} title="Prop" options={PROP_OPTIONS} value={prop}
                   onSelect={setProp} onClose={() => setSheet(null)} />
      <OptionSheet open={sheet === 'court'} title={`Venue · ${tour} ${surface}`} options={courtOptions} value={court}
                   onSelect={setCourt} onClose={() => setSheet(null)} />
    </>
  )
}

// ── pieces ──────────────────────────────────────────────────────────────────
function Head({ player, opponent, surface, court }:
  { player: PickedPlayer; opponent: PickedPlayer; surface: string; court: string }) {
  return (
    <View>
      <Text style={pb.headName} numberOfLines={1}>{player.name}</Text>
      <Muted size={12.5}>vs {opponent.name} · {surface}{court ? ` · ${court}` : ''}</Muted>
    </View>
  )
}

// Today's date in New York, the slate calendar the board and picks use.
const etToday = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' })

// ── THE TENNIS PROP RESULT (J1, 2026-10-27) ─────────────────────────────────
// The prop page's body — header tiles, hit chart with its windows, lines,
// head-to-head — the same one the Board and Picks open (components/PropBody),
// handed the answer just run so nothing is priced twice. The line is the one
// typed here, so it reads "Your line", not a book's.
function PropResult({ res, prop, line, player, opponent, surface, court, children }:
  { res: any; hist?: Hist | null; prop: string; line: string; player: PickedPlayer; opponent: PickedPlayer;
    surface: string; court: string; children?: ReactNode }) {
  const row = useMemo(() => {
    const r = blankRow('tennis', '' as Book, etToday())
    const proj = typeof res?.model_projection === 'number' ? res.model_projection : null
    const ln = isNum(line) ? Number(line) : null
    const edge = proj != null && ln != null ? Math.round((proj - ln) * 10) / 10 : null
    Object.assign(r, {
      key: `project|tennis|${player.id}|${opponent.id}|${prop}|${line}`,
      player: player.name, opponent: opponent.name, playerId: String(player.id), opponentId: String(opponent.id),
      tour: player.tour, tourInferred: false, surface, tournament: court, propType: prop, line: ln,
      projection: proj, edge,
      lean: res?.lean || (edge == null ? '' : edge > 0 ? 'OVER' : edge < 0 ? 'UNDER' : ''),
      confidence: typeof res?.confidence === 'number' ? res.confidence : null,
    })
    return r
  }, [res, prop, line, player.id, opponent.id, surface, court])  // eslint-disable-line react-hooks/exhaustive-deps
  return <PropBody row={row} result={res} between={children} />
}

function SpreadVerdict({ res, spread, player, opponent, surface, court }:
  { res: any; spread: string; player: PickedPlayer; opponent: PickedPlayer; surface: string; court: string }) {
  const cover = typeof res.spread_p_cover === 'number' ? res.spread_p_cover * 100 : null
  const covers = cover != null && cover >= 50
  const tone = cover == null ? T.muted2 : covers ? T.green : T.red
  const margin = res.spread_margin_proj
  // NO ANSWER IS NOT "DOES NOT COVER" (J10): with no cover probability back,
  // the badge used to give a verdict the model never gave.
  const badge = cover == null ? 'No answer' : covers ? 'Covers' : 'No cover'
  // The win probability the SPREAD was priced on (J10). It blends the market
  // moneyline the way the games-won and break-point props do, so the cover
  // answer and this number describe one match.
  const wp = typeof res.spread_win_prob === 'number' ? res.spread_win_prob
    : typeof res.p1_win_prob === 'number' ? res.p1_win_prob : null
  const comp = res.competitiveness
  return (
    <EdgeCard colors={cover == null ? G.neutral : covers ? G.over : G.under} style={{ marginTop: T.s3 }}>
      <Head player={player} opponent={opponent} surface={surface} court={court} />
      <BigVerdict label={`Games spread ${lineText(Number(spread))}`} value={cover} badge={badge} tone={tone} ring="cover"
                  sub={<>Projected margin <Text style={{ color: T.white, fontFamily: F.bodySemi }}>
                    {cover != null && typeof margin === 'number' ? `${fmtSigned(margin)} games` : '—'}</Text></>} />
      <Divider />
      <Figures cells={[
        ['Win probability', wp != null ? `${Math.round(wp)}%` : '—', T.white, wp],
        ['Expected sets', typeof res.expected_sets === 'number' ? res.expected_sets.toFixed(2) : '—', T.white, null],
        ['Format', res.match_format_label || '—', T.muted, null],
        ['How close', compText(comp), T.white, typeof comp === 'number' ? comp : null],
      ]} />
    </EdgeCard>
  )
}

function MatchVerdict({ res, player, opponent, surface, court }:
  { res: any; player: PickedPlayer; opponent: PickedPlayer; surface: string; court: string }) {
  const wp = typeof res.p1_win_prob === 'number' ? res.p1_win_prob : null
  const fav = wp != null && wp >= 50
  const tone = wp == null ? T.muted2 : fav ? T.green : T.red
  const comp = res.competitiveness
  return (
    <EdgeCard colors={wp == null ? G.neutral : fav ? G.over : G.under} style={{ marginTop: T.s3 }}>
      <Head player={player} opponent={opponent} surface={surface} court={court} />
      <BigVerdict label="To win the match" value={wp} badge={wp == null ? 'No answer' : fav ? 'Favoured' : 'Underdog'}
                  tone={tone} ring="win"
                  sub={<>{res.match_format_label || 'Best of 3'} · <Text style={{ color: T.white, fontFamily: F.bodySemi }}>
                    {typeof res.expected_sets === 'number' ? `${res.expected_sets.toFixed(2)} sets` : '—'}</Text> expected</>} />
      <Divider />
      <Figures cells={[
        ['Total games', typeof res.tg_model_proj === 'number' ? res.tg_model_proj.toFixed(1) : '—', T.white, null],
        ['How close', compText(comp), T.white, typeof comp === 'number' ? comp : null],
        ['Gap', typeof res.win_prob_gap === 'number' ? `${Math.round(res.win_prob_gap)}%` : '—', T.muted, null],
        ['Conditions', res.environment_label || '—', T.muted, null],
      ]} />
    </EdgeCard>
  )
}
