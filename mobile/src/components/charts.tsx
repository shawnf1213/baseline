// The visual pieces a pick's evidence is drawn with: the line-versus-
// projection scale, a confidence meter, the hit windows as rings, the game
// log with the book line and the average drawn through it, and the pieces
// the Project tab compares two sides with (duel rows, tiles, split bars).
import { ReactNode } from 'react'
import { StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native'
import { LinearGradient } from 'expo-linear-gradient'
import { Ring } from './Ring'
import { Card } from './ui'
import { BigLine, pb } from './projectBits'
import { F, G, Grad, T } from '@/theme'
import { Hist, fmt, fmtLine } from '@/lib/picks'

// ── BOOK LINE vs BASELINE ───────────────────────────────────────────────────
export function EdgeScale({ line, proj, tone }: { line: number | null; proj: number | null; tone: string }) {
  if (typeof line !== 'number' || typeof proj !== 'number') return null
  const lo = Math.min(line, proj), hi = Math.max(line, proj)
  const pad = Math.max((hi - lo) * 0.35, Math.abs(hi) * 0.06, 0.5)
  const a = lo - pad, b = hi + pad
  const at = (v: number) => ((v - a) / (b - a || 1)) * 100
  const lPct = at(line), pPct = at(proj)
  const from = Math.min(lPct, pPct), width = Math.abs(pPct - lPct)
  return (
    <View>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end' }}>
        <View>
          <Text style={c.k}>Book line</Text>
          <Text style={[c.v, { color: T.muted }]}>{fmtLine(line)}</Text>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Text style={c.k}>Baseline projects</Text>
          <Text style={[c.v, { color: tone, fontSize: 20 }]}>{fmt(proj)}</Text>
        </View>
      </View>
      <View style={{ height: 16, marginTop: 6, justifyContent: 'center' }}>
        <View style={c.track} />
        <View style={[c.span, { left: `${from}%`, width: `${width}%`, backgroundColor: tone }]} />
        <View style={[c.dot, { left: `${lPct}%`, backgroundColor: T.muted2 }]} />
        <View style={[c.dot, c.dotBig, { left: `${pPct}%`, backgroundColor: tone }]} />
      </View>
    </View>
  )
}

// ── CONFIDENCE ──────────────────────────────────────────────────────────────
export function Meter({ pct, tone, height = 6 }: { pct: number | null; tone: string; height?: number }) {
  const w = pct == null ? 0 : Math.max(0, Math.min(100, pct))
  return (
    <View style={[c.meter, { height, borderRadius: height / 2 }]}>
      <View style={{ width: `${w}%`, height, borderRadius: height / 2, backgroundColor: tone }} />
    </View>
  )
}

// ── HIT WINDOWS ─────────────────────────────────────────────────────────────
// How often this prop cleared, on the side Baseline leans, over the last 5,
// last 10 and the season.
// `season` = show the season cell. Its counts come from the server, tallied
// against the line the request carried — so it is only meaningful when that
// was a real book line, not a placeholder.
export function HitWindows({ hist, lean, line, gamesWord = 'matches', season = true }:
  { hist: Hist | null; lean: string; line: number | null; gamesWord?: string; season?: boolean }) {
  if (!hist || line == null) return null
  const vals = hist.games.map(g => g.value)
  const side = (arr: number[]) => {
    const n = arr.length
    if (!n) return null
    const hits = arr.filter(v => lean === 'UNDER' ? v < line : v > line).length
    return { pct: Math.round((hits / n) * 100), avg: arr.reduce((a, b) => a + b, 0) / n, n }
  }
  const s = hist.season
  const tot = s.over + s.under + s.push
  const seasonPct = season && tot ? Math.round(((lean === 'UNDER' ? s.under : s.over) / tot) * 100) : null
  const cells = [
    { k: 'Last 5', d: side(vals.slice(0, 5)) },
    { k: 'Last 10', d: side(vals) },
    { k: 'Season', d: seasonPct == null ? null : { pct: seasonPct, avg: hist.average, n: s.n } },
  ].filter(x => x.d) as { k: string; d: { pct: number; avg: number | null; n: number } }[]
  if (!cells.length) return null
  return (
    <View style={{ flexDirection: 'row', gap: 8 }}>
      {cells.map(({ k, d }) => {
        const tone = d.pct >= 70 ? T.green : d.pct >= 50 ? T.amber : T.red
        return (
          <View key={k} style={c.cell}>
            <Ring value={d.pct} size={62} stroke={5} tone={tone}>
              <Text style={[c.ringNum, { color: T.white }]}>{d.pct}<Text style={c.ringPct}>%</Text></Text>
            </Ring>
            <Text style={[c.k, { marginTop: 8 }]}>{k}</Text>
            <Text style={c.sub}>avg {fmt(d.avg)}{d.n ? ` · ${d.n} ${gamesWord}` : ''}</Text>
          </View>
        )
      })}
    </View>
  )
}

// ── GAME LOG ────────────────────────────────────────────────────────────────
// Every recent match as a bar, with the book line (dashed, labelled) and the
// player's average (dotted) drawn through them; green cleared the line on the
// side Baseline leans, red did not.
export function GameChart({ hist, line, lean, gamesWord = 'matches' }:
  { hist: Hist | null; line: number | null; lean: string; gamesWord?: string }) {
  const games = hist?.games || []
  if (!games.length || line == null) return null
  const series = [...games].reverse()           // oldest -> newest
  const avg = series.reduce((a, g) => a + g.value, 0) / series.length
  const top = Math.max(line, avg, ...series.map(g => g.value)) * 1.22 || 1
  const H = 132
  const at = (v: number) => Math.min(H - 2, Math.max(0, (v / top) * H))
  const hits = series.filter(g => (lean === 'UNDER' ? g.value < line : g.value > line)).length
  // "2026-10-04" prints as 10/04; anything else ("Wk 5") prints as given.
  const dateLabel = (d?: string) => (/^\d{4}-\d{2}-\d{2}/.test(d || '') ? d!.slice(5, 10).replace('-', '/') : (d || ''))
  return (
    <View>
      <View style={{ flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', marginBottom: 12 }}>
        <Text style={c.k}>Last {series.length} {gamesWord}</Text>
        <Text style={c.sub}>
          <Text style={{ color: hits / series.length >= 0.5 ? T.green : T.red, fontFamily: F.bodySemi }}>{hits}/{series.length}</Text>
          {' '}{lean === 'UNDER' ? 'under' : 'over'} {fmtLine(line)}
        </Text>
      </View>
      <View style={{ height: H, flexDirection: 'row', alignItems: 'flex-end', gap: 5 }}>
        {/* average — dotted, behind the bars */}
        <View pointerEvents="none" style={[c.avgRule, { bottom: at(avg) }]} />
        {series.map((g, i) => {
          const cleared = lean === 'UNDER' ? g.value < line : g.value > line
          const h = Math.max(6, at(g.value))
          const tone = cleared ? T.green : T.red
          return (
            <View key={i} style={{ flex: 1, alignItems: 'center', justifyContent: 'flex-end' }}>
              <Text style={[c.barVal, { color: tone }]}>{Number.isInteger(g.value) ? g.value : fmt(g.value)}</Text>
              <LinearGradient colors={[`${tone}F0`, `${tone}40`]} start={{ x: 0.5, y: 0 }} end={{ x: 0.5, y: 1 }}
                              style={{ width: '100%', height: h, borderTopLeftRadius: 6, borderTopRightRadius: 6,
                                       borderBottomLeftRadius: 2, borderBottomRightRadius: 2 }} />
            </View>
          )
        })}
        {/* the book line — dashed, on top, with its value in a pill */}
        <View pointerEvents="none" style={[c.lineRule, { bottom: at(line) }]} />
        <View pointerEvents="none" style={[c.linePill, { bottom: at(line) - 9 }]}>
          <Text style={c.linePillText}>{fmtLine(line)}</Text>
        </View>
      </View>
      <View style={{ flexDirection: 'row', gap: 5, marginTop: 6 }}>
        {series.map((g, i) => (
          <View key={i} style={{ flex: 1, alignItems: 'center' }}>
            <Text style={c.axis} numberOfLines={1}>{dateLabel(g.date)}</Text>
            <Text style={[c.axis, { color: '#555' }]} numberOfLines={1}>
              {(g.opponent || '').split(' ').slice(-1)[0].slice(0, 6)}
            </Text>
          </View>
        ))}
      </View>
      <View style={{ flexDirection: 'row', gap: 14, marginTop: 10 }}>
        <View style={c.legend}><View style={[c.legendDash, { borderColor: 'rgba(255,255,255,0.7)' }]} /><Text style={c.sub}>Book line</Text></View>
        <View style={c.legend}><View style={[c.legendDash, { borderColor: T.blue, borderStyle: 'dotted' }]} /><Text style={c.sub}>Average {fmt(avg)}</Text></View>
      </View>
    </View>
  )
}

// ── THE EVIDENCE, MADE TO COMPARE ───────────────────────────────────────────
// The website's 2026-10-23 layout (operator: "increase the appeal from these
// sections"), for Serve & return, the match context and the team ratings. A
// stat both sides carry is ONE row: the two values facing each other over a
// pair of bars growing out from the middle, the better side lit where
// "better" is unambiguous — everything else is drawn, never judged. A stat
// only one side carries is a tile under that side. A win probability is one
// split bar. WHAT is shown is the caller's; these only decide how it reads.
const DIM = 'rgba(150,170,255,0.16)', EVEN = 'rgba(255,255,255,0.42)'

// The card these sit in: the glass card with a lit hairline across the top
// and a lit mark before its title (1.3: in the section's own gradient — the
// model's green-cyan, or `accent`, e.g. violet for the market). `footer` is a
// credit or a legend.
export function Evidence({ title, footer, children, style, accent }:
  { title: string; footer?: string | null; children: ReactNode; style?: StyleProp<ViewStyle>; accent?: Grad }) {
  const a = accent || G.over
  return (
    <Card style={[{ marginTop: 12, overflow: 'hidden' }, style]}>
      <LinearGradient pointerEvents="none" colors={[`${a[0]}00`, `${a[0]}AA`, `${a[a.length - 1]}AA`, `${a[a.length - 1]}00`]}
                      start={{ x: 0, y: 0.5 }} end={{ x: 1, y: 0.5 }} style={c.evTop} />
      <View style={c.evHead}>
        <LinearGradient colors={[...a]} start={{ x: 0, y: 0 }} end={{ x: 0, y: 1 }} style={c.evMark} />
        <Text style={c.evTitle}>{title}</Text>
      </View>
      {children}
      {footer ? <Text style={c.evFoot}>{footer}</Text> : null}
    </Card>
  )
}

// A small chip: a serve profile, a rank, a court setting. Lit = green.
export function Tag({ children, lit }: { children: ReactNode; lit?: boolean }) {
  return (
    <View style={[c.tag, lit && c.tagOn]}>
      <Text style={[c.tagText, lit && { color: T.green }]} numberOfLines={1}>{children}</Text>
    </View>
  )
}

// One side of a duel. `raw` sizes the bar (a percentage draws against 100, a
// count against the larger of the two); `text` is what is read, so its
// precision is the caller's rule. `sub` prints under the value (a rank).
export type Duel = { text?: string | null; raw?: number | null; kind?: 'pct' | 'num' | 'text';
                     sub?: string; specialist?: boolean }

// `dir` 1 = higher is better, -1 = lower is better, 0 = neutral (never lit).
export function DuelRow({ label, a, b, dir = 0 }:
  { label: string; a?: Duel | null; b?: Duel | null; dir?: number }) {
  const av = typeof a?.raw === 'number' && Number.isFinite(a.raw) ? a.raw : null
  const bv = typeof b?.raw === 'number' && Number.isFinite(b.raw) ? b.raw : null
  const kind = a?.kind || b?.kind
  const max = Math.max(av ?? 0, bv ?? 0)
  const size = (v: number | null) =>
    Math.max(0, Math.min(100, v == null ? 0 : kind === 'pct' ? v : max > 0 ? (v / max) * 100 : 0))
  const win: 'a' | 'b' | null = dir !== 0 && av != null && bv != null && av !== bv
    ? ((av - bv) * dir > 0 ? 'a' : 'b') : null
  // The better side's bar in the OVER sweep; the other grey; neutral rows even.
  const fill = (sd: 'a' | 'b', v: number | null) => {
    const width = `${size(v)}%` as const
    if (win === sd) {
      return <LinearGradient colors={sd === 'a' ? [G.over[1], G.over[0]] : [...G.over]} start={{ x: 0, y: 0.5 }}
                             end={{ x: 1, y: 0.5 }} style={[c.duelFill, { width }]} />
    }
    return <View style={[c.duelFill, { width, backgroundColor: win ? DIM : EVEN }]} />
  }
  const val = (r: Duel | null | undefined, sd: 'a' | 'b') => (
    <View style={{ flex: 1, minWidth: 0, alignItems: sd === 'b' ? 'flex-end' : 'flex-start' }}>
      <Text style={[c.duelV, { color: win === sd ? T.green : win ? T.muted : T.white }]} numberOfLines={1}>
        {r?.text ?? '—'}
      </Text>
      {r?.specialist ? <Text style={c.special}>{'\u{1F3AF}'} Specialist</Text> : null}
      {r?.sub ? <Text style={c.duelSub}>{r.sub}</Text> : null}
    </View>
  )
  return (
    <View style={c.duel}>
      <View style={c.duelHead}>
        {val(a, 'a')}
        <Text style={c.duelK} numberOfLines={2}>{label}</Text>
        {val(b, 'b')}
      </View>
      {av != null || bv != null ? (
        <View style={{ flexDirection: 'row', gap: 4, marginTop: 6 }}>
          {/* the left bar grows out from the middle toward its own side */}
          <View style={[c.duelTrack, { alignItems: 'flex-end' }]}>{fill('a', av)}</View>
          <View style={c.duelTrack}>{fill('b', bv)}</View>
        </View>
      ) : null}
    </View>
  )
}

// A stat only one side carries. `accent` = one of the projections themselves.
export function MiniTile({ label, text, accent, style }:
  { label: string; text: string; accent?: boolean; style?: StyleProp<ViewStyle> }) {
  return (
    <View style={[c.mini, accent && c.miniOn, style]}>
      <Text style={c.miniK} numberOfLines={2}>{label}</Text>
      <Text style={[c.miniV, accent && { color: T.green }]} numberOfLines={1}
            adjustsFontSizeToFit minimumFontScale={0.7}>{text}</Text>
    </View>
  )
}

// A win probability as one bar: the left side's share from the left, the
// right side's the rest, the favourite lit. `p` is 0–100.
export function SplitBar({ label, p }: { label: string; p: number | null | undefined }) {
  const has = typeof p === 'number' && Number.isFinite(p)
  const pv = has ? Math.max(0, Math.min(100, p as number)) : 0
  const favP = has && pv >= 100 - pv
  const text = (v: number) => (has ? `${v.toFixed(0)}%` : '—')
  // The favourite in violet → blue: these are the market's and the ratings'
  // numbers, kept apart from the model's green (1.3).
  const lit = (flex: number) => (
    <LinearGradient colors={[...G.violet]} start={{ x: 0, y: 0.5 }} end={{ x: 1, y: 0.5 }} style={{ flex }} />
  )
  const grey = (flex: number) => <View style={{ flex, backgroundColor: 'rgba(150,170,255,0.14)' }} />
  return (
    <View style={c.duel}>
      <View style={[c.duelHead, { alignItems: 'baseline' }]}>
        <Text style={[c.splitV, { flex: 1, color: !has ? T.white : favP ? T.violetHi : T.muted }]}>{text(pv)}</Text>
        <Text style={c.duelK} numberOfLines={2}>{label}</Text>
        <Text style={[c.splitV, { flex: 1, textAlign: 'right', color: !has ? T.white : favP ? T.muted : T.violetHi }]}>
          {text(100 - pv)}
        </Text>
      </View>
      {has ? (
        <View style={c.splitTrack}>
          {favP ? lit(pv) : grey(pv)}
          <View style={c.splitGap} />
          {favP ? grey(100 - pv) : lit(100 - pv)}
        </View>
      ) : null}
    </View>
  )
}

// The two sides across the top of a card: face (or abbreviation), name, chips;
// the right side mirrored so its numbers sit under it.
// THE TAGS ARE ONE LINE OF TEXT (1.3): three chips stacked three rows deep
// under each name was most of the height of the card they headed.
export type VsSide = { name: string; avatar: ReactNode; sub?: string | null; tags?: string[] }
export function VsHead({ left, right }: { left: VsSide; right: VsSide }) {
  const side = (x: VsSide, mirror: boolean) => (
    <View style={{ flex: 1, minWidth: 0, alignItems: mirror ? 'flex-end' : 'flex-start' }}>
      <View style={{ flexDirection: mirror ? 'row-reverse' : 'row', alignItems: 'center', gap: 8, maxWidth: '100%' }}>
        {x.avatar}
        <View style={{ flexShrink: 1, minWidth: 0 }}>
          <Text style={[c.vsName, mirror && { textAlign: 'right' }]} numberOfLines={2}>{x.name}</Text>
          {x.sub ? <Text style={[c.vsSub, mirror && { textAlign: 'right' }]} numberOfLines={1}>{x.sub}</Text> : null}
        </View>
      </View>
      {x.tags?.length ? (
        <Text style={[c.tagLine, mirror && { textAlign: 'right' }]} numberOfLines={2}>{x.tags.join(' · ')}</Text>
      ) : null}
    </View>
  )
  return (
    <View style={c.vsRow}>
      {side(left, false)}
      <View style={c.vsDot}><Text style={c.vsDotText}>VS</Text></View>
      {side(right, true)}
    </View>
  )
}

// The headline of a probability verdict — a spread's cover chance, a match's
// or a game's win chance: what is asked, the chance as the big number with
// its badge, the working under it, and the same chance as a ring.
export function BigVerdict({ label, value, badge, tone, ring, sub }:
  { label: string; value: number | null | undefined; badge: string; tone: string; ring: string; sub?: ReactNode }) {
  const has = typeof value === 'number' && Number.isFinite(value)
  const v = has ? Math.round(value as number) : null
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 14, marginTop: T.s4 }}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={pb.k}>{label}</Text>
        <BigLine value={v != null ? `${v}%` : '—'} badge={badge} tone={tone} />
        {sub ? <Text style={pb.under}>{sub}</Text> : null}
      </View>
      {v != null ? (
        <Ring value={v} size={86} stroke={7} tone={tone}>
          <Text style={c.ringBig}>{v}</Text>
          <Text style={c.ringCap}>{ring}</Text>
        </Ring>
      ) : null}
    </View>
  )
}

// A row of labelled figures, optionally with a small bar under each.
export function Figures({ cells }: { cells: ([string, string, string?, (number | null)?] | null)[] }) {
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: T.s2 }}>
      {cells.filter(Boolean).map(cell => {
        const [k, v, tone, bar] = cell!
        return (
          <View key={k} style={{ minWidth: '45%', flex: 1 }}>
            <Text style={c.k}>{k}</Text>
            <Text style={[c.big, { color: tone || T.white, fontSize: 19 }]}>{v}</Text>
            {typeof bar === 'number' ? <View style={{ marginTop: 5 }}><Meter pct={bar} tone={tone || T.white} height={3} /></View> : null}
          </View>
        )
      })}
    </View>
  )
}

export function Divider({ children }: { children?: ReactNode }) {
  return <View style={c.divider}>{children}</View>
}

const c = StyleSheet.create({
  k: { fontFamily: F.condBold, fontSize: 10, letterSpacing: 1.1, textTransform: 'uppercase', color: T.muted2 },
  v: { fontFamily: F.condHeavy, fontSize: 17, color: T.white, marginTop: 1 },
  big: { fontFamily: F.condHeavy, fontSize: 21, lineHeight: 25, marginTop: 2 },
  sub: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, marginTop: 1 },
  track: { position: 'absolute', left: 0, right: 0, height: 4, borderRadius: 2,
           backgroundColor: 'rgba(255,255,255,0.08)' },
  span: { position: 'absolute', height: 4, borderRadius: 2, opacity: 0.85 },
  dot: { position: 'absolute', width: 9, height: 9, borderRadius: 5, marginLeft: -4.5,
         borderWidth: 2, borderColor: T.ground },
  dotBig: { width: 13, height: 13, borderRadius: 7, marginLeft: -6.5 },
  meter: { backgroundColor: 'rgba(255,255,255,0.08)', overflow: 'hidden' },
  cell: { flex: 1, paddingVertical: 12, paddingHorizontal: 6, borderRadius: T.r2, borderWidth: 1,
          borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.025)', alignItems: 'center' },
  ringNum: { fontFamily: F.condHeavy, fontSize: 19 },
  ringPct: { fontFamily: F.condBold, fontSize: 11, color: T.muted },
  lineRule: { position: 'absolute', left: 0, right: 0, borderTopWidth: 1.5, borderStyle: 'dashed',
              borderColor: 'rgba(255,255,255,0.7)', zIndex: 2 },
  avgRule: { position: 'absolute', left: 0, right: 0, borderTopWidth: 1.5, borderStyle: 'dotted',
             borderColor: `${T.blue}AA`, zIndex: 1 },
  linePill: { position: 'absolute', right: -2, zIndex: 3, paddingHorizontal: 6, paddingVertical: 2,
              borderRadius: 6, backgroundColor: '#f2f2f2' },
  linePillText: { fontFamily: F.condHeavy, fontSize: 11, color: '#0a0a0a' },
  legend: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  legendDash: { width: 16, borderTopWidth: 1.5, borderStyle: 'dashed' },
  barVal: { fontFamily: F.condBold, fontSize: 10.5, marginBottom: 3 },
  axis: { fontFamily: F.body, fontSize: 8.5, color: T.muted2 },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: T.glassLine, marginVertical: T.s3 },
  // ── the comparison pieces
  evTop: { position: 'absolute', top: 0, left: 0, right: 0, height: 2 },
  evHead: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 10 },
  evMark: { width: 3, height: 13, borderRadius: 2 },
  evTitle: { fontFamily: F.condBlack, fontSize: 12, letterSpacing: 1.4, textTransform: 'uppercase', color: T.white },
  evFoot: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, marginTop: 12, lineHeight: 15 },
  tag: { flexShrink: 1, maxWidth: '100%', paddingHorizontal: 8, paddingVertical: 3, borderRadius: 999,
         borderWidth: 1, borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.04)' },
  tagOn: { borderColor: `${T.green}59`, backgroundColor: `${T.green}14` },
  tagText: { fontFamily: F.bodySemi, fontSize: 10.5, lineHeight: 14, color: T.muted },
  tagRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 4, marginTop: 6 },
  tagLine: { fontFamily: F.bodyMed, fontSize: 10.5, lineHeight: 14, color: T.muted, marginTop: 5 },
  duel: { paddingTop: 7, paddingBottom: 8, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  duelHead: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  duelK: { maxWidth: '46%', fontFamily: F.condBold, fontSize: 10, letterSpacing: 1, lineHeight: 12,
           textTransform: 'uppercase', color: T.muted2, textAlign: 'center' },
  duelV: { fontFamily: F.condHeavy, fontSize: 17, lineHeight: 20, fontVariant: ['tabular-nums'] },
  duelSub: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 1, textTransform: 'uppercase',
             color: T.muted2, marginTop: 2 },
  special: { fontFamily: F.condBold, fontSize: 9, letterSpacing: 1, textTransform: 'uppercase',
             color: T.amber, marginTop: 2 },
  duelTrack: { flex: 1, height: 4, borderRadius: 2, backgroundColor: 'rgba(150,170,255,0.08)', overflow: 'hidden' },
  duelFill: { height: 4, borderRadius: 2 },
  mini: { paddingHorizontal: 10, paddingTop: 8, paddingBottom: 9, borderRadius: 12, borderWidth: 1,
          borderColor: T.glassLine, backgroundColor: T.glass },
  miniOn: { borderColor: `${T.cyan}66`, backgroundColor: `${T.cyan}12` },
  miniK: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 1.1, lineHeight: 12, textTransform: 'uppercase',
           color: T.muted2 },
  miniV: { fontFamily: F.condHeavy, fontSize: 19, lineHeight: 22, color: T.white, marginTop: 3,
           fontVariant: ['tabular-nums'] },
  splitV: { fontFamily: F.condHeavy, fontSize: 24, lineHeight: 26, fontVariant: ['tabular-nums'] },
  splitTrack: { flexDirection: 'row', height: 8, borderRadius: 4, overflow: 'hidden', marginTop: 7 },
  splitGap: { width: 3, backgroundColor: T.ground },
  vsRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, marginBottom: 10 },
  vsName: { fontFamily: F.condBlack, fontSize: 15, lineHeight: 17, color: T.white },
  vsSub: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, marginTop: 1 },
  vsDot: { width: 30, height: 30, borderRadius: 15, marginTop: 3, alignItems: 'center', justifyContent: 'center',
           borderWidth: 1, borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.03)' },
  vsDotText: { fontFamily: F.condBlack, fontSize: 11, letterSpacing: 1, color: T.muted2 },
  ringBig: { fontFamily: F.condHeavy, fontSize: 24, lineHeight: 26, color: T.white },
  ringCap: { fontFamily: F.condBold, fontSize: 9, letterSpacing: 1, textTransform: 'uppercase', color: T.muted2 },
})
