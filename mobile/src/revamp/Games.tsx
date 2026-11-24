// Games (iOS 1.4; frontend/src/revamp/Games.jsx): moneyline, spread and total
// for every game across the books — the consensus number, the best price per
// side, the sharp books' no-vig chance.
import { useEffect, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { bookMeta, fetchGames, fmtAm, fmtLine, startLabel } from './data'
import { BookDot, EmptyState, Glass, Loading } from './ui'
import { useTheme } from './sportTheme'
import { useRevamp } from './state'

const MK: [string, string][] = [['moneyline', 'Moneyline'], ['spread', 'Spread'], ['total', 'Total']]
const US = new Set(['nba', 'nfl', 'nhl', 'mlb', 'wnba'])
const shortTeam = (name: string, sport: string) => {
  if (!name) return ''
  if (!US.has(sport)) return name
  const parts = String(name).trim().split(/\s+/)
  return parts.length > 1 ? parts[parts.length - 1] : name
}
const signed = (x?: number | null) => (x == null ? '' : x > 0 ? `+${fmtLine(x)}` : fmtLine(x))

function Cell({ mkt, m, side }: { mkt: string; m: any; side: string }) {
  if (!m) return <View style={s.cell}><Text style={s.dash}>—</Text></View>
  const b = m.best?.[side]
  const top = mkt === 'total' ? `${side === 'over' ? 'O' : 'U'} ${fmtLine(m.line)}`
    : mkt === 'spread' ? signed(side === 'home' ? m.line : (m.line == null ? null : -m.line))
      : (b ? fmtAm(b.price) : '—')
  const fair = m.fair?.[side]
  return (
    <View style={s.cell}>
      <Text numberOfLines={1} style={s.cellTop}>
        {top}{mkt !== 'moneyline' && b ? <Text style={s.cellPrice}>  {fmtAm(b.price)}</Text> : null}
      </Text>
      <Text numberOfLines={1} style={s.cellSub}>
        <Text style={{ color: b ? bookMeta(b.book).color : T.muted2, fontFamily: F.condHeavy }}>{b ? bookMeta(b.book).short : ''}</Text>
        {fair != null ? ` · ${Math.round(fair * 100)}%` : ''}
      </Text>
    </View>
  )
}

function GameCard({ g }: { g: any }) {
  const th = useTheme()
  const [open, setOpen] = useState(false)
  const books = [...new Set(MK.flatMap(([k]) => Object.keys(g.markets?.[k]?.books || {})))]
  return (
    <Glass style={{ padding: 12 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
        <Text style={s.time}>{startLabel(g.start)}</Text>
        <Pressable onPress={() => { tap(); setOpen(!open) }} hitSlop={8}>
          <Text style={{ fontFamily: F.condHeavy, fontSize: 12, color: th.primary }}>{open ? 'Hide books' : 'Every book'}</Text>
        </Pressable>
      </View>
      <View style={[s.row, { marginTop: 8 }]}>
        <View style={s.teamCol} />
        {MK.map(([k, l]) => <Text key={k} style={[s.colHead, { flex: 1 }]}>{l.toUpperCase()}</Text>)}
      </View>
      {([['away', g.away, 'over'], ['home', g.home, 'under']] as const).map(([side, name, tside]) => (
        <View key={side} style={[s.row, { marginTop: 6 }]}>
          <Text numberOfLines={1} style={[s.team, s.teamCol]}>
            {side === 'home' ? <Text style={{ color: T.muted2, fontSize: 11 }}>@ </Text> : null}{shortTeam(name, g.sport)}
          </Text>
          <View style={{ flex: 1 }}><Cell mkt="moneyline" m={g.markets?.moneyline} side={side} /></View>
          <View style={{ flex: 1 }}><Cell mkt="spread" m={g.markets?.spread} side={side} /></View>
          <View style={{ flex: 1 }}><Cell mkt="total" m={g.markets?.total} side={tside} /></View>
        </View>
      ))}
      {open ? (
        <View style={{ marginTop: 12, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine, paddingTop: 10, gap: 7 }}>
          {books.map(b => {
            const ml = g.markets?.moneyline?.books?.[b], sp = g.markets?.spread?.books?.[b], to = g.markets?.total?.books?.[b]
            return (
              <View key={b} style={s.row}>
                <View style={[s.teamCol, { flexDirection: 'row', alignItems: 'center', gap: 5 }]}>
                  <BookDot book={b} size={16} /><Text style={s.bookTxt}>{bookMeta(b).short}</Text>
                </View>
                <Text style={[s.bookTxt, { flex: 1, textAlign: 'center' }]}>{ml ? `${fmtAm(ml.away)}/${fmtAm(ml.home)}` : '—'}</Text>
                <Text style={[s.bookTxt, { flex: 1, textAlign: 'center' }]}>{sp ? `${signed(-sp.line)} ${fmtAm(sp.away)}` : '—'}</Text>
                <Text style={[s.bookTxt, { flex: 1, textAlign: 'center' }]}>{to ? `${fmtLine(to.line)} ${fmtAm(to.over)}` : '—'}</Text>
              </View>
            )
          })}
        </View>
      ) : null}
    </Glass>
  )
}

export function GamesScreen() {
  const { sport } = useRevamp()
  const [res, setRes] = useState<{ key: string | null; data: any; err: string | null }>({ key: null, data: null, err: null })
  const data = res.key === sport ? res.data : null
  const err = res.key === sport ? res.err : null
  useEffect(() => {
    const ac = new AbortController()
    fetchGames(sport, ac.signal).then(d => setRes({ key: sport, data: d, err: null }))
      .catch((e: any) => { if (!ac.signal.aborted) setRes({ key: sport, data: null, err: e?.message || 'failed' }) })
    return () => ac.abort()
  }, [sport])
  if (!data && !err) return <Loading label="Reading every book's game lines…" />
  if (err) return <EmptyState title="Unavailable" hint={err} />
  const games = data.games || []
  if (!games.length) return <EmptyState title="No games posted" hint="Game lines appear here as the books open them." />
  return (
    <View style={{ gap: 12 }}>
      <Text style={s.hint}>Best price at the consensus number, with the sharp books' no-vig chance.</Text>
      {games.map((g: any, i: number) => <GameCard key={i} g={g} />)}
    </View>
  )
}

const s = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  teamCol: { width: 78 },
  colHead: { fontFamily: F.condBold, fontSize: 9.5, color: T.muted, letterSpacing: 0.8, textAlign: 'center' },
  team: { fontFamily: F.bodySemi, fontSize: 14, color: T.white },
  time: { fontFamily: F.bodySemi, fontSize: 12, color: T.muted },
  cell: { backgroundColor: 'rgba(255,255,255,0.03)', borderWidth: 1, borderColor: T.glassLine, borderRadius: 11,
          paddingHorizontal: 7, paddingVertical: 7, minHeight: 46, justifyContent: 'center' },
  cellTop: { fontFamily: F.condHeavy, fontSize: 15, color: T.white },
  cellPrice: { fontFamily: F.bodySemi, fontSize: 11.5, color: T.muted },
  cellSub: { fontFamily: F.body, fontSize: 10.5, color: T.muted, marginTop: 2 },
  dash: { color: T.muted2, fontSize: 13, textAlign: 'center' },
  bookTxt: { fontFamily: F.body, fontSize: 11.5, color: T.white },
  hint: { fontFamily: F.body, fontSize: 12.5, color: T.muted, lineHeight: 18 },
})
