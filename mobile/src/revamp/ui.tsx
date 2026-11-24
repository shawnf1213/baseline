// Small pieces every revamp screen shares (iOS 1.4; a port of
// frontend/src/revamp/ui.jsx). Colours come from the current sport's theme:
// no rainbow sweeps — a fill is one colour; OVER / UNDER plain green and red.
import { ReactNode } from 'react'
import { Pressable, ScrollView, StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native'
import { Ring } from '@/components/Ring'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { bookMeta, fmtAm, fmtLine, implied, pct, rateTone } from './data'
import { LEAN, hl, tint, useTheme } from './sportTheme'

export function Glass({ children, style, onPress, glow }:
  { children: ReactNode; style?: StyleProp<ViewStyle>; onPress?: () => void; glow?: string }) {
  const body = (
    <View style={[s.glass, glow ? { borderColor: tint(glow, 0.22), shadowColor: glow, shadowOpacity: 0.28,
                                     shadowRadius: 14, shadowOffset: { width: 0, height: 6 } } : null, style]}>
      {children}
    </View>
  )
  if (!onPress) return body
  return <Pressable onPress={onPress} style={({ pressed }) => [pressed && { opacity: 0.9 }]}>{body}</Pressable>
}

export function BookDot({ book, size = 22 }: { book: string; size?: number }) {
  const m = bookMeta(book)
  return (
    <View style={{ width: size, height: size, borderRadius: 7, backgroundColor: tint(m.color, 0.14),
                   borderWidth: 1, borderColor: tint(m.color, 0.45), alignItems: 'center', justifyContent: 'center' }}>
      <Text style={{ color: m.color, fontFamily: F.condHeavy, fontSize: size * (m.short.length > 2 ? 0.36 : 0.44) }}>
        {m.short}
      </Text>
    </View>
  )
}

// One book's price for the side shown: its line, the price, the implied %.
export function BookChip({ book, entry: raw, side, best, better }:
  { book: string; entry: any; side: 'over' | 'under'; best?: boolean; better?: boolean }) {
  const th = useTheme()
  if (!raw) return null
  // A ladder-only book (Kalshi "N+") shows its rung at the consensus line.
  const entry = raw.line == null && raw.rung
    ? { ...raw, line: raw.rung.line, over: raw.rung.over, under: null, kind: 'ladder' } : raw
  if (entry.line == null) return null
  if (side === 'under' && entry.kind === 'ladder') return null
  const price = entry[side]
  const dfsOnly = entry.kind === 'standard' || entry.kind === 'goblin' || entry.kind === 'demon'
  const ip = implied(price)
  const h = hl(th)
  return (
    <View style={[s.chip, best && { backgroundColor: tint(h, 0.12), borderColor: tint(h, 0.75) }]}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
        <BookDot book={book} size={18} />
        <Text style={s.chipLine}>{side === 'under' ? 'U' : 'O'} {fmtLine(entry.line)}</Text>
        {better ? <Text style={{ color: h, fontSize: 9, fontFamily: F.condHeavy }}>★</Text> : null}
      </View>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', marginTop: 3, gap: 6 }}>
        <Text style={[s.chipPrice, price == null && { color: T.muted2 }]}>
          {price == null ? (dfsOnly ? (entry.kind === 'standard' ? 'Std' : entry.kind) : '—') : fmtAm(price)}
        </Text>
        <Text style={s.chipIp}>{ip == null ? '' : pct(ip)}</Text>
      </View>
    </View>
  )
}

// L5 / L10 / L20 / H2H / SZN as five bars with the rate under each.
// `focus`: the window the Board is sorted by — its label in the sport's colour
export function HitBars({ hits, side = 'over', compact, focus }: { hits: any; side?: string; compact?: boolean; focus?: string }) {
  const th = useTheme()
  const cols: [string, string][] = [['l5', 'L5'], ['l10', 'L10'], ['l20', 'L20'], ['h2h', 'H2H'], ['szn', 'SZN']]
  return (
    <View style={{ flexDirection: 'row', gap: 6 }}>
      {cols.map(([k, label]) => {
        const w = hits?.[k]
        const raw = w?.pct
        const p = raw == null ? null : side === 'under' ? 100 - raw : raw
        const c = rateTone(p)
        return (
          <View key={k} style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', marginBottom: 4 }}>
              <Text style={[s.barK, focus === k ? { color: th.primary } : null]}>{label}{focus === k ? ' ▼' : ''}</Text>
              {!compact && w?.n ? <Text style={[s.barK, { color: T.muted2 }]}>{w.n}</Text> : null}
            </View>
            <View style={s.barTrack}>
              <View style={{ width: `${p == null ? 0 : Math.max(4, p)}%`, height: '100%', borderRadius: 4,
                             backgroundColor: p == null ? 'transparent' : c }} />
            </View>
            <Text style={[s.barV, { color: p == null ? T.muted2 : c, fontSize: compact ? 13 : 15 }]}>
              {p == null ? '—' : `${p}%`}
            </Text>
          </View>
        )
      })}
    </View>
  )
}

// `text` replaces the number (an edge or EV "+12%"); long labels ("AVG EDGE") shrink to fit
export function RevRing({ value, label, size = 52, text, color }:
  { value: number | null; label: string; size?: number; text?: string; color?: string }) {
  const th = useTheme()
  if (value == null) return null
  const t = text ?? String(Math.round(value * 100))
  return (
    <Ring value={value * 100} size={size} stroke={5} tone={th.primary}>
      <Text style={{ fontFamily: F.condHeavy, fontSize: size * (t.length > 4 ? 0.22 : t.length > 3 ? 0.25 : 0.29),
                     color: color || T.white, lineHeight: size * 0.31 }}>
        {t}
      </Text>
      <Text numberOfLines={1} style={{ fontFamily: F.condBold, fontSize: label.length > 6 ? 7 : 8.5, color: T.muted,
                                       letterSpacing: label.length > 6 ? 0.2 : 0.6, maxWidth: size - 10 }}>{label}</Text>
    </Ring>
  )
}

export function SideTag({ side, children }: { side: string; children?: ReactNode }) {
  const under = side === 'under'
  return (
    <View style={{ paddingHorizontal: 8, paddingVertical: 3, borderRadius: 999, backgroundColor: under ? LEAN.under : LEAN.over }}>
      <Text style={{ fontFamily: F.condHeavy, fontSize: 12, letterSpacing: 0.6, color: under ? LEAN.onUnder : LEAN.onOver }}>
        {children || (under ? 'UNDER' : 'OVER')}
      </Text>
    </View>
  )
}

// OVER / UNDER switch: the active side in its plain lean colour.
export function SideSwitch({ side, onChange, big }: { side: string; onChange: (s: 'over' | 'under') => void; big?: boolean }) {
  return (
    <View style={{ flexDirection: 'row', gap: 6 }}>
      {(['over', 'under'] as const).map(sd => {
        const on = sd === side
        return (
          <Pressable key={sd} onPress={() => { tap(); onChange(sd) }} hitSlop={6}
                     style={{ paddingHorizontal: big ? 13 : 10, paddingVertical: big ? 7 : 4, borderRadius: 999,
                              borderWidth: 1, borderColor: on ? 'transparent' : T.glassLine,
                              backgroundColor: on ? (sd === 'under' ? LEAN.under : LEAN.over) : 'transparent' }}>
            <Text style={{ fontFamily: F.condHeavy, fontSize: big ? 14 : 12.5, letterSpacing: 0.6,
                           color: on ? (sd === 'under' ? LEAN.onUnder : LEAN.onOver) : T.muted }}>
              {sd.toUpperCase()}
            </Text>
          </Pressable>
        )
      })}
    </View>
  )
}

export type PillOpt = { key: string; label: string; badge?: number | null; color?: string; on?: string }

// Pills. Only the ACTIVE one takes a colour — its own (a sport pill fills
// with its sport) or the current sport's primary. Unselected pills are
// neutral: the glass hairline, white text, no dot (operator 11/23: "it should
// only fill with each sports color when a different sport is selected").
export function Pills({ options, value, onChange, size = 'md' }:
  { options: PillOpt[]; value: string; onChange: (k: string) => void; size?: 'sm' | 'md' }) {
  const th = useTheme()
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, paddingRight: 8 }}>
      {options.map(o => {
        const on = o.key === value
        const col = o.color || th.primary
        return (
          <Pressable key={o.key} onPress={() => { tap(); onChange(o.key) }}
                     style={{ flexDirection: 'row', alignItems: 'center', gap: 6,
                              paddingHorizontal: size === 'sm' ? 11 : 15, paddingVertical: size === 'sm' ? 6 : 9,
                              borderRadius: 999, borderWidth: 1,
                              borderColor: on ? col : T.glassLine,
                              backgroundColor: on ? col : 'rgba(255,255,255,0.03)' }}>
            <Text style={{ fontFamily: on ? F.condHeavy : F.condBold, fontSize: size === 'sm' ? 13 : 15, letterSpacing: 0.4,
                           color: on ? (o.on || th.on) : T.white }}>
              {o.label}{o.badge != null ? `  ${o.badge}` : ''}
            </Text>
          </Pressable>
        )
      })}
    </ScrollView>
  )
}

export function Section({ title, right, children }: { title: string; right?: ReactNode; children: ReactNode }) {
  const th = useTheme()
  return (
    <View style={{ marginTop: 18 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <View style={{ width: 3, height: 13, borderRadius: 2, backgroundColor: th.primary }} />
          <Text style={s.section}>{title.toUpperCase()}</Text>
        </View>
        {right}
      </View>
      {children}
    </View>
  )
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <Glass style={{ paddingVertical: 30, paddingHorizontal: 20, alignItems: 'center' }}>
      <Text style={{ fontFamily: F.condHeavy, fontSize: 20, color: T.white, textAlign: 'center' }}>{title}</Text>
      {hint ? <Text style={{ fontFamily: F.body, fontSize: 13.5, color: T.muted, marginTop: 8, textAlign: 'center', lineHeight: 20 }}>{hint}</Text> : null}
    </Glass>
  )
}

export function Loading({ label = 'Reading every book…' }: { label?: string }) {
  return (
    <View style={{ gap: 12 }}>
      {[0, 1, 2].map(i => (
        <Glass key={i} style={{ padding: 16, height: 170, opacity: 0.6 - i * 0.15 }}>
          <View style={{ width: '45%', height: 14, borderRadius: 6, backgroundColor: 'rgba(255,255,255,0.07)' }} />
          <View style={{ width: '30%', height: 10, borderRadius: 6, backgroundColor: 'rgba(255,255,255,0.05)', marginTop: 10 }} />
          <View style={{ flexDirection: 'row', gap: 8, marginTop: 22 }}>
            {[0, 1, 2, 3].map(j => <View key={j} style={{ width: 70, height: 44, borderRadius: 12, backgroundColor: 'rgba(255,255,255,0.04)' }} />)}
          </View>
          {i === 0 ? <Text style={{ color: T.muted2, fontSize: 12, marginTop: 16, fontFamily: F.body }}>{label}</Text> : null}
        </Glass>
      ))}
    </View>
  )
}

const s = StyleSheet.create({
  glass: { backgroundColor: '#0B1019', borderWidth: 1, borderColor: T.glassLine, borderRadius: 18 },
  chip: { minWidth: 74, borderRadius: 12, paddingHorizontal: 9, paddingVertical: 7, borderWidth: 1,
          borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.025)' },
  chipLine: { fontFamily: F.condHeavy, fontSize: 14, color: T.white },
  chipPrice: { fontFamily: F.bodySemi, fontSize: 12.5, color: T.white },
  chipIp: { fontFamily: F.body, fontSize: 11, color: T.muted },
  barK: { fontFamily: F.condBold, fontSize: 10.5, color: T.muted, letterSpacing: 0.4 },
  barTrack: { height: 6, borderRadius: 4, backgroundColor: 'rgba(255,255,255,0.06)', overflow: 'hidden' },
  barV: { fontFamily: F.condHeavy, marginTop: 4 },
  section: { fontFamily: F.condBold, fontSize: 13, letterSpacing: 1.6, color: T.muted },
})
