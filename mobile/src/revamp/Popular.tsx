// Popular (iOS 1.4; frontend/src/revamp/Popular.jsx): the props the pick'em
// crowd is playing — PrizePicks entries and Sleeper's pick split — each with
// every book's price.
import { useEffect, useMemo, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { F, T } from '@/theme'
import { fetchPopular, leadSide, pickId } from './data'
import { PropCard } from './PropCard'
import { EmptyState, Loading } from './ui'
import { LEAN } from './sportTheme'
import { useRevamp } from './state'

function CrowdBar({ pop }: { pop: any }) {
  const c = pop?.crowd
  const pp = pop?.prizepicks
  return (
    <View style={{ gap: 6, marginBottom: 8, marginHorizontal: 4 }}>
      {pp ? <Text style={s.t}><Text style={s.b}>{Number(pp.count).toLocaleString()}</Text> PrizePicks entries</Text> : null}
      {c ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <Text style={s.t}>Sleeper crowd</Text>
          <View style={{ flex: 1, height: 6, borderRadius: 4, overflow: 'hidden', flexDirection: 'row', backgroundColor: 'rgba(255,255,255,0.06)' }}>
            <View style={{ width: `${c.over * 100}%`, backgroundColor: LEAN.over }} />
            <View style={{ width: `${c.under * 100}%`, backgroundColor: LEAN.under }} />
          </View>
          <Text style={s.t}><Text style={{ color: LEAN.over, fontFamily: F.bodySemi }}>{Math.round(c.over * 100)}%</Text> O · <Text style={{ color: LEAN.under, fontFamily: F.bodySemi }}>{Math.round(c.under * 100)}%</Text> U</Text>
        </View>
      ) : null}
    </View>
  )
}

export function PopularScreen() {
  const { sport, slip, togglePick, openProp, prefs } = useRevamp()
  const [res, setRes] = useState<{ key: string | null; data: any; err: string | null }>({ key: null, data: null, err: null })
  const data = res.key === sport ? res.data : null
  const err = res.key === sport ? res.err : null
  useEffect(() => {
    const ac = new AbortController()
    fetchPopular(sport, ac.signal).then(d => setRes({ key: sport, data: d, err: null }))
      .catch((e: any) => { if (!ac.signal.aborted) setRes({ key: sport, data: null, err: e?.message || 'failed' }) })
    return () => ac.abort()
  }, [sport])
  const picked = useMemo(() => new Set(slip.map(pickId)), [slip])
  if (!data && !err) return <Loading label="Reading what the crowd is playing…" />
  if (err) return <EmptyState title="Unavailable" hint={err} />
  const rows = data.rows || []
  if (!rows.length) return <EmptyState title="Nothing trending" hint="PrizePicks and Sleeper show what's being played as their boards fill." />
  return (
    <View style={{ gap: 14 }}>
      {rows.map((r: any) => (
        <View key={`${r.player_key}|${r.market}`}>
          <CrowdBar pop={r.popular} />
          <PropCard row={r} onOpen={openProp} onPick={togglePick} prefBooks={prefs?.books}
                    picked={picked.has(pickId({ ...r, side: leadSide(r) }))} />
        </View>
      ))}
    </View>
  )
}

const s = StyleSheet.create({
  t: { fontFamily: F.body, fontSize: 12.5, color: T.muted },
  b: { fontFamily: F.bodySemi, color: T.white },
})
