// The revamp's frame (iOS 1.4): the dark ground with the sport's own glow at
// the top (one colour, never a sweep), and the header — the Baseline B in the
// sport's colours, Preferences, the account — over the sport pills and, on
// Props, the sub-pills.
import { ReactNode } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { LinearGradient } from 'expo-linear-gradient'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { HeaderAccount } from '@/components/HeaderAccount'
import { PlayerAvatar } from '@/components/Avatar'
import { useSession } from '@/lib/session'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { CLASSIC } from './data'
import { Logo } from './Logo'
import { Pills, PillOpt } from './ui'
import { themeFor, tint, useTheme } from './sportTheme'
import { SubKey, useRevamp } from './state'

export function Ground({ children }: { children: ReactNode }) {
  const th = useTheme()
  return (
    <View style={s.ground}>
      <LinearGradient pointerEvents="none" colors={[tint(th.primary, 0.16), tint(th.primary, 0)]}
                      start={{ x: 0.5, y: 0 }} end={{ x: 0.5, y: 1 }} style={s.glow} />
      {children}
    </View>
  )
}

const SUBS: { key: SubKey; label: string; member?: boolean }[] = [
  { key: 'board', label: 'Board' }, { key: 'project', label: 'Projections' }, { key: 'picks', label: 'Picks', member: true },
  { key: 'sheets', label: 'Sheets' }, { key: 'insights', label: 'Insights' }, { key: 'players', label: 'Players' },
]

export function RevHeader({ sports = true, subs = false }: { sports?: boolean; subs?: boolean }) {
  const insets = useSafeAreaInsets()
  const th = useTheme()
  const { sport, setSport, sportOrder, feeds, sub, setSub, setPrefs, modelFor } = useRevamp()
  const { status } = useSession()
  const member = status === 'active'
  const pills: PillOpt[] = sportOrder.map(sp => {
    const st = themeFor(sp.key)
    // its colour shows only when selected; unselected pills stay neutral
    return { key: sp.key, label: sp.label, badge: feeds[sp.key]?.rows?.length ?? null,
             color: st.primary, on: st.on }
  })
  return (
    <View style={[s.header, { paddingTop: insets.top + 8 }]}>
      <View style={s.row}>
        <Logo th={th} />
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <Pressable onPress={() => { tap(); setPrefs(null) }} hitSlop={6} style={s.prefBtn}>
            <Text style={s.prefText}>Preferences</Text>
          </Pressable>
          <HeaderAccount />
        </View>
      </View>
      {sports ? <View style={{ marginTop: 10 }}><Pills options={pills} value={sport} onChange={setSport} /></View> : null}
      {subs ? (
        <View style={{ marginTop: 10 }}>
          <Pills size="sm" value={sub} onChange={k => setSub(k as SubKey)}
                 options={SUBS.filter(x => (!x.member || member) && (x.key !== 'picks' || CLASSIC.includes(sport))
                                          && (x.key !== 'project' || CLASSIC.includes(sport) || !!modelFor(sport)))
                              .map(x => ({ key: x.key, label: x.label }))} />
        </View>
      ) : null}
    </View>
  )
}

// A player's face where the app has one (tennis, NBA, NFL), else initials.
export function Face({ sport, name, size = 44 }: { sport: string; name: string; size?: number }) {
  if (CLASSIC.includes(sport)) return <PlayerAvatar sport={sport as any} name={name} size={size} />
  const ini = (name || '?').replace(/[^A-Za-z0-9 ]/g, '').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase()
  return (
    <View style={{ width: size, height: size, borderRadius: size / 2, borderWidth: StyleSheet.hairlineWidth,
                   borderColor: T.glassLineHi, backgroundColor: 'rgba(255,255,255,0.04)', alignItems: 'center', justifyContent: 'center' }}>
      <Text style={{ fontFamily: F.condHeavy, fontSize: Math.round(size * 0.36), color: T.white }}>{ini || '?'}</Text>
    </View>
  )
}

const s = StyleSheet.create({
  ground: { flex: 1, backgroundColor: '#05070D' },
  glow: { position: 'absolute', left: 0, right: 0, top: 0, height: 320 },
  header: { paddingHorizontal: 14, paddingBottom: 10, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine,
            backgroundColor: 'rgba(5,7,13,0.72)' },
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  prefBtn: { paddingHorizontal: 10, paddingVertical: 7, borderRadius: 10, borderWidth: 1, borderColor: T.glassLine,
             backgroundColor: 'rgba(255,255,255,0.04)' },
  prefText: { fontFamily: F.bodySemi, fontSize: 12.5, color: T.muted },
})
