// The prop page's shared pieces — one look for tennis, the NBA and the NFL:
// the header with its six tiles and the hand-off to Project, the prop chips,
// the windows over the hit chart, the panels and their rows, the rank and
// effect marks, and the lines panel. The website's PropPage.jsx Tile, Rk and
// panels, drawn with the app's Card and type.
//
// NUMBERS, NOT SENTENCES (the app's rule since 2026-10-12). Where the website
// writes a line of prose, these print the figures it was built from.
import { ReactNode } from 'react'
import { Pressable, ScrollView, StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native'
import { Card } from './ui'
import { Skeleton } from './Skeleton'
import { PlayerAvatar } from './Avatar'
import { ResultBadge } from './PickCard'
import { HitChart } from './HitChart'
import { F, T, sideTone } from '@/theme'
import { Book, PickRow, fmtLine, fmtSigned, resultMeta } from '@/lib/picks'
import { shortPropLabel } from '@/lib/board'
import { PropGame, Rate, bookName } from '@/lib/propdata'
import { select, tap } from '@/lib/haptics'

export const one = (x: unknown) => (typeof x === 'number' && Number.isFinite(x) ? x.toFixed(1) : '—')
export const pctOf = (x: unknown) => (typeof x === 'number' && Number.isFinite(x) ? `${Math.round(x * 100)}%` : '—')
export function ordinal(n: number) {
  const t = n % 100
  if (t >= 11 && t <= 13) return `${n}th`
  return `${n}${({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] || 'th'}`
}
// A hit rate's colour: 60%+ green, 40% or less red.
export const rateTone = (pct: number | null | undefined) =>
  pct == null ? T.white : pct >= 60 ? T.green : pct <= 40 ? T.red : T.white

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

export function Panel({ title, right, children, style }:
  { title?: string; right?: ReactNode; children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return (
    <Card style={[{ marginTop: 10 }, style]}>
      {title ? (
        <View style={s.panelHead}>
          <Text style={s.k}>{title}</Text>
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

// ── THE HEADER (P1) ─────────────────────────────────────────────────────────
// The face, who and when, then six tiles in two rows of three: our number in
// its lean colour, the book's line, the edge, confidence (with P(over) on the
// NBA and NFL), his average over the last ten and how many of them went over.
export type HeaderTiles = {
  proj: number | null
  lean: string
  line: number | null
  book: Book
  conf: number | null
  pOver: number | null
  avg10: number | null
  avgLabel: string          // "L10 avg"; tennis "L10 Hard"
  over10: Rate | null
}

function Tile({ k, v, tone, sub }: { k: string; v: string; tone?: string; sub?: string }) {
  return (
    <View style={s.tile}>
      <Text style={s.k} numberOfLines={1}>{k}</Text>
      <Text style={[s.tileV, { color: tone || T.white }]} numberOfLines={1} adjustsFontSizeToFit>{v}</Text>
      <Text style={s.tileSub} numberOfLines={1}>{sub || ' '}</Text>
    </View>
  )
}

export function PropHeader({ row, sub, t, onProject }:
  { row: PickRow; sub: string; t: HeaderTiles; onProject?: (() => void) | null }) {
  const st = sideTone(t.lean)
  const edge = t.proj != null && t.line != null ? t.proj - t.line : null
  const graded = resultMeta(row.result).tone !== 'pending'
  return (
    <Card style={{ marginTop: 6 }}>
      <View style={s.who}>
        <PlayerAvatar sport={row.sport} name={row.player} size={52} ring={t.proj != null && st.side ? st.tone : null}
                      team={row.team} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={s.name} numberOfLines={2}>{row.player}</Text>
          {sub ? <Text style={s.sub} numberOfLines={2}>{sub}</Text> : null}
        </View>
      </View>
      <View style={s.tiles}>
        <Tile k="Proj" v={one(t.proj)} tone={st.tone} sub={t.lean} />
        <Tile k="Line" v={fmtLine(t.line)} sub={bookName(t.book)} />
        <Tile k="Edge" v={edge != null ? fmtSigned(edge) : '—'} tone={st.tone} />
        <Tile k="Conf" v={t.conf != null ? String(Math.round(t.conf)) : '—'}
              sub={t.pOver != null ? `P(over) ${Math.round(t.pOver * 100)}%` : ''} />
        <Tile k={t.avgLabel} v={one(t.avg10)} />
        <Tile k="Over L10" v={t.over10 ? `${t.over10.o}/${t.over10.n}` : '—'}
              tone={t.over10 ? rateTone(t.over10.pct) : T.white} sub={t.over10 ? `${t.over10.pct}%` : ''} />
      </View>
      {graded ? (
        <View style={s.result}>
          <Text style={s.k}>Result</Text>
          <ResultBadge r={row} big />
          {row.line != null ? <Text style={s.resultSub}>line {fmtLine(row.line)}</Text> : null}
        </View>
      ) : null}
      {onProject ? (
        <Pressable onPress={() => { tap(); onProject() }} accessibilityRole="button"
                   style={({ pressed }) => [s.project, pressed && { opacity: 0.85 }]}>
          <Text style={s.projectText}>Full projection →</Text>
        </Pressable>
      ) : null}
    </Card>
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
        return (
          <Pressable key={`${r.propType}|${r.line}`} onPress={() => { if (!on) { select(); onPick(r) } }}
                     accessibilityRole="button" accessibilityState={{ selected: on }}
                     style={[s.chip, on && s.chipOn]}>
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
    <Panel>
      <Text style={[s.k, { fontSize: 11 }]}>{title}</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={s.winsWrap} contentContainerStyle={s.wins}>
        {wins.map(w => {
          const on = w.key === value
          return (
            <Pressable key={w.key} disabled={!w.rate} onPress={() => { if (!on) { select(); onChange(w.key) } }}
                       accessibilityRole="button" accessibilityState={{ selected: on, disabled: !w.rate }}
                       style={[s.win, on && s.winOn]}>
              <Text style={s.winK} numberOfLines={1}>{w.label}</Text>
              <Text style={[s.winV, { color: w.rate ? rateTone(w.rate.pct) : T.muted2 }]}>
                {w.rate ? `${w.rate.pct}%` : '—'}
              </Text>
            </Pressable>
          )
        })}
      </ScrollView>
      <View style={{ marginTop: 10 }}>
        {state === 'loading' ? <Skeleton h={270} r={12} />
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
  k: ps.k,
  kRight: { fontFamily: F.bodyMed, fontSize: 11.5, color: T.muted2 },
  mark: { fontFamily: F.bodySemi, fontSize: 12.5, fontVariant: ['tabular-nums'] },
  panelHead: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', gap: 8, marginBottom: 8 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 7,
         borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  who: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  name: { fontFamily: F.condHeavy, fontSize: 22, lineHeight: 25, color: T.white, letterSpacing: 0.2 },
  sub: { fontFamily: F.body, fontSize: 12.5, color: T.muted, marginTop: 3, lineHeight: 17 },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 12, marginTop: 14 },
  tile: { width: '33.333%', paddingRight: 8 },
  tileV: { fontFamily: F.condHeavy, fontSize: 21, lineHeight: 25, marginTop: 1, fontVariant: ['tabular-nums'] },
  tileSub: { fontFamily: F.body, fontSize: 10.5, color: T.muted2 },
  result: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 14, paddingTop: 12,
            borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  resultSub: { fontFamily: F.body, fontSize: 12, color: T.muted2 },
  project: { minHeight: 44, marginTop: 14, borderRadius: T.r1, alignItems: 'center', justifyContent: 'center',
             borderWidth: 1, borderColor: `${T.green}55`, backgroundColor: `${T.green}14` },
  projectText: { fontFamily: F.bodySemi, fontSize: 14, color: T.green },
  chipsWrap: { marginTop: 10, marginHorizontal: -16 },
  chips: { gap: 6, paddingHorizontal: 16 },
  chip: { minHeight: 38, paddingHorizontal: 12, borderRadius: 9, justifyContent: 'center',
          borderWidth: 1, borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.03)' },
  chipOn: { borderColor: `${T.green}66`, backgroundColor: `${T.green}1A` },
  chipText: { fontFamily: F.bodyMed, fontSize: 12.5, color: T.muted },
  chipTextOn: { fontFamily: F.bodySemi, color: T.white },
  chipLine: { color: T.muted2 },
  winsWrap: { marginTop: 8, marginHorizontal: -4 },
  wins: { gap: 4, paddingHorizontal: 4 },
  win: { minWidth: 50, minHeight: 44, paddingHorizontal: 9, paddingVertical: 4, borderRadius: 8,
         alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'transparent' },
  winOn: { borderColor: T.glassLineHi, backgroundColor: 'rgba(255,255,255,0.08)' },
  winK: { fontFamily: F.bodySemi, fontSize: 10.5, color: T.muted2 },
  winV: { fontFamily: F.condHeavy, fontSize: 14, marginTop: 1, fontVariant: ['tabular-nums'] },
  none: { fontFamily: F.body, fontSize: 13, color: T.muted2, paddingVertical: 28, textAlign: 'center' },
  caption: { fontFamily: F.body, fontSize: 12, color: T.muted, marginTop: 8 },
  captionB: { fontFamily: F.bodySemi, color: T.white },
  foot: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, marginTop: 3 },
  lineNum: { fontFamily: F.condHeavy, fontSize: 15, color: T.white, fontVariant: ['tabular-nums'] },
  lineLean: { fontFamily: F.condHeavy, fontSize: 13.5, letterSpacing: 0.5, minWidth: 56, textAlign: 'right' },
})
