// THE PROJECTION CARD (1.3) — the whole answer on one screen.
//
// Operator, 2026-11-21: "projection pages, etc still look very plain and
// clumped together, if someone wanted to take a screenshot of the full
// projection it would take about 2-3 screenshots". So the top of every prop
// page and projection is one card holding the whole read: who and when, our
// number against the line with the edge and the confidence, the hit rates
// over each window, the last ten games as bars against the line, the key
// numbers for each side (tennis) and the facts that frame it. It fits on one
// phone screen and screenshots as one image, with the mark in its corner. The
// sections under it are the detail behind each part.
//
// NOTHING HERE DECIDES ANYTHING. Every value is the caller's: the projection,
// lean and confidence the backend produced, the games the history read
// returned. This only lays them out.
import { ReactNode, useState } from 'react'
import { LayoutChangeEvent, Pressable, StyleSheet, Text, View } from 'react-native'
import { LinearGradient } from 'expo-linear-gradient'
// react-native-svg's G is aliased: theme's G is the gradients.
import Svg, { Circle, Defs, G as G2, Line, LinearGradient as SvgGradient, Rect, Stop, Text as SvgText } from 'react-native-svg'
import { EdgeCard } from './ui'
import { PlayerAvatar } from './Avatar'
import { ResultBadge } from './PickCard'
import { F, G, T, sideTone, tier } from '@/theme'
import { PickRow, fmtLine, fmtSigned, resultMeta } from '@/lib/picks'
import type { PropGame, Rate } from '@/lib/propdata'
import type { SportKey } from '@/lib/sports'
import { tap } from '@/lib/haptics'

export type KeyStat = { label: string; text: string; accent?: boolean }
export type Fact = { k: string; v: string; tone?: string }

export type ProjectionCardProps = {
  sport: SportKey
  row: PickRow                     // the prop: player, team, result
  sub: string                      // "WTA · vs Pegula · Hard · Today 2:00 PM"
  propLabel: string                // "Total Games"
  proj: number | null
  line: number | null
  lineLabel: string                // "PrizePicks", "Your line"
  lean: string
  conf: number | null
  pOver?: number | null            // 0–1, NBA and NFL
  wins: { label: string; rate: Rate | null }[]
  avg?: { label: string; value: number | null } | null
  games: PropGame[]                // oldest → newest; the last ten are drawn
  gamesWord?: string               // "matches", "games"
  keyStats?: { left: { name: string; rows: KeyStat[] }; right: { name: string; rows: KeyStat[] } } | null
  facts?: Fact[]
  onProject?: (() => void) | null
  children?: ReactNode
}

const one = (x: unknown) => (typeof x === 'number' && Number.isFinite(x) ? x.toFixed(1) : '—')
export const rateTone = (pct: number | null | undefined) =>
  pct == null ? T.white : pct >= 60 ? T.green : pct <= 40 ? T.red : T.white

export function ProjectionCard(p: ProjectionCardProps) {
  const st = sideTone(p.lean)
  const has = p.proj != null
  const edge = p.proj != null && p.line != null ? p.proj - p.line : null
  const graded = resultMeta(p.row.result).tone !== 'pending'
  const tr = tier(p.conf)
  const last = p.games.slice(-10)
  const over = p.line != null && last.length ? last.filter(g => g.value > p.line!).length : null
  return (
    <EdgeCard colors={has && st.side ? st.grad : G.brand} style={{ marginTop: 6 }} padding={0}>
      {/* WHO AND WHEN */}
      <View style={s.head}>
        <PlayerAvatar sport={p.sport} name={p.row.player} size={48} ring={has && st.side ? st.tone : T.cyan} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={s.name} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.8}>{p.row.player}</Text>
          {p.sub ? <Text style={s.sub} numberOfLines={2}>{p.sub}</Text> : null}
        </View>
        {graded ? <ResultBadge r={p.row} big /> : st.side && has ? (
          <LinearGradient colors={[...st.grad]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={s.lean}>
            <Text style={s.leanText}>{st.side}</Text>
          </LinearGradient>
        ) : null}
      </View>

      {/* THE NUMBER AGAINST THE LINE */}
      <View style={s.verdict}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={s.prop} numberOfLines={1}>{p.propLabel}</Text>
          <View style={s.numRow}>
            <Text style={[s.big, has && st.side ? { textShadowColor: `${st.tone}AA` } : null]}
                  numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.7}>{one(p.proj)}</Text>
            <View style={s.vsLine}>
              <View style={s.pair}>
                <Text style={s.k}>{p.lineLabel || 'Line'}</Text>
                <Text style={s.mid}>{fmtLine(p.line)}</Text>
              </View>
              <View style={s.pair}>
                <Text style={s.k}>Edge</Text>
                <Text style={[s.mid, { color: edge == null ? T.muted : st.tone }]}>{edge != null ? fmtSigned(edge) : '—'}</Text>
              </View>
            </View>
          </View>
          <Text style={s.caption}>Baseline projection</Text>
        </View>
        <GradientRing value={p.conf} colors={has && st.side ? st.grad : G.violet} size={84}>
          <Text style={s.ringNum}>{p.conf != null ? Math.round(p.conf) : '—'}</Text>
          <Text style={s.ringK}>{p.conf != null ? (tr.label ? tr.label.toLowerCase() : 'conf.') : 'conf.'}</Text>
          {p.pOver != null ? <Text style={s.ringSub}>P(over) {Math.round(p.pOver * 100)}%</Text> : null}
        </GradientRing>
      </View>

      {/* THE HIT RATES AND THE LAST TEN */}
      <View style={s.band}>
        <View style={s.strip}>
          {p.wins.map(w => (
            <View key={w.label} style={s.cell}>
              <Text style={s.cellK} numberOfLines={1}>{w.label}</Text>
              <Text style={[s.cellV, { color: w.rate ? rateTone(w.rate.pct) : T.muted2 }]}>
                {w.rate ? `${w.rate.pct}%` : '—'}
              </Text>
              <Text style={s.cellSub}>{w.rate ? `${w.rate.o}/${w.rate.n}` : ' '}</Text>
            </View>
          ))}
          {p.avg ? (
            <View style={s.cell}>
              <Text style={s.cellK} numberOfLines={1}>{p.avg.label}</Text>
              <Text style={s.cellV}>{one(p.avg.value)}</Text>
              <Text style={s.cellSub}>average</Text>
            </View>
          ) : null}
        </View>
        {last.length ? (
          <>
            <View style={s.barsHead}>
              <Text style={s.k}>Last {last.length} {p.gamesWord || 'games'}</Text>
              {over != null ? (
                <Text style={s.barsCount}>
                  <Text style={{ color: rateTone((over / last.length) * 100), fontFamily: F.bodySemi }}>{over}/{last.length}</Text> over {fmtLine(p.line)}
                </Text>
              ) : null}
            </View>
            <MiniBars games={last} line={p.line} proj={p.proj} projTone={st.side ? st.tone : T.cyan} />
          </>
        ) : null}
      </View>

      {/* EACH SIDE'S KEY NUMBERS (tennis): two separate lists, one per player,
          each in that player's colour — not a duel, so the values never meet
          in the middle as if they were one stat. */}
      {p.keyStats && (p.keyStats.left.rows.length || p.keyStats.right.rows.length) ? (
        <View style={s.keys}>
          {[p.keyStats.left, p.keyStats.right].map((side, i) => (
            <View key={i} style={s.keyCol}>
              <View style={s.keyHead}>
                <View style={[s.keyDot, { backgroundColor: i ? T.violet : T.green }]} />
                <Text style={[s.keyWho, { color: i ? T.violetHi : T.green }]} numberOfLines={1}>{side.name}</Text>
              </View>
              {side.rows.map(r => (
                <View key={r.label} style={s.keyRow}>
                  <Text style={s.keyK} numberOfLines={1}>{r.label}</Text>
                  <Text style={[s.keyV, r.accent && { color: T.cyan }]}>{r.text}</Text>
                </View>
              ))}
            </View>
          ))}
        </View>
      ) : null}

      {/* WHAT FRAMES IT */}
      {p.facts?.length ? (
        <View style={s.facts}>
          {p.facts.map(f => (
            <View key={f.k} style={s.fact}>
              <Text style={s.factK}>{f.k}</Text>
              <Text style={[s.factV, f.tone ? { color: f.tone } : null]} numberOfLines={1}>{f.v}</Text>
            </View>
          ))}
        </View>
      ) : null}

      {p.children}

      <View style={s.foot}>
        {p.onProject ? (
          <Pressable onPress={() => { tap(); p.onProject?.() }} accessibilityRole="button"
                     style={({ pressed }) => [s.project, pressed && { opacity: 0.85 }]}>
            <LinearGradient colors={[`${T.green}2A`, `${T.cyan}14`]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
                            style={StyleSheet.absoluteFill} />
            <Text style={s.projectText}>Full projection →</Text>
          </Pressable>
        ) : <View style={{ flex: 1 }} />}
        <Text style={s.mark}>BASE<Text style={{ color: T.green }}>LINE</Text></Text>
      </View>
    </EdgeCard>
  )
}

// ── THE CONFIDENCE RING, IN THE LEAN'S GRADIENT ─────────────────────────────
let ringSeq = 0
export function GradientRing({ value, colors, size = 84, stroke = 7, children }:
  { value: number | null | undefined; colors: readonly string[]; size?: number; stroke?: number; children?: ReactNode }) {
  const [id] = useState(() => `gr${++ringSeq}`)
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const pct = value == null ? 0 : Math.max(0, Math.min(100, value)) / 100
  const mid = size / 2
  return (
    <View style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <Svg width={size} height={size} style={StyleSheet.absoluteFill}>
        <Defs>
          <SvgGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <Stop offset="0" stopColor={colors[0]} />
            <Stop offset="1" stopColor={colors[colors.length - 1]} />
          </SvgGradient>
        </Defs>
        <Circle cx={mid} cy={mid} r={r} fill="none" stroke="rgba(150,170,255,0.12)" strokeWidth={stroke} />
        {pct > 0 ? (
          <Circle cx={mid} cy={mid} r={r} fill="none" stroke={`url(#${id})`} strokeWidth={stroke}
                  strokeDasharray={`${c * pct} ${c}`} strokeLinecap="round"
                  transform={`rotate(-90 ${mid} ${mid})`} />
        ) : null}
      </Svg>
      {children}
    </View>
  )
}

// ── THE LAST TEN, AS BARS AGAINST THE LINE ──────────────────────────────────
// The detail chart's colours in miniature: over the line in the OVER gradient,
// under it in the UNDER one, level grey; the book's line solid white and ours
// dashed in the lean's colour. Values print over the bars while they fit.
const MB_H = 74
let barSeq = 0
export function MiniBars({ games, line, proj, projTone }:
  { games: PropGame[]; line: number | null; proj: number | null; projTone: string }) {
  const [w, setW] = useState(0)
  const [ids] = useState(() => { const n = ++barSeq; return { o: `mbo${n}`, u: `mbu${n}` } })
  const top = Math.max(1, ...games.map(g => g.value), line ?? 0, proj ?? 0) * 1.12
  const padT = 13
  const y = (v: number) => padT + (1 - Math.max(0, v) / top) * (MB_H - padT - 2)
  const n = Math.max(1, games.length)
  const slot = w / n
  const bw = Math.max(3, Math.min(26, slot * 0.66))
  return (
    <View style={{ height: MB_H, marginTop: 6 }} onLayout={(e: LayoutChangeEvent) => setW(Math.round(e.nativeEvent.layout.width))}>
      {w > 0 ? (
        <Svg width={w} height={MB_H}>
          <Defs>
            <SvgGradient id={ids.o} x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0" stopColor={G.over[1]} />
              <Stop offset="1" stopColor={G.over[0]} stopOpacity={0.75} />
            </SvgGradient>
            <SvgGradient id={ids.u} x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0" stopColor={G.under[1]} />
              <Stop offset="1" stopColor={G.under[0]} stopOpacity={0.75} />
            </SvgGradient>
          </Defs>
          {games.map((g, i) => {
            const cx = slot * i + slot / 2
            const t = y(g.value)
            const h = Math.max(2, MB_H - 2 - t)
            const fill = line == null ? T.muted2 : g.value > line ? `url(#${ids.o})` : g.value < line ? `url(#${ids.u})` : T.muted2
            const label = Number.isInteger(g.value) ? String(g.value) : g.value.toFixed(1)
            return (
              <G2 key={i}>
                <Rect x={cx - bw / 2} y={t} width={bw} height={h} rx={Math.min(4, bw / 2)} fill={fill} />
                {slot >= 22 ? (
                  <SvgLabel x={cx} y={t - 3} text={label} />
                ) : null}
              </G2>
            )
          })}
          {line != null ? (
            <>
              <Line x1={0} x2={w} y1={y(line)} y2={y(line)} stroke="rgba(0,0,0,0.7)" strokeWidth={4} />
              <Line x1={0} x2={w} y1={y(line)} y2={y(line)} stroke="#ffffff" strokeWidth={1.6} />
            </>
          ) : null}
          {proj != null ? (
            <Line x1={0} x2={w} y1={y(proj)} y2={y(proj)} stroke={projTone} strokeWidth={2} strokeDasharray="6 4" />
          ) : null}
        </Svg>
      ) : null}
    </View>
  )
}

function SvgLabel({ x, y, text }: { x: number; y: number; text: string }) {
  return <SvgText x={x} y={y} textAnchor="middle" fontSize={9.5} fontFamily={F.condBold} fill={T.muted}>{text}</SvgText>
}

const s = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: T.s3, paddingTop: T.s3 },
  name: { fontFamily: F.condHeavy, fontSize: 23, lineHeight: 26, color: T.white, letterSpacing: 0.2 },
  sub: { fontFamily: F.body, fontSize: 12, color: T.muted, marginTop: 2, lineHeight: 16 },
  lean: { borderRadius: 9, paddingHorizontal: 11, paddingVertical: 5 },
  leanText: { fontFamily: F.condHeavy, fontSize: 14, letterSpacing: 1.2, color: '#04120a' },
  verdict: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: T.s3, paddingTop: 12 },
  prop: { fontFamily: F.condBlack, fontSize: 12, letterSpacing: 1.6, textTransform: 'uppercase', color: T.cyan },
  numRow: { flexDirection: 'row', alignItems: 'center', gap: 14, marginTop: 1 },
  big: { fontFamily: F.condHeavy, fontSize: 56, lineHeight: 60, color: T.white, letterSpacing: -1,
         textShadowColor: 'transparent', textShadowRadius: 18, textShadowOffset: { width: 0, height: 0 },
         fontVariant: ['tabular-nums'], maxWidth: '52%' },
  vsLine: { gap: 6 },
  pair: { flexDirection: 'row', alignItems: 'baseline', gap: 6 },
  k: { fontFamily: F.condBold, fontSize: 10, letterSpacing: 1.2, textTransform: 'uppercase', color: T.muted2 },
  mid: { fontFamily: F.condHeavy, fontSize: 19, lineHeight: 21, color: T.white, fontVariant: ['tabular-nums'] },
  caption: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, marginTop: -2 },
  ringNum: { fontFamily: F.condHeavy, fontSize: 27, lineHeight: 28, color: T.white },
  ringK: { fontFamily: F.condBold, fontSize: 9, letterSpacing: 1, textTransform: 'uppercase', color: T.muted },
  ringSub: { fontFamily: F.condBold, fontSize: 8.5, letterSpacing: 0.4, color: T.muted2, marginTop: 1 },
  band: { marginTop: 12, marginHorizontal: 10, padding: 10, borderRadius: T.r2,
          backgroundColor: 'rgba(4,6,11,0.55)', borderWidth: StyleSheet.hairlineWidth, borderColor: T.glassLine },
  strip: { flexDirection: 'row' },
  cell: { flex: 1, minWidth: 0, alignItems: 'center' },
  cellK: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 0.9, textTransform: 'uppercase', color: T.muted2 },
  cellV: { fontFamily: F.condHeavy, fontSize: 19, lineHeight: 22, color: T.white, marginTop: 1, fontVariant: ['tabular-nums'] },
  cellSub: { fontFamily: F.body, fontSize: 9.5, color: T.muted2 },
  barsHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', marginTop: 10 },
  barsCount: { fontFamily: F.body, fontSize: 11, color: T.muted },
  keys: { flexDirection: 'row', gap: 16, marginTop: 10, marginHorizontal: T.s3 },
  keyCol: { flex: 1, minWidth: 0 },
  keyHead: { flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 3 },
  keyDot: { width: 6, height: 6, borderRadius: 3 },
  keyWho: { flex: 1, fontFamily: F.condBlack, fontSize: 10.5, letterSpacing: 1.1, textTransform: 'uppercase' },
  keyRow: { flexDirection: 'row', alignItems: 'baseline', gap: 6, paddingVertical: 3,
            borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  keyK: { flex: 1, fontFamily: F.body, fontSize: 11, color: T.muted },
  keyV: { fontFamily: F.condHeavy, fontSize: 14.5, color: T.white, fontVariant: ['tabular-nums'] },
  facts: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 10, marginHorizontal: T.s3 },
  fact: { flexDirection: 'row', alignItems: 'baseline', gap: 5, paddingHorizontal: 9, paddingVertical: 5, borderRadius: 999,
          backgroundColor: 'rgba(139,92,246,0.10)', borderWidth: 1, borderColor: 'rgba(139,92,246,0.30)' },
  factK: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 0.9, textTransform: 'uppercase', color: T.violetHi },
  factV: { fontFamily: F.condHeavy, fontSize: 13, color: T.white, fontVariant: ['tabular-nums'] },
  foot: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: T.s3, paddingTop: 10, paddingBottom: 12 },
  project: { flex: 1, minHeight: 40, borderRadius: T.r1, alignItems: 'center', justifyContent: 'center', overflow: 'hidden',
             borderWidth: 1, borderColor: `${T.green}55` },
  projectText: { fontFamily: F.bodySemi, fontSize: 13.5, color: T.green },
  mark: { fontFamily: F.condHeavy, fontSize: 11, letterSpacing: 2.4, color: 'rgba(255,255,255,0.55)' },
})
