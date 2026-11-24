// Projections for the new sports (iOS 1.5; frontend/src/revamp/ModelProject.jsx;
// FREEZE_LOG 107/108). Operator 11/24: "projection logic used in tennis nfl and
// nba need to be used for every sport present catered to the given sport or
// esport", shown as each model passes its backtest. Tennis, NBA and NFL keep
// the 1.3 Project screen; every other live sport (/api/models) lands here: a
// player, a market and the line in, our number (the fair line), the lean, the
// calibrated chance, the edge, the recent games and the inputs out. A prop
// page's "Full projection →" fills it in and runs it.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { fmtLine, ModelSport, projectModel, searchModelPlayers } from './data'
import { EmptyState, Glass, Pills, RevRing, Section, SideTag } from './ui'
import { LEAN, useTheme } from './sportTheme'

const DRIVER_LABEL: Record<string, string> = {
  kpr_avg: 'Kills / round', kpr_eff: 'Kills / round (with form)', opp_factor: 'Opponent factor',
  p_map: 'Map-win chance', exp_rounds_map: 'Expected rounds / map', role: 'Role', hs_pct: 'Headshot %',
  maps_sample: 'Maps in sample', opp_elo: 'Opponent rating', team_elo: 'Team rating', ref_elo: 'Usual opponent rating',
  toi: 'Time on ice', minutes: 'Minutes', pace: 'Pace factor', opp: 'Opponent factor', rate: 'Rate',
  win_ratio: 'Kill rate on won maps (×)', loss_ratio: 'Kill rate on lost maps (×)', q_round: 'Round-win chance',
  dispersion: 'Spread (variance / mean)',
}
// inputs that are internal or superseded (CS2 v1 uses ratings, not ranks)
const HIDE = new Set(['ref_rank', 'team_rank', 'opp_rank', 'map_probs'])
const PCT = new Set(['p_map', 'hs_pct', 'q_round'])
function fmtDriver(k: string, v: any): string | null {
  if (v == null || typeof v === 'object' || HIDE.has(k)) return null
  if (typeof v === 'number') {
    if (PCT.has(k)) return `${Math.round(v * 100)}%`
    return Math.abs(v) >= 100 ? String(Math.round(v)) : String(Math.round(v * 1000) / 1000)
  }
  return String(v)
}

function Bars({ games, line }: { games: any[]; line: number | null }) {
  const vals = (games || []).slice(0, 10).reverse()
  if (!vals.length) return null
  const max = Math.max(...vals.map(g => g.value), line || 0, 1)
  return (
    <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 5, height: 118 }}>
      {vals.map((g, i) => {
        const over = line != null && g.value > line
        return (
          <View key={i} style={{ flex: 1, alignItems: 'center' }}>
            <Text style={s.barV}>{g.value}</Text>
            <View style={{ width: '100%', height: Math.max(4, (g.value / max) * 84), borderTopLeftRadius: 4, borderTopRightRadius: 4,
                           backgroundColor: line == null ? T.muted : over ? LEAN.over : LEAN.under }} />
            <Text numberOfLines={1} style={s.barK}>{String(g.opponent || '').slice(0, 6)}</Text>
          </View>
        )
      })}
    </View>
  )
}

export function ModelProject({ model, params }: { model: ModelSport | null; params: Record<string, string> }) {
  const th = useTheme()
  const sport = model?.sport || ''
  const markets = model?.markets || []
  const [player, setPlayer] = useState('')
  const [market, setMarket] = useState(markets[0]?.key || '')
  const [line, setLine] = useState('')
  const [opponent, setOpponent] = useState('')
  const [sugg, setSugg] = useState<any[]>([])
  const [res, setRes] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const ran = useRef<string | null>(null)

  const run = async (p = { player, market, line, opponent, team: '' }) => {
    if (!p.player || !p.market || !sport) return
    setBusy(true); setErr(null); setSugg([])
    try {
      const ln = p.line === '' || p.line == null ? null : Number(p.line)
      const d = await projectModel(sport, { player: p.player, market: p.market, line: Number.isFinite(ln as number) ? ln : null,
                                            opponent: p.opponent || undefined, team: p.team || undefined })
      if (d?.error === 'timeout') setErr('The model took too long — try again in a moment.')
      else if (!d || d.projection == null) setErr('No projection: the player was not found or has too little history.')
      setRes(d && d.projection != null ? d : null)
    } catch (e: any) {
      setErr(e?.status === 429 ? 'One manual projection every couple of minutes — try again shortly.'
        : 'The model did not answer — try again.')
      setRes(null)
    } finally {
      setBusy(false)
    }
  }

  // "Full projection →" from a prop page: fill the form and run it once
  useEffect(() => {
    if (!params?.t || params.sport !== sport || ran.current === params.t) return
    ran.current = params.t
    const p = { player: params.player || '', market: params.market || market, line: params.line ?? '',
                opponent: params.opponent || '', team: params.team || '' }
    setPlayer(p.player); setMarket(p.market); setLine(p.line ? String(p.line) : ''); setOpponent(p.opponent)
    run(p)
  }, [params?.t, sport])   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!player || player.length < 2 || res?.player === player || !sport) return undefined
    const ac = new AbortController()
    const id = setTimeout(() => { searchModelPlayers(sport, player, ac.signal).then(x => setSugg(x || [])).catch(() => {}) }, 250)
    return () => { clearTimeout(id); ac.abort() }
  }, [player, sport, res?.player])
  const shown = player && player.length >= 2 && res?.player !== player ? sugg : []

  const drivers = useMemo(() => Object.entries(res?.drivers || {})
    .map(([k, v]) => [DRIVER_LABEL[k] || k, fmtDriver(k, v)] as [string, string | null])
    .filter(([, v]) => v != null).slice(0, 14), [res])

  if (!model || !markets.length) {
    return <EmptyState title="No model for this sport yet" hint="Projections appear here once its model passes its backtest." />
  }
  const leanSide = res?.lean ? String(res.lean).toLowerCase() : null

  return (
    <View>
      <Glass style={{ padding: 14 }}>
        <Text style={s.hint}>{model.label} projection — our model's number for any player, market and line.</Text>
        <TextInput value={player} onChangeText={setPlayer} placeholder="Player" placeholderTextColor={T.muted2}
                   style={s.input} autoCorrect={false} autoCapitalize="none" onSubmitEditing={() => run()} />
        {shown.length ? (
          <View style={s.sugg}>
            {shown.slice(0, 6).map((p: any) => (
              <Pressable key={String(p.id || p.name)} onPress={() => { tap(); setPlayer(p.name); setSugg([]) }} style={s.suggRow}>
                <Text style={s.suggName}>{p.name} <Text style={{ color: T.muted2, fontSize: 12 }}>{p.team || ''}</Text></Text>
              </Pressable>
            ))}
          </View>
        ) : null}
        <View style={{ marginTop: 10 }}>
          <Pills size="sm" options={markets} value={market} onChange={setMarket} />
        </View>
        <View style={{ flexDirection: 'row', gap: 8, marginTop: 10 }}>
          <TextInput value={line} onChangeText={setLine} placeholder="Line" placeholderTextColor={T.muted2}
                     keyboardType="decimal-pad" style={[s.input, { flex: 1, marginTop: 0 }]} />
          <TextInput value={opponent} onChangeText={setOpponent} placeholder="Opponent (optional)" placeholderTextColor={T.muted2}
                     autoCorrect={false} style={[s.input, { flex: 1.6, marginTop: 0 }]} />
        </View>
        <Pressable disabled={busy || !player} onPress={() => { tap(); run() }}
                   style={[s.btn, { backgroundColor: th.primary, opacity: busy || !player ? 0.6 : 1 }]}>
          <Text style={[s.btnText, { color: th.on }]}>{busy ? 'Projecting…' : 'Project'}</Text>
        </Pressable>
        {err ? <Text style={[s.hint, { marginTop: 10 }]}>{err}</Text> : null}
      </Glass>

      {res ? (
        <>
          <Glass style={{ padding: 14, marginTop: 14 }} glow={th.primary}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={s.name} numberOfLines={1}>{res.player}</Text>
                <Text style={s.meta} numberOfLines={1}>
                  {[res.team, res.opponent ? `vs ${res.opponent}` : null, res.market_label || res.market].filter(Boolean).join(' · ')}
                </Text>
              </View>
              {res.confidence != null ? <RevRing value={res.confidence / 100} label="CONF" size={62} /> : null}
            </View>
            <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 16, marginTop: 14, flexWrap: 'wrap' }}>
              <View>
                <Text style={s.k}>BASELINE</Text>
                <Text style={[s.big, { color: leanSide === 'under' ? LEAN.under : leanSide === 'over' ? LEAN.over : T.white }]}>
                  {fmtLine(res.projection)}
                </Text>
              </View>
              {res.line != null ? (
                <View>
                  <Text style={s.k}>LINE</Text>
                  <Text style={[s.big, { fontSize: 26 }]}>{fmtLine(res.line)}</Text>
                </View>
              ) : null}
              {leanSide ? <SideTag side={leanSide} /> : null}
            </View>
            <View style={{ flexDirection: 'row', gap: 14, marginTop: 10 }}>
              {res.edge != null ? (
                <Text style={s.meta}>edge <Text style={{ color: res.edge > 0 ? LEAN.over : LEAN.under, fontFamily: F.bodySemi }}>
                  {res.edge > 0 ? '+' : ''}{Number(res.edge).toFixed(1)}</Text></Text>
              ) : null}
              {res.p_over != null ? (
                <Text style={s.meta}>P(over) <Text style={{ color: T.white, fontFamily: F.bodySemi }}>{Math.round(res.p_over * 100)}%</Text></Text>
              ) : null}
            </View>
          </Glass>

          {res.games?.length ? (
            <Section title="Recent games">
              <Glass style={{ padding: 12 }}><Bars games={res.games} line={res.line} /></Glass>
            </Section>
          ) : null}

          {drivers.length ? (
            <Section title="What the model used">
              <Glass style={{ paddingVertical: 4 }}>
                {drivers.map(([k, v]) => (
                  <View key={k} style={s.drow}>
                    <Text style={s.meta}>{k}</Text><Text style={s.dval}>{v}</Text>
                  </View>
                ))}
                <Text style={[s.hint, { padding: 10 }]}>
                  Model {res.model_version}. The number shown is the fair line: the over and the under are equally likely there.
                </Text>
              </Glass>
            </Section>
          ) : null}
        </>
      ) : null}
    </View>
  )
}

const s = StyleSheet.create({
  hint: { fontFamily: F.body, fontSize: 12.5, color: T.muted },
  input: { backgroundColor: 'rgba(255,255,255,0.04)', borderWidth: 1, borderColor: T.glassLine, borderRadius: 12,
           paddingHorizontal: 12, paddingVertical: 11, color: T.white, fontFamily: F.body, fontSize: 15, marginTop: 10 },
  sugg: { borderWidth: 1, borderColor: T.glassLine, borderRadius: 12, marginTop: 6, overflow: 'hidden' },
  suggRow: { paddingHorizontal: 12, paddingVertical: 10, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  suggName: { fontFamily: F.bodySemi, fontSize: 14.5, color: T.white },
  btn: { marginTop: 12, borderRadius: 12, paddingVertical: 12, alignItems: 'center' },
  btnText: { fontFamily: F.condHeavy, fontSize: 15 },
  name: { fontFamily: F.bodySemi, fontSize: 19, color: T.white },
  meta: { fontFamily: F.body, fontSize: 13, color: T.muted },
  k: { fontFamily: F.condBold, fontSize: 10.5, color: T.muted, letterSpacing: 1.2 },
  big: { fontFamily: F.condHeavy, fontSize: 36, color: T.white },
  barV: { fontFamily: F.body, fontSize: 10.5, color: T.muted, marginBottom: 2 },
  barK: { fontFamily: F.body, fontSize: 9.5, color: T.muted2, marginTop: 3 },
  drow: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 12, paddingVertical: 8,
          borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  dval: { fontFamily: F.bodySemi, fontSize: 13.5, color: T.white },
})
