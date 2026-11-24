// Picks — Baseline's released boards. The Pick of the Day first, then the
// rest of the latest board, then the month so far and earlier boards with
// their results. Every card is the short version; a tap opens the sheet with
// everything. The sport switch at the top is shared with Board and Project.
//
// MEMBERS ONLY (operator 2026-11-17, FREEZE_LOG 100). The tab is hidden from
// anyone without an active membership ((tabs)/_layout), and a way in that is
// not the tab — a notification, a link — lands on the Board instead.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { Redirect } from 'expo-router'
import { useSession } from '@/lib/session'
import { Screen } from '@/components/Screen'
import { Button, Card, Disclaimer, Empty, Muted, PageTitle, SectionLabel, Segmented } from '@/components/ui'
import { SkeletonCard } from '@/components/Skeleton'
import { PickCard } from '@/components/PickCard'
import { PickSheet } from '@/components/PickSheet'
import { HeaderAccount } from '@/components/HeaderAccount'
import { Ring } from '@/components/Ring'
import { CardGlow } from '@/components/Glow'
import { Book, PickDay, PickRow, derivePicksFor, etMonthLabel, etToday, loadPicksRaw,
         monthRecord, prettyDate } from '@/lib/picks'
import { SportKey, SportSwitch, useSport } from '@/lib/sports'
import { useLiveRefresh } from '@/lib/useLiveRefresh'
import { F, T } from '@/theme'

const BOOKS: { key: Book; label: string }[] = [
  { key: 'prizepicks', label: 'PrizePicks' },
  { key: 'underdog', label: 'Underdog' },
]

export default function Picks() {
  const { status } = useSession()
  if (status !== 'active') return <Redirect href="/(tabs)" />
  return <PicksScreen />
}

// The same log without its own page frame, for the 1.4 shell's Picks sub-tab.
export function PicksBody() {
  const { status } = useSession()
  if (status !== 'active') return <Empty title="Members only" hint="Baseline's posted picks are for members." />
  return <PicksScreen embedded />
}

function PicksScreen({ embedded = false }: { embedded?: boolean }) {
  const { sport } = useSport()
  const [raw, setRaw] = useState<Record<string, any>>({})
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [book, setBook] = useState<Book>('prizepicks')
  const [open, setOpen] = useState<PickRow | null>(null)
  const [moreDays, setMoreDays] = useState(0)

  // `quiet` = pull to refresh; `silent` = the live refresh below, which shows
  // nothing while it reads and keeps the log on screen when it fails.
  const load = useCallback(async (s: SportKey, quiet = false, silent = false) => {
    if (!silent) { if (quiet) setRefreshing(true); else setLoading(true) }
    try { const d = await loadPicksRaw(s); setRaw(m => ({ ...m, [s]: d })); setError(null) }
    catch { if (!silent) setError('Could not load the pick log.') }
    finally { if (!silent) { setLoading(false); setRefreshing(false) } }
  }, [])
  useEffect(() => { setMoreDays(0); if (raw[sport] === undefined) load(sport); else setLoading(false) }, [sport])  // eslint-disable-line react-hooks/exhaustive-deps
  // Kept current while open (lib/useLiveRefresh): every three minutes, and on
  // coming back after thirty seconds away — results land through the evening.
  useLiveRefresh(() => load(sport, false, true))

  const days = useMemo<PickDay[]>(() => derivePicksFor(sport, raw[sport], book), [sport, raw, book])
  const month = useMemo(() => monthRecord(days), [days])
  const today = etToday()
  const latest = days[0] || null
  const earlier = days.slice(1, 1 + 5 + moreDays)
  const hidden = Math.max(0, days.length - 1 - earlier.length)
  const bookName = book === 'underdog' ? 'Underdog' : 'PrizePicks'
  const sportName = sport.toUpperCase() === 'TENNIS' ? 'tennis' : sport.toUpperCase()

  const body = (
    <>
      <Segmented options={BOOKS} value={book} onChange={b => { setBook(b); setMoreDays(0) }} compact />

      {loading ? (
        <>
          <SkeletonCard hero />
          <SkeletonCard /><SkeletonCard /><SkeletonCard />
        </>
      ) : error ? (
        <Empty title="Couldn't load picks" hint={`${error} Pull down to try again.`} />
      ) : !latest ? (
        <Empty title={`No ${bookName} ${sportName} picks yet`} />
      ) : (
        <>
          {/* LATEST BOARD */}
          <SectionLabel first right={<DayTally d={latest} />}>
            {latest.date === today ? 'Today' : latest.date > today ? `${prettyDate(latest.date)} · upcoming`
              : `Latest board · ${prettyDate(latest.date)}`}
          </SectionLabel>
          {latest.star ? <PickCard r={latest.star} hero onPress={setOpen} />
            : latest.rows.length ? (
              // Said, not implied — the line Discord posts when the slot is empty.
              <Muted size={12} style={{ marginBottom: 10 }}>No Pick of the Day on this board.</Muted>
            ) : null}
          {latest.rest.map(r => <PickCard key={r.key} r={r} onPress={setOpen} />)}

          {/* MONTH SO FAR */}
          {month.decided > 0 ? (
            <Card style={s.month}>
              <CardGlow color={(month.winRate ?? 0) >= 50 ? T.green : T.red} strength={0.16} corner="tr" />
              <View style={{ flex: 1 }}>
                <Text style={s.monthK}>{etMonthLabel()} so far · {bookName}</Text>
                <Text style={s.monthBig}>{month.wins}–{month.losses}</Text>
                <Text style={s.monthSub}>won – lost · pushes count as wins</Text>
              </View>
              <Ring value={month.winRate} size={74} stroke={6} tone={(month.winRate ?? 0) >= 50 ? T.green : T.red}>
                <Text style={s.monthRate}>{month.winRate != null ? `${Math.round(month.winRate)}%` : '—'}</Text>
              </Ring>
            </Card>
          ) : null}

          {/* EARLIER */}
          {earlier.map(d => (
            <View key={d.date}>
              <SectionLabel right={<DayTally d={d} />}>{prettyDate(d.date)}</SectionLabel>
              {d.rows.map(r => <PickCard key={r.key} r={r} onPress={setOpen} />)}
            </View>
          ))}
          {hidden > 0 ? (
            <Button label={`Show ${Math.min(hidden, 10)} more ${Math.min(hidden, 10) === 1 ? 'day' : 'days'}`}
                    kind="ghost" onPress={() => setMoreDays(n => n + 10)} style={{ marginTop: 6 }} />
          ) : null}
        </>
      )}

      <Disclaimer style={{ marginTop: 24 }} />
      <PickSheet pick={open} onClose={() => setOpen(null)} />
    </>
  )
  if (embedded) return <View>{body}</View>
  return (
    <Screen refreshing={refreshing} onRefresh={() => load(sport, true)}>
      <PageTitle right={<HeaderAccount />}>Picks</PageTitle>
      <SportSwitch />
      {body}
    </Screen>
  )
}

function DayTally({ d }: { d: PickDay }) {
  const txt = d.pending > 0 ? `${d.pending} pending`
    : d.winRate != null ? `${d.wins}–${d.losses} · ${d.winRate}%` : '—'
  return <Text style={[s.tally, { color: d.pending > 0 ? T.amber : T.muted }]}>{txt}</Text>
}

const s = StyleSheet.create({
  tally: { fontFamily: F.condBold, fontSize: 11.5, letterSpacing: 0.8, textTransform: 'uppercase' },
  month: { flexDirection: 'row', alignItems: 'center', gap: 12, marginTop: 6, paddingVertical: 14, overflow: 'hidden' },
  monthK: { fontFamily: F.condBold, fontSize: 11, letterSpacing: 1.4, textTransform: 'uppercase', color: T.muted2 },
  monthBig: { fontFamily: F.condHeavy, fontSize: 30, color: T.white, marginTop: 4 },
  monthSub: { fontFamily: F.body, fontSize: 11.5, color: T.muted, marginTop: 1 },
  monthRate: { fontFamily: F.condHeavy, fontSize: 21, color: T.white },
})
