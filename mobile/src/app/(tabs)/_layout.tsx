// iOS 1.4 — THE REVAMP (operator 2026-11-23: "the new website build needs to
// be pushed out to the app"). Five tabs, the website's:
//   Props     every prop with every book; Board / Projections / Picks / Sheets /
//             Insights / Players under the sport pills
//   Games     moneyline, spread and total across the books
//   Popular   what the pick'em crowd is playing
//   Pro       +EV, arbitrage, middles
//   My Picks  the reader's own slip, on the device
// The 1.3 screens stay as routes the shell embeds or links to: Project (the
// Projections sub-tab), Picks (the Picks sub-tab), Research (hidden).
//
// THE MEMBER GATE is unchanged (FREEZE_LOG 100): signed-out -> welcome,
// locked -> locked, the 60-second preview renders the tabs with its bar, and
// Picks is members only.
import { useEffect } from 'react'
import { Redirect, Tabs } from 'expo-router'
import { Platform, Text, View } from 'react-native'
import { SymbolView } from 'expo-symbols'
import { F, T, applyAccent, resetAccent } from '@/theme'
import { useSession } from '@/lib/session'
import type { Symbol } from '@/components/ui'
import { PreviewBar } from '@/components/PreviewBar'
import { RevampProvider, useRevamp } from '@/revamp/state'
import { Onboarding } from '@/revamp/Onboarding'
import { LEAN, ThemeCtx, themeFor } from '@/revamp/sportTheme'

const TABS: { name: string; label: string; icon: Symbol; glyph: string }[] = [
  { name: 'index',   label: 'Props',    icon: 'list.bullet.rectangle.portrait.fill', glyph: '▤' },
  { name: 'games',   label: 'Games',    icon: 'flag.fill',                           glyph: '⚑' },
  { name: 'popular', label: 'Popular',  icon: 'flame.fill',                          glyph: '✦' },
  { name: 'pro',     label: 'Pro',      icon: 'crown.fill',                          glyph: '♛' },
  { name: 'mypicks', label: 'My Picks', icon: 'list.bullet',                         glyph: '☰' },
]
// The 1.3 screens: still routes (hand-offs push to /project), never in the bar.
const HIDDEN = ['project', 'picks', 'research']

export default function TabsLayout() {
  const { status } = useSession()
  if (status === 'loading') return <View style={{ flex: 1, backgroundColor: T.bg }} />
  if (status === 'signed-out') return <Redirect href="/welcome" />
  if (status === 'locked') return <Redirect href="/locked" />
  return (
    <RevampProvider>
      <Shell />
    </RevampProvider>
  )
}

function Shell() {
  const { ready, prefs, setPrefs, sport, open, slip } = useRevamp()
  const th = themeFor(open?.sport || sport)
  // the classic screens embedded here (Project, Picks) wear the sport too
  applyAccent(th, LEAN)
  useEffect(() => () => resetAccent(), [])

  if (!ready) return <View style={{ flex: 1, backgroundColor: '#05070D' }} />
  if (!prefs) {
    return (
      <ThemeCtx.Provider value={th}>
        <Onboarding onDone={setPrefs} />
      </ThemeCtx.Provider>
    )
  }
  return (
    <ThemeCtx.Provider value={th}>
      <View style={{ flex: 1, backgroundColor: '#05070D' }}>
        <Tabs screenOptions={{
          headerShown: false,
          tabBarActiveTintColor: th.primary,
          tabBarInactiveTintColor: T.muted2,
          tabBarStyle: {
            backgroundColor: '#070A12', borderTopColor: T.glassLine,
            borderTopWidth: 1, height: Platform.OS === 'ios' ? 88 : 66, paddingTop: 7,
          },
          tabBarLabelStyle: { fontFamily: F.condBold, fontSize: 11, letterSpacing: 0.6, marginTop: 2 },
          sceneStyle: { backgroundColor: '#05070D' },
        }}>
          {TABS.map(t => (
            <Tabs.Screen key={t.name} name={t.name} options={{
              title: t.label,
              tabBarBadge: t.name === 'mypicks' && slip.length ? slip.length : undefined,
              tabBarBadgeStyle: { backgroundColor: th.primary, color: th.on, fontFamily: F.condHeavy, fontSize: 10 },
              tabBarIcon: ({ color, focused }) => (
                <SymbolView name={t.icon} size={focused ? 24 : 22} tintColor={color} type="monochrome"
                            style={{ width: 26, height: 26 }}
                            fallback={<Text style={{ color, fontSize: 19, lineHeight: 24 }}>{t.glyph}</Text>} />
              ),
            }} />
          ))}
          {HIDDEN.map(n => <Tabs.Screen key={n} name={n} options={{ href: null }} />)}
        </Tabs>
        <PreviewBar />
      </View>
    </ThemeCtx.Provider>
  )
}
