// The prop page's shared pieces — one look for tennis, the NBA and the NFL:
// the prop chips, the windows over the hit chart, the panels and their rows,
// the rank and effect marks, and the lines panel. The page's top is the
// projection card (ProjectionCard, 1.3), which replaced the six-tile header.
//
// NUMBERS, NOT SENTENCES (the app's rule since 2026-10-12). Where the website
// writes a line of prose, these print the figures it was built from.
import { ReactNode } from 'react'
import { Pressable, ScrollView, StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native'
import { LinearGradient } from 'expo-linear-gradient'
import { Card } from './ui'
import { Skeleton } from './Skeleton'
import { HitChart } from './HitChart'
import { rateTone } from './ProjectionCard'
import { F, G, Grad, T, sideTone } from '@/theme'
import { Book, PickRow, fmtLine } from '@/lib/picks'
import { shortPropLabel } from '@/lib/board'
import { PropGame, Rate, bookName } from '@/lib/propdata'
import { select } from '@/lib/haptics'

export { rateTone }
export const one = (x: unknown) => (typeof x === 'number' && Number.isFinite(x) ? x.toFixed(1) : '—')
export const pctOf = (x: unknown) => (typeof x === 'number' && Number.isFinite(x) ? `${Math.round(x * 100)}%` : '—')
export function ordinal(n: number) {
  const t = n % 100
  if (t >= 11 && t <= 13) return `${n}th`
  return `${n}${({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] || 'th'}`
}

// A defensive rank, coloured by what it means for the player: 1st allows the
// least, so the toughest third is red and the softest third green.
export function Rk({ r, of = 30 }: { r: unknown; of?: number }) {
  if (typeof r !== 'number' || !r) return <Text style={[s.mark, { color: T.muted2 }]}>—</Text>
  const third = of / 3
  return <Text style={[s.mark, { color: r <= third ? T.red : r > of - third ? T.green : T.white }]}>{ordinal(r)}</Text>
}

// What a term did to the projection: ▲ green up, ▼ red down, — within 0.5%.
export function Fx({ f }: { f: unknown }) {
  if (typeof f !== 'number' || Math.abs(f - 1) < 0.005) return <Text style={[s.mark, { color: T.muted2 }]}>—</Text>
  const up = f > 1
  return (
    <Text style={[s.mark, { color: up ? T.green : T.red }]}>
      {up ? '▲' : '▼'} {Math.abs(Math.round((f - 1) * 100))}%
    </Text>
  )
}

// A section of the detail under the projection card: a lit mark before its
// title, so the sections read as separate things rather than one stack.
// `accent` colours the mark (default the OVER sweep; violet for the market).
export function Panel({ title, right, children, style, accent }:
  { title?: string; right?: ReactNode; children: ReactNode; style?: StyleProp<ViewStyle>; accent?: Grad }) {
  return (
    <Card style={[{ marginTop: 12 }, style]}>
      {title ? (
        <View style={s.panelHead}>
          <View style={s.panelTitleRow}>
            <LinearGradient colors={[...(accent || G.over)]} start={{ x: 0, y: 0 }} end={{ x: 0, y: 1 }} style={s.panelMark} />
            <Text style={s.panelTitle}>{title}</Text>
          </View>
          {right == null ? null : typeof right === 'string' ? <Text style={s.kRight}>{right}</Text> : right}
        </View>
      ) : null}
      {children}
    </Card>
  )
}

// One line of a panel, under a hairline.
export function PRow({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[s.row, style]}>{children}</View>
}

export function PanelLoading({ title, rows = 3 }: { title?: string; rows?: number }) {
  return (
    <Panel title={title}>
      {Array.from({ length: rows }).map((_, i) => <Skeleton key={i} h={14} style={{ marginTop: i ? 10 : 2 }} />)}
    </Panel>
  )
}

// ── THE PROP CHIPS (P2) ─────────────────────────────────────────────────────
// His other lines on this slate and book, by confidence; a tap switches the
// page to that prop.
export function PropChips({ rows, current, onPick }:
  { rows: PickRow[]; current: PickRow; onPick: (r: PickRow) => void }) {
  if (rows.length < 2) return null
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} style={s.chipsWrap} contentContainerStyle={s.chips}>
      {rows.map(r => {
        const on = r.propType === current.propType && r.line === current.line
        const tone = sideTone(r.lean).tone
        return (
          <Pressable key={`${r.propType}|${r.line}`} onPress={() => { if (!on) { select(); onPick(r) } }}
                     accessibilityRole="button" accessibilityState={{ selected: on }}
                     style={[s.chip, on && s.chipOn]}>
            {on ? <LinearGradient colors={[`${T.green}30`, `${T.cyan}10`]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
                                  style={StyleSheet.absoluteFill} /> : null}
            <View style={[s.chipDot, { backgroundColor: tone }]} />
            <Text style={[s.chipText, on && s.chipTextOn]}>
              {shortPropLabel(r.sport, r.propType)} <Text style={s.chipLine}>{fmtLine(r.line)}</Text>
            </Text>
          </Pressable>
        )
      })}
    </ScrollView>
  )
}

// ── THE HIT CHART AND ITS WINDOWS (P3) ──────────────────────────────────────
// Each window names its hit rate; one without games is disabled.
export type Win = { key: string; label: string; rate: Rate | null }

export function ChartPanel({ title, wins, value, onChange, state, none, games, line, proj, projTone, book,
                             against, foot }:
  { title: string; wins: Win[]; value: string; onChange: (k: string) => void
    state: 'loading' | 'none' | 'ready'; none?: string; games: PropGame[]
    line: number | null; proj: number | null; projTone: string; book: Book
    against?: string | null; foot?: string | null }) {
  const rate = wins.find(w => w.key === value)?.rate || null
  return (
    <Panel title={title}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={s.winsWrap} contentContainerStyle={s.wins}>
        {wins.map(w => {
          const on = w.key === value
          return (
            <Pressable key={w.key} disabled={!w.rate} onPress={() => { if (!on) { select(); onChange(w.key) } }}
                       accessibilityRole="button" accessibilityState={{ selected: on, disabled: !w.rate }}
                       style={[s.win, on && s.winOn]}>
              {on ? <LinearGradient colors={[`${T.cyan}26`, `${T.violet}14`]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
                                    style={StyleSheet.absoluteFill} /> : null}
              <Text style={[s.winK, on && { color: T.white }]} numberOfLines={1}>{w.label}</Text>
              <Text style={[s.winV, { color: w.rate ? rateTone(w.rate.pct) : T.muted2 }]}>
                {w.rate ? `${w.rate.pct}%` : '—'}
              </Text>
            </Pressable>
          )
        })}
      </ScrollView>
      <View style={{ marginTop: 8 }}>
        {state === 'loading' ? <Skeleton h={230} r={12} />
          : state === 'none' ? <Text style={s.none}>{none || 'No games to chart yet.'}</Text>
          : <HitChart games={games} line={line} proj={proj} projTone={projTone} bookName={bookName(book)} />}
      </View>
      {state === 'ready' && rate ? (
        <Text style={s.caption}>
          Over {fmtLine(line)} in <Text style={s.captionB}>{rate.o} of {rate.n}</Text>{against ? ` against ${against}` : ''}.
        </Text>
      ) : null}
      {state === 'ready' && foot ? <Text style={s.foot}>{foot}</Text> : null}
    </Panel>
  )
}

// ── THE LINES (P5) ──────────────────────────────────────────────────────────
// One line per book: this book's and the other book's for the same prop.
export type BookLine = { book: Book; line: number | null; lean: string }

export function LinesPanel({ lines }: { lines: BookLine[] }) {
  if (!lines.length) return null
  return (
    <Panel title="Lines">
      {lines.map(l => (
        <PRow key={l.book}>
          <Text style={[ps.cell, { flex: 1, fontFamily: F.bodySemi }]}>{bookName(l.book)}</Text>
          <Text style={s.lineNum}>{fmtLine(l.line)}</Text>
          <Text style={[s.lineLean, { color: sideTone(l.lean).tone }]}>{l.lean || '—'}</Text>
        </PRow>
      ))}
    </Panel>
  )
}

// Text styles the sport pages and the drivers share.
export const ps = StyleSheet.create({
  k: { fontFamily: F.condBold, fontSize: 10.5, letterSpacing: 1.3, textTransform: 'uppercase', color: T.muted2 },
  cell: { fontFamily: F.body, fontSize: 12.5, color: T.white },
  dim: { fontFamily: F.body, fontSize: 12.5, color: T.muted2 },
  num: { fontFamily: F.bodySemi, fontSize: 12.5, color: T.white, fontVariant: ['tabular-nums'] },
  title: { fontFamily: F.condBlack, fontSize: 16, color: T.white, letterSpacing: 0.3 },
  note: { fontFamily: F.body, fontSize: 11, color: T.muted2, marginTop: 2 },
  none: { fontFamily: F.body, fontSize: 12.5, color: T.muted2 },
})

const s = StyleSheet.create({
  kRight: { fontFamily: F.bodyMed, fontSize: 11.5, color: T.muted2 },
  mark: { fontFamily: F.bodySemi, fontSize: 12.5, fontVariant: ['tabular-nums'] },
  panelHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 8 },
  panelTitleRow: { flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 1 },
  panelMark: { width: 3, height: 13, borderRadius: 2 },
  panelTitle: { fontFamily: F.condBlack, fontSize: 12, letterSpacing: 1.4, textTransform: 'uppercase', color: T.white },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 7,
         borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  chipsWrap: { marginTop: 10, marginHorizontal: -16 },
  chips: { gap: 6, paddingHorizontal: 16 },
  chip: { minHeight: 36, paddingHorizontal: 12, borderRadius: 999, flexDirection: 'row', alignItems: 'center', gap: 7,
          borderWidth: 1, borderColor: T.glassLine, backgroundColor: T.glass, overflow: 'hidden' },
  chipOn: { borderColor: `${T.green}88` },
  chipDot: { width: 6, height: 6, borderRadius: 3 },
  chipText: { fontFamily: F.bodyMed, fontSize: 12.5, color: T.muted },
  chipTextOn: { fontFamily: F.bodySemi, color: T.white },
  chipLine: { color: T.muted2 },
  winsWrap: { marginHorizontal: -4 },
  wins: { gap: 6, paddingHorizontal: 4 },
  win: { minWidth: 54, minHeight: 44, paddingHorizontal: 10, paddingVertical: 4, borderRadius: 10, overflow: 'hidden',
         alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: T.glassLine, backgroundColor: T.glass },
  winOn: { borderColor: `${T.cyan}88` },
  winK: { fontFamily: F.bodySemi, fontSize: 10.5, color: T.muted2 },
  winV: { fontFamily: F.condHeavy, fontSize: 15, marginTop: 1, fontVariant: ['tabular-nums'] },
  none: { fontFamily: F.body, fontSize: 13, color: T.muted2, paddingVertical: 28, textAlign: 'center' },
  caption: { fontFamily: F.body, fontSize: 12, color: T.muted, marginTop: 6 },
  captionB: { fontFamily: F.bodySemi, color: T.white },
  foot: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, marginTop: 3 },
  lineNum: { fontFamily: F.condHeavy, fontSize: 15, color: T.white, fontVariant: ['tabular-nums'] },
  lineLean: { fontFamily: F.condHeavy, fontSize: 13.5, letterSpacing: 0.5, minWidth: 56, textAlign: 'right' },
})
