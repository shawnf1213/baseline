// Project, for NFL and NBA, in three modes (website port 2026-10-27, J5):
//   Prop       the same question as tennis asked of a different sport. One
//              player (the opponent is a fact from the schedule, not a
//              choice), a prop from /api/{sport}/props, the book line, Run.
//   Spread     GameMarkets: the NBA team model, the NFL market's spread.
//   Moneyline  the same answer read as each side's chance to win.
// EACH MODE KEEPS WHAT WAS TYPED AND ANSWERED while another shows: the Prop
// builder stays mounted, and Spread/Moneyline mount on their first visit and
// stay. A hand-off from the board or a pick is always a prop, so a new
// hand-off returns the screen to Prop.
//
// The Prop verdict card reads only the fields the Discord card shows — never
// a confidence breakdown or the model inputs.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native'
import { Button, Card, Empty, Muted, Segmented } from './ui'
import { Skeleton } from './Skeleton'
import { Sheet } from './Sheet'
import { OptionSheet } from './OptionSheet'
import { Divider, EdgeScale, Figures, GameChart, HitWindows } from './charts'
import { H2HCard, VsOpponentCard } from './Matchup'
import { BigLine, ConfRing, FactTile, NumField, QueryBar, SelectField, Tile, pb } from './projectBits'
import { PlayerAvatar } from './Avatar'
import { CardGlow } from './Glow'
import { GameMarkets } from './GameMarkets'
import { PropBody } from './PropBody'
import { fetchNbaPlayer, fetchNbaProps, fetchNflPlayer, fetchNflProps, projectNba, projectNfl,
         searchNba, searchNfl } from '@/lib/api'
import { Book, Hist, NBA_PROPS, NFL_PROPS, blankRow, fmt, fmtLine, fmtSigned, nbaHistory, nflHistory, propLabel } from '@/lib/picks'
import { errorText, pricingStart, usePricingBusy } from '@/lib/projectdata'
import type { SportKey } from '@/lib/sports'
import { F, T, sideTone } from '@/theme'
import { success, tap, warn } from '@/lib/haptics'

type Player = { name: string; team: string; position?: string; games?: number | null }
type Prop = { key: string; label: string }
type TeamMode = 'prop' | 'spread' | 'moneyline'
const TEAM_MODES: { key: TeamMode; label: string }[] = [
  { key: 'prop', label: 'Prop' }, { key: 'spread', label: 'Spread' }, { key: 'moneyline', label: 'Moneyline' }]

export function TeamProject({ sport, params }: { sport: SportKey; params: Record<string, string | undefined> }) {
  const [mode, setMode] = useState<TeamMode>('prop')
  const [gamesOpened, setGamesOpened] = useState(false)
  // A NEW HAND-OFF RETURNS TO PROP, set during render rather than in an
  // effect so the hand-off's own render already shows the Prop builder.
  const [tapSeen, setTapSeen] = useState(params?.t)
  if (params?.t && params.sport === sport && params.t !== tapSeen) {
    setTapSeen(params.t)
    setMode('prop')
  }
  const pick = (k: TeamMode) => { setMode(k); if (k !== 'prop') setGamesOpened(true) }
  return (
    <>
      <Segmented options={TEAM_MODES} value={mode} onChange={pick} compact />
      <View style={{ display: mode === 'prop' ? 'flex' : 'none' }}>
        <PropProject sport={sport} params={params} />
      </View>
      {gamesOpened ? (
        <View style={{ display: mode === 'prop' ? 'none' : 'flex' }}>
          <GameMarkets sport={sport} mode={mode === 'moneyline' ? 'moneyline' : 'spread'} />
        </View>
      ) : null}
    </>
  )
}

// ── PROP ────────────────────────────────────────────────────────────────────
function PropProject({ sport, params }: { sport: SportKey; params: Record<string, string | undefined> }) {
  const [props, setProps] = useState<Prop[] | null>(null)
  const [avail, setAvail] = useState<boolean | null>(null)
  const [prop, setProp] = useState<string>(sport === 'nfl' ? 'receiving_yards' : 'pts')
  const [player, setPlayer] = useState<Player | null>(null)
  const [line, setLine] = useState('')
  const [picking, setPicking] = useState(false)
  const [sheet, setSheet] = useState(false)
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState<any>(null)
  const [hist, setHist] = useState<Hist | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [autoRun, setAutoRun] = useState(false)
  // The form folds into a bar while an answer (or a run) is on screen, until
  // Edit opens it again (1.3, QueryBar).
  const [editing, setEditing] = useState(false)
  // One pricing request in flight per session — across this builder and the
  // Spread/Moneyline one mounted beside it (lib/projectdata).
  const anyBusy = usePricingBusy()
  const ctl = useRef<AbortController | null>(null)
  useEffect(() => () => { ctl.current?.abort() }, [])

  useEffect(() => {
    let alive = true
    ;(sport === 'nfl' ? fetchNflProps() : fetchNbaProps()).then(d => {
      if (!alive) return
      const ok = sport === 'nfl' ? !!d?.ready : !!d?.available
      const list: Prop[] = (d?.props || []).map((p: any) => ({ key: String(p.key ?? p.value), label: String(p.label || p.key || p.value) }))
      setAvail(ok); setProps(list.length ? list : (sport === 'nfl' ? [...NFL_PROPS] : [...NBA_PROPS]).map(p => ({ key: p.key, label: p.label })))
    }).catch(() => { if (alive) { setAvail(false); setProps([]) } })
    return () => { alive = false }
  }, [sport])

  const clearResult = () => { setRes(null); setHist(null); setErr(null) }

  // Arrived from a pick or a board row.
  useEffect(() => {
    if (!params?.t || params.sport !== sport) return
    if (params.prop) setProp(params.prop)
    setLine(params.line || '')
    setPlayer(params.player ? { name: params.player, team: params.team || '' } : null)
    clearResult()
    setAutoRun(Boolean(params.player && params.line))
    setEditing(false)
  }, [params?.t])   // eslint-disable-line react-hooks/exhaustive-deps

  const isNum = (v: string) => v !== '' && !isNaN(Number(v))
  const ready = !!player && !!prop && isNum(line)
  const missing = !player ? 'Add a player' : !isNum(line) ? 'Enter the book line'
    : anyBusy && !busy ? 'Another projection is running' : 'Run projection'

  const run = async () => {
    if (!ready || busy || anyBusy || !player) return
    tap(); setAutoRun(false); setEditing(false); setBusy(true); clearResult()
    const done = pricingStart()
    const c = new AbortController(); ctl.current = c
    const ln = Number(line)
    try {
      const body = { player: player.name, prop, line: ln, team: player.team || undefined }
      const d = sport === 'nfl' ? await projectNfl(body, c.signal) : await projectNba(body, c.signal)
      if (c.signal.aborted) return
      if (!d || d.ok === false || d.available === false || d.error || typeof d.projection !== 'number') {
        warn()
        setErr(d?.reason || (d?.error === 'timeout' ? 'The projection took too long — try again.'
          : d?.available === false ? `${sport.toUpperCase()} pricing is not available right now.`
          : 'Not enough data to price this player.'))
        return
      }
      // The game log is the prop page's own read now (J6): nothing here
      // fetches it a second time (review of 94ae927).
      setRes(d); success()
    } catch (e: any) {
      if (c.signal.aborted) return
      warn()
      setErr(errorText(e))
    } finally {
      done()
      if (ctl.current === c) { setBusy(false); ctl.current = null }
    }
  }
  // A hand-off waits for any other run to finish rather than being dropped.
  useEffect(() => {
    if (autoRun && ready && !busy && !anyBusy) { setAutoRun(false); run() }
  }, [autoRun, ready, busy, anyBusy])  // eslint-disable-line react-hooks/exhaustive-deps
  // A waiting run belongs to the question as it stood; an emptied form does
  // not fire it later, half-typed, when it fills again.
  useEffect(() => { if (autoRun && !ready) setAutoRun(false) }, [autoRun, ready])

  const game = res?.game || {}
  const label = props?.find(p => p.key === prop)?.label || propLabel(sport, prop)
  const opponentName: string | null = sport === 'nfl' ? (game.opponent_team || res?.opponent || null) : (res?.opponent || null)

  if (avail === false) {
    return <Empty title={`${sport.toUpperCase()} pricing unavailable`} />
  }

  const folded = !editing && !!player && (busy || !!res)

  return (
    <>
      {folded && player ? (
        <QueryBar sport={sport} names={[player.name]}
                  title={`${player.name}${opponentName ? ` vs ${opponentName}` : ''}`}
                  sub={[`${label} ${line}`, player.team].filter(Boolean).join(' · ')}
                  busy={busy} onEdit={() => setEditing(true)} />
      ) : (
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'stretch', gap: 10 }}>
          <Tile label="Player" name={player?.name} sport={sport} team={player?.team}
                sub={[player?.position, player?.team].filter(Boolean).join(' · ')}
                onPress={() => setPicking(true)} onClear={() => { setPlayer(null); setAutoRun(false); clearResult() }} />
          <View style={pb.vs}><Text style={pb.vsText}>VS</Text></View>
          <FactTile label="Opponent comes from the schedule" name={opponentName} sport={sport} sub={game.matchup || 'opponent'} />
        </View>
        <Divider />
        <View style={{ flexDirection: 'row', gap: 10 }}>
          <SelectField label="Prop" value={label} onPress={() => setSheet(true)} style={{ flex: 1 }} />
          <NumField label="Book line" value={line} onChange={setLine} placeholder={sport === 'nfl' ? '50.5' : '24.5'} />
        </View>
        <Button label={busy ? 'Projecting…' : missing} onPress={run} disabled={!ready || anyBusy} busy={busy}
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
        </Card>
      ) : null}

      {err && !busy ? <Empty title="Couldn't project this one" hint={err} /> : null}

      {res && !busy && player ? (
        <PropResult sport={sport} res={res} player={player} prop={prop} label={label} line={line}
                    hist={hist} opponentName={opponentName} />
      ) : null}

      {!res && !busy && !err ? <Empty title="Pick a player" hint="Choose a player, a prop and the book line." /> : null}

      <TeamPicker open={picking} sport={sport} onClose={() => setPicking(false)}
                  onPick={p => { setPlayer(p); setAutoRun(false); clearResult(); setPicking(false) }} />
      <OptionSheet open={sheet} title="Prop" options={(props || []).map(p => ({ value: p.key, label: p.label }))}
                   value={prop} onSelect={v => { setProp(v); clearResult() }} onClose={() => setSheet(false)} />
    </>
  )
}

// Today's date in New York, the slate calendar the board and picks use.
const etToday = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' })

// ── THE PROP RESULT (J6, 2026-10-27) ────────────────────────────────────────
// The prop page's body — header tiles, hit chart, what the number is built
// from, the opponent's defence and past meetings — the same one the Board and
// Picks open (components/PropBody), handed the answer just run so nothing is
// priced twice. The line is the one typed here, so it reads "Your line".
function PropResult({ sport, res, player, prop, line, opponentName }:
  { sport: SportKey; res: any; player: Player; prop: string; label?: string; line: string; hist?: Hist | null;
    opponentName: string | null }) {
  const row = useMemo(() => {
    const r = blankRow(sport, '' as Book, etToday())
    const ln = line !== '' && !isNaN(Number(line)) ? Number(line) : null
    const proj: number | null = typeof res?.projection === 'number' ? res.projection : null
    // The edge from the FAIR line, the reference the lean uses (2026-09-24).
    const fair = typeof res?.fair_line === 'number' ? res.fair_line : null
    const ref = fair != null ? fair : proj
    const edge = ref != null && ln != null ? Math.round((ref - ln) * 10) / 10 : null
    const game = res?.game || {}
    Object.assign(r, {
      key: `project|${sport}|${player.name}|${prop}|${line}`,
      player: player.name, team: res?.team || player.team || null,
      opponent: opponentName || res?.opponent || '', propType: prop, line: ln, projection: proj, edge,
      lean: res?.lean || (edge == null ? '' : edge > 0 ? 'OVER' : edge < 0 ? 'UNDER' : ''),
      confidence: typeof res?.confidence === 'number' ? res.confidence : null,
      startsAt: game.tipoff || game.kickoff || '',
    })
    return r
  }, [sport, res, player.name, player.team, prop, line, opponentName])  // eslint-disable-line react-hooks/exhaustive-deps
  return <PropBody row={row} result={res} />
}

function TeamPicker({ open, sport, onPick, onClose }:
  { open: boolean; sport: SportKey; onPick: (p: Player) => void; onClose: () => void }) {
  const [q, setQ] = useState('')
  const [rows, setRows] = useState<Player[]>([])
  const [loading, setLoading] = useState(false)
  useEffect(() => { if (!open) { setQ(''); setRows([]) } }, [open])
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return }
    let alive = true
    setLoading(true)
    const t = setTimeout(() => {
      (sport === 'nfl'
        ? searchNfl(q.trim()).then(d => (d?.players || []).map((p: any) => ({ name: p.name, team: p.team || '', position: p.position })))
        : searchNba(q.trim()).then(d => (Array.isArray(d) ? d : []).map((p: any) => ({ name: p.name, team: p.team || '', games: p.games ?? null }))))
        .then(r => { if (alive) setRows(r) }).catch(() => { if (alive) setRows([]) })
        .finally(() => { if (alive) setLoading(false) })
    }, 300)
    return () => { alive = false; clearTimeout(t) }
  }, [q, sport])
  return (
    <Sheet open={open} onClose={onClose} title="Choose player">
      <TextInput value={q} onChangeText={setQ} autoFocus autoCorrect={false} autoCapitalize="words"
                 placeholder={`Search ${sport.toUpperCase()} players`} placeholderTextColor={T.muted2}
                 style={s.input} returnKeyType="search" clearButtonMode="while-editing" />
      {q.trim().length < 2 ? <Muted size={12.5} style={{ marginTop: 12 }}>Type a few letters of a name.</Muted>
        : loading && !rows.length ? <View style={{ marginTop: 12, gap: 8 }}>{[0, 1, 2].map(i => <Skeleton key={i} h={52} r={12} />)}</View>
        : !rows.length ? <Muted size={12.5} style={{ marginTop: 12 }}>No {sport.toUpperCase()} player matches "{q.trim()}".</Muted>
        : (
          <View style={{ marginTop: 10 }}>
            {rows.slice(0, 10).map(p => (
              <Pressable key={`${p.name}|${p.team}`} onPress={() => { tap(); onPick(p) }}
                         style={({ pressed }) => [s.row, pressed && { backgroundColor: 'rgba(255,255,255,0.06)' }]}>
                <PlayerAvatar sport={sport} name={p.name} size={40} team={p.team} />
                <Text style={s.name} numberOfLines={1}>{p.name}</Text>
                <Text style={s.sub}>{[p.position, p.games != null ? `${p.games} games` : ''].filter(Boolean).join(' · ')}</Text>
              </Pressable>
            ))}
          </View>
        )}
    </Sheet>
  )
}

const s = StyleSheet.create({
  input: { backgroundColor: 'rgba(255,255,255,0.05)', borderWidth: 1, borderColor: `${T.green}66`,
           borderRadius: T.r1, paddingHorizontal: 14, minHeight: 50, color: T.white, fontFamily: F.body,
           fontSize: 17, marginTop: 4 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 54, paddingHorizontal: 10,
         borderRadius: T.r1, marginBottom: 4 },
  name: { flex: 1, fontFamily: F.bodyMed, fontSize: 16, color: T.white },
  sub: { fontFamily: F.condBold, fontSize: 12, color: T.muted2 },
})
