// NBA Status Updates — the website's NbaUpdates.jsx (operator, 2026-10-21) on
// the Board, shown in place of the NBA list while its "🔔 Updates" tab is
// selected. The tracker reads the injury report through the game day; when a
// change touches a play Baseline posted it re-runs the play, and this is that
// feed in the admin card's own terms: the play, each status change, and what
// the re-run did. Newest first, grouped by day; each play opens its prop page.
//
// Re-read every two minutes while it is on screen (the tracker reads every
// 10–30 minutes on a game day), and on `reloadKey` — the Board's pull to
// refresh. A read that fails keeps the feed already shown.
import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { PlayerAvatar } from './Avatar'
import { Skeleton } from './Skeleton'
import { F, T, sideTone } from '@/theme'
import { NbaUpdate, UpdatePlay, fetchNbaUpdates, shortPropLabel } from '@/lib/board'
import { fmtLine } from '@/lib/picks'
import { useLiveRefresh } from '@/lib/useLiveRefresh'
import { tap } from '@/lib/haptics'

const STATUS_WORD: Record<string, string> = {
  out: 'Out', doubtful: 'Doubtful', questionable: 'Questionable', probable: 'Probable', available: 'Available',
}
const BOOK: Record<string, string> = { prizepicks: 'PP', underdog: 'UD' }
const statusTone = (st?: string) =>
  (st === 'out' || st === 'doubtful' ? T.red : st === 'questionable' ? T.amber : T.green)
const one = (x: unknown) => (typeof x === 'number' ? x.toFixed(1) : '—')

function etClock(iso: string) {
  const t = Date.parse(iso || '')
  if (!Number.isFinite(t)) return ''
  try {
    return new Date(t).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit',
                                                     timeZone: 'America/New_York' }) + ' ET'
  } catch { return '' }
}

// "Today", "Yesterday", else "Tue 10/21" — from the slate, on Eastern time.
function dayLabel(slate: string) {
  const et = (d: Date) => d.toLocaleDateString('en-CA', { timeZone: 'America/New_York' })
  const now = new Date()
  if (slate === et(now)) return 'Today'
  if (slate === et(new Date(now.getTime() - 86_400_000))) return 'Yesterday'
  const [y, m, d] = String(slate || '').split('-').map(Number)
  if (!y) return slate || ''
  return new Date(Date.UTC(y, m - 1, d, 12)).toLocaleDateString('en-US',
    { weekday: 'short', month: 'numeric', day: 'numeric', timeZone: 'UTC' }).replace(',', '')
}

// The last feed read, so leaving the tab and coming back shows it at once
// while it re-reads.
let lastFeed: NbaUpdate[] | null = null

export const NbaUpdates = memo(function NbaUpdates({ onOpen, reloadKey = 0 }:
  { onOpen: (pl: UpdatePlay, slate: string) => void; reloadKey?: number }) {
  const [data, setData] = useState<NbaUpdate[] | null>(lastFeed)
  const [err, setErr] = useState(false)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])

  const load = useCallback(() => {
    fetchNbaUpdates(3)
      .then(d => { lastFeed = d; if (alive.current) { setData(d); setErr(false) } })
      .catch(() => { if (alive.current) setErr(true) })
  }, [])
  useEffect(() => { load() }, [load, reloadKey])
  useLiveRefresh(load, { every: 120_000 })

  const days: { slate: string; items: NbaUpdate[] }[] = []
  for (const u of data || []) {
    const last = days[days.length - 1]
    if (last && last.slate === u.slate) last.items.push(u)
    else days.push({ slate: u.slate, items: [u] })
  }

  return (
    <View style={{ paddingHorizontal: 16 }}>
      <Text style={s.title}>NBA Status Updates</Text>
      <Text style={s.sub}>Injury-report changes that touch a play Baseline posted, and what the re-run did.</Text>
      {data == null && !err ? (
        <View style={{ gap: 10 }}>{[0, 1, 2].map(i => <Skeleton key={i} h={96} r={14} />)}</View>
      ) : err && !data ? (
        <View style={s.panel}><Text style={s.note}>Updates are unavailable right now.</Text></View>
      ) : !days.length ? (
        <View style={[s.panel, { paddingVertical: 22 }]}>
          <Text style={[s.note, { textAlign: 'center' }]}>No status change has touched a posted play in the last three days.</Text>
        </View>
      ) : days.map(d => (
        <View key={d.slate} style={{ marginBottom: 6 }}>
          <Text style={s.day}>{dayLabel(d.slate)}</Text>
          {d.items.map((u, ui) => (
            <View key={u.id ?? `${u.seen_at}-${ui}`} style={s.panel}>
              <View style={s.panelHead}>
                <Text style={[s.kind, u.kind === 'lineup' && { color: T.amber }]}>
                  {u.kind === 'lineup' ? 'Lineup check' : 'Status update'}
                </Text>
                <Text style={s.clock}>{etClock(u.seen_at)}</Text>
              </View>
              {u.plays.map((pl, i) => (
                <Play key={`${pl.player}-${pl.prop}-${pl.line}-${i}`} pl={pl} onPress={() => onOpen(pl, u.slate)} />
              ))}
            </View>
          ))}
        </View>
      ))}
    </View>
  )
})

function Status({ st }: { st?: string }) {
  return <Text style={{ color: statusTone(st), fontFamily: F.bodySemi }}>{STATUS_WORD[st || ''] || st || '—'}</Text>
}

function Play({ pl, onPress }: { pl: UpdatePlay; onPress: () => void }) {
  const lt = sideTone(pl.lean).tone
  const rr = pl.rerun
  return (
    <Pressable onPress={() => { tap(); onPress() }} accessibilityRole="button"
               accessibilityLabel={`${pl.player}, ${pl.lean || ''} ${fmtLine(pl.line)} ${pl.label || shortPropLabel('nba', pl.prop)}`}
               style={({ pressed }) => [s.play, pressed && { opacity: 0.8 }]}>
      <PlayerAvatar sport="nba" name={pl.player} size={38} team={pl.team} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={s.playHead}>
          <Text style={s.name} numberOfLines={1}>{pl.player}</Text>
          <Text style={s.call}>
            <Text style={{ color: lt, fontFamily: F.condHeavy }}>{pl.lean || ''}</Text>
            {' '}<Text style={{ color: T.white, fontFamily: F.bodySemi }}>{fmtLine(pl.line)}</Text>
            {' '}{pl.label || shortPropLabel('nba', pl.prop)}
          </Text>
          {(pl.books || []).map(b => (
            <View key={b} style={s.bookChip}><Text style={s.bookText}>{BOOK[b] || b}</Text></View>
          ))}
        </View>
        {(pl.changes || []).map((c, i) => (
          <Text key={i} style={s.line}>
            {c.why === 'own' ? <Text style={s.strong}>Own status</Text>
              : <><Text style={s.strong}>{c.name}</Text><Text style={{ color: T.muted2 }}> teammate</Text></>}
            {' · '}<Status st={c.old} /> → <Status st={c.new} />
            {c.detail ? <Text style={{ color: T.muted2 }}> · {String(c.detail).toLowerCase()}</Text> : null}
          </Text>
        ))}
        {pl.lineup ? (
          <Text style={[s.line, { color: T.amber }]}>
            {pl.lineup === 'not_starting' ? 'Not in the confirmed starters' : 'Missing from the published lineup'}
          </Text>
        ) : null}
        {rr?.skipped ? (
          <Text style={[s.line, { color: T.red, fontFamily: F.bodySemi }]}>
            Off the board — {String(rr.reason || 'not priced').split(' — ')[0].toLowerCase()}
          </Text>
        ) : rr ? (
          <Text style={s.line}>
            Proj {one(rr.projection_old)} → <Text style={s.strong}>{one(rr.projection)}</Text>
            {' · '}{rr.flipped
              ? <Text style={{ color: T.amber, fontFamily: F.bodySemi }}>lean flipped {rr.lean_old} → {rr.lean}</Text>
              : `lean holds (${rr.lean || '—'})`}
            {typeof rr.confidence === 'number' ? ` · conf ${Math.round(rr.confidence)}%` : ''}
          </Text>
        ) : null}
      </View>
    </Pressable>
  )
}

const s = StyleSheet.create({
  title: { fontFamily: F.condHeavy, fontSize: 24, color: T.white, letterSpacing: 0.3, marginTop: T.s4 },
  sub: { fontFamily: F.body, fontSize: 13, color: T.muted, lineHeight: 18, marginTop: 4, marginBottom: T.s3 },
  day: { fontFamily: F.condBold, fontSize: 11, letterSpacing: 1.2, textTransform: 'uppercase', color: T.muted2,
         marginTop: 6, marginBottom: 8 },
  panel: { paddingVertical: 10, paddingHorizontal: 14, marginBottom: T.s2, backgroundColor: T.card,
           borderWidth: 1, borderColor: T.glassLine, borderRadius: 14 },
  panelHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 2 },
  kind: { fontFamily: F.condBold, fontSize: 11, letterSpacing: 1.2, textTransform: 'uppercase', color: T.muted2 },
  clock: { fontFamily: F.body, fontSize: 12, color: T.muted2 },
  note: { fontFamily: F.body, fontSize: 13.5, color: T.muted, lineHeight: 19 },
  play: { flexDirection: 'row', gap: 10, paddingVertical: 10, borderTopWidth: StyleSheet.hairlineWidth,
          borderTopColor: T.glassLine },
  playHead: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: 8, rowGap: 2 },
  name: { fontFamily: F.condBlack, fontSize: 16, color: T.white, letterSpacing: 0.2, flexShrink: 1 },
  call: { fontFamily: F.body, fontSize: 12.5, color: T.muted },
  bookChip: { paddingHorizontal: 6, paddingVertical: 1, borderRadius: 999, borderWidth: 1, borderColor: T.glassLine },
  bookText: { fontFamily: F.condBlack, fontSize: 10, letterSpacing: 0.6, color: T.muted },
  line: { fontFamily: F.body, fontSize: 12.5, color: T.muted, marginTop: 3, lineHeight: 17 },
  strong: { fontFamily: F.bodySemi, color: T.white },
})
