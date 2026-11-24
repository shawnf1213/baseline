// First open (iOS 1.4; frontend/src/revamp/Onboarding.jsx): four quick choices
// that set the order of the sports, the books shown first, the markets
// surfaced and how much explanation the pages carry. Kept on the device.
import { ReactNode, useState } from 'react'
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { BOOKS, Prefs, SPORTS } from './data'
import { BookDot } from './ui'
import { BRAND, themeFor, tint } from './sportTheme'

const BET_TYPES = ['Player props', 'DFS pick’ems', 'Straight bets', 'Parlays', 'Same-game parlays', 'Arbitrage / EV', 'Live / in-game']
const LEVELS = [
  { key: 'new', label: 'New to betting', sub: 'Explain things as I go' },
  { key: 'casual', label: 'Casual', sub: 'I bet now and then' },
  { key: 'regular', label: 'Experienced', sub: 'I bet most weeks' },
  { key: 'sharp', label: 'Sharp', sub: 'Just the numbers' },
]

function Option({ on, onPress, children, color = BRAND.primary, wide }:
  { on: boolean; onPress: () => void; children: ReactNode; color?: string; wide?: boolean }) {
  return (
    <Pressable onPress={() => { tap(); onPress() }}
               style={[s.opt, wide && { width: '100%' }, on && { borderColor: color, backgroundColor: tint(color, 0.14) }]}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, flexShrink: 1 }}>{children}</View>
      <Text style={{ color: on ? color : T.muted2, fontSize: 16, fontFamily: F.condHeavy }}>{on ? '✓' : '+'}</Text>
    </Pressable>
  )
}

export function Onboarding({ onDone }: { onDone: (p: Prefs) => void }) {
  const insets = useSafeAreaInsets()
  const [step, setStep] = useState(0)
  const [sports, setSports] = useState<string[]>([])
  const [books, setBooks] = useState<string[]>([])
  const [types, setTypes] = useState<string[]>([])
  const [level, setLevel] = useState<string | null>(null)
  const toggle = (arr: string[], set: (v: string[]) => void, v: string) => set(arr.includes(v) ? arr.filter(x => x !== v) : [...arr, v])
  const steps = [
    { title: 'Which sports do you follow?', sub: 'Pick a few. They go first everywhere.', ok: sports.length > 0 },
    { title: 'Where do you bet?', sub: 'The books and apps you use. Their prices show first.', ok: books.length > 0 },
    { title: 'What do you bet on?', sub: 'We surface these markets first.', ok: types.length > 0 },
    { title: 'How experienced are you?', sub: 'Sets how much explanation the pages carry.', ok: !!level },
  ]
  const st = steps[step]
  const finish = () => onDone({ sports, books, types, level, at: Date.now() })
  return (
    <View style={{ flex: 1, backgroundColor: '#05070D', paddingTop: insets.top + 12 }}>
      <ScrollView contentContainerStyle={{ paddingHorizontal: 18, paddingBottom: 140 }}>
        <View style={{ flexDirection: 'row', gap: 6, marginBottom: 22 }}>
          {steps.map((_, i) => <View key={i} style={{ flex: 1, height: 4, borderRadius: 3, backgroundColor: i <= step ? BRAND.primary : 'rgba(255,255,255,0.08)' }} />)}
        </View>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text style={s.step}>STEP {step + 1} OF {steps.length}</Text>
          <Pressable onPress={finish} hitSlop={8}><Text style={{ fontFamily: F.bodySemi, color: T.muted }}>Skip</Text></Pressable>
        </View>
        <Text style={s.title}>{st.title}</Text>
        <Text style={s.sub}>{st.sub}</Text>
        {step === 0 ? (
          <View style={s.grid}>
            {SPORTS.map(sp => {
              const th = themeFor(sp.key)
              return (
                <View key={sp.key} style={{ width: '48.5%' }}>
                  <Option wide on={sports.includes(sp.key)} color={th.primary} onPress={() => toggle(sports, setSports, sp.key)}>
                    <Text style={s.optText}>{sp.label}</Text>
                    {sp.esports ? <Text style={{ fontFamily: F.condBold, fontSize: 10, color: T.muted }}>ESPORTS</Text> : null}
                  </Option>
                </View>
              )
            })}
          </View>
        ) : null}
        {step === 1 ? (
          <View style={[s.grid, { gap: 10 }]}>
            {Object.entries(BOOKS).map(([k, b]) => (
              <Option key={k} on={books.includes(k)} onPress={() => toggle(books, setBooks, k)}>
                <BookDot book={k} size={22} /><Text style={s.optText}>{b.label}</Text>
              </Option>
            ))}
          </View>
        ) : null}
        {step === 2 ? (
          <View style={{ gap: 10 }}>
            {BET_TYPES.map(t => <Option key={t} wide on={types.includes(t)} onPress={() => toggle(types, setTypes, t)}><Text style={s.optText}>{t}</Text></Option>)}
          </View>
        ) : null}
        {step === 3 ? (
          <View style={{ gap: 10 }}>
            {LEVELS.map(l => (
              <Option key={l.key} wide on={level === l.key} onPress={() => setLevel(l.key)}>
                <View><Text style={s.optText}>{l.label}</Text><Text style={{ fontFamily: F.body, fontSize: 12, color: T.muted, marginTop: 2 }}>{l.sub}</Text></View>
              </Option>
            ))}
          </View>
        ) : null}
      </ScrollView>
      <View style={[s.bar, { paddingBottom: insets.bottom + 14 }]}>
        {step > 0 ? (
          <Pressable onPress={() => { tap(); setStep(step - 1) }} style={[s.next, { flex: 0, paddingHorizontal: 18, backgroundColor: 'transparent', borderWidth: 1, borderColor: T.glassLine }]}>
            <Text style={[s.nextText, { color: T.white }]}>‹</Text>
          </Pressable>
        ) : null}
        <Pressable disabled={!st.ok} onPress={() => { tap(); if (step < steps.length - 1) setStep(step + 1); else finish() }}
                   style={[s.next, { backgroundColor: st.ok ? BRAND.primary : 'rgba(255,255,255,0.06)' }]}>
          <Text style={[s.nextText, { color: st.ok ? BRAND.on : T.muted2 }]}>{step < steps.length - 1 ? 'Continue' : 'Let’s go'}</Text>
        </Pressable>
      </View>
    </View>
  )
}

const s = StyleSheet.create({
  step: { fontFamily: F.condBold, fontSize: 11.5, letterSpacing: 1.6, color: T.muted },
  title: { fontFamily: F.condHeavy, fontSize: 32, color: T.white, marginTop: 6, lineHeight: 34 },
  sub: { fontFamily: F.body, fontSize: 14, color: T.muted, marginTop: 8, marginBottom: 20 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', rowGap: 10 },
  opt: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10, paddingVertical: 13,
         paddingHorizontal: 14, borderRadius: 14, borderWidth: 1, borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.03)' },
  optText: { fontFamily: F.bodySemi, fontSize: 14.5, color: T.white },
  bar: { position: 'absolute', left: 0, right: 0, bottom: 0, flexDirection: 'row', gap: 10, paddingHorizontal: 18,
         paddingTop: 14, backgroundColor: 'rgba(5,7,13,0.96)' },
  next: { flex: 1, paddingVertical: 15, borderRadius: 16, alignItems: 'center' },
  nextText: { fontFamily: F.condHeavy, fontSize: 16 },
})
