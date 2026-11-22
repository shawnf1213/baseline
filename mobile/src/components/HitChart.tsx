// THE HIT CHART — every recent game as a bar against the line, the heart of
// the prop page (website revamp, 2026-10-21; a port of HitChart.jsx). Green
// cleared the line, red fell short, grey landed on it; the count under the
// chart says the same in numbers, so colour is never the only signal.
//
// THE TWO LINES MUST READ AT A GLANCE (operator, 2026-10-21: "the proj line
// and prop line need to be more visible and decipherable"). The book's line is
// solid white, ours is dashed in its lean colour; both sit over the bars on a
// dark edge, each named in a pill in the right-hand gutter (pushed apart when
// the two are close, so they never overlap), and the legend above says which
// is which. The scale stops just above the tallest bar instead of at the next
// power of ten, so the lines and bars have the height to read.
//
// ON A PHONE THE SLOTS GET NARROW FAST — a season is forty bars in about 240pt.
// The value over each bar shows only while its slot can hold it, and the two
// labels under the bars thin out to every second, third… bar (the newest is
// always labelled). Touching the chart picks the bar under the finger — drag
// to scrub — and shows that game; a touch beside the bars clears it.
import { useEffect, useMemo, useRef, useState } from 'react'
import { GestureResponderEvent, LayoutChangeEvent, StyleSheet, Text, View } from 'react-native'
import Svg, { Defs, G, Line, LinearGradient, Path, Rect, Stop, Text as SvgText } from 'react-native-svg'
import { F, G as GR, T } from '@/theme'
import { fmtLine } from '@/lib/picks'
import type { PropGame } from '@/lib/propdata'

// 1.3: the bars carry the lean gradients (over: green → cyan, under: rose →
// orange) and the plot is a little shorter, so the detail chart and the
// projection card above it read as one family.
let chartSeq = 0
const H = 224
const PAD = { l: 28, r: 62, t: 14, b: 38 }
const PILL_W = 56
const PILL_H = 20
const AXIS = 9           // the labels under the bars, condensed
const LABEL_SLOT = 22     // the narrowest slot a bar's two labels fit under ("10/21")
const VALUE_SLOT = 15     // … and its value over it
const CH = 4.5            // about one character of the axis face
const TIP_W = 168

function niceStep(raw: number) {
  if (!(raw > 0)) return 1
  const p = Math.pow(10, Math.floor(Math.log10(raw)))
  const f = raw / p
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p
}

// The second label cut to the room it has: "vs PHI", then "PHI" ("@PHI"),
// then as many letters as fit.
function fitSub(text: string, room: number) {
  if (text.length * CH <= room) return text
  const bare = text.replace(/^vs\s+/, '').replace(/^@\s+/, '@')
  if (bare.length * CH <= room) return bare
  return bare.slice(0, Math.max(2, Math.floor(room / CH)))
}

const valueText = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1))

type Props = {
  games: PropGame[]          // oldest → newest
  line: number | null
  proj: number | null
  projTone: string
  bookName: string
}

export function HitChart({ games, line, proj, projTone, bookName }: Props) {
  const [w, setW] = useState(0)
  const [hover, setHover] = useState<number | null>(null)
  const [ids] = useState(() => { const n = ++chartSeq; return { o: `hco${n}`, u: `hcu${n}` } })
  const sig = games.map(x => `${x.label}:${x.value}`).join(',')
  useEffect(() => { setHover(null) }, [sig, line])
  // Where the plot sits on the page, so a finger's x maps to a bar whichever
  // native view (the svg, a shape in it, the frame) took the touch.
  const box = useRef<View>(null)
  const pageLeft = useRef<number | null>(null)

  const g = useMemo(() => {
    const top = Math.max(1, ...games.map(x => x.value), line ?? 0, proj ?? 0)
    const step = niceStep(top / 4)
    const ymax = Math.ceil((top * 1.06) / step) * step
    const n = Math.max(1, games.length)
    const slot = Math.max(40, w - PAD.l - PAD.r) / n
    const bw = Math.max(2, Math.min(40, slot - Math.max(2, slot * 0.2)))
    const y = (v: number) => PAD.t + (1 - v / ymax) * (H - PAD.t - PAD.b)
    const ticks: number[] = []
    for (let t = 0; t <= ymax + 1e-9; t += step) ticks.push(Math.round(t * 100) / 100)
    return { slot, bw, y, ticks, n, every: Math.max(1, Math.ceil(LABEL_SLOT / slot)) }
  }, [games, line, proj, w])

  // The two pills, nudged apart when their lines are close and kept inside
  // the plot.
  const pills = useMemo(() => {
    const out: { k: 'line' | 'proj'; v: number; y: number; py: number }[] = []
    if (line != null) out.push({ k: 'line', v: line, y: g.y(line), py: g.y(line) })
    if (proj != null) out.push({ k: 'proj', v: proj, y: g.y(proj), py: g.y(proj) })
    const lo = PILL_H / 2, hi = H - PAD.b - PILL_H / 2, need = PILL_H + 4
    out.forEach(p => { p.py = Math.max(lo, Math.min(hi, p.py)) })
    if (out.length === 2) {
      const [a, b] = out[0].py <= out[1].py ? [out[0], out[1]] : [out[1], out[0]]
      const gap = b.py - a.py
      if (gap < need) {
        const push = (need - gap) / 2
        a.py -= push; b.py += push
        if (a.py < lo) { a.py = lo; b.py = lo + need }
        if (b.py > hi) { b.py = hi; a.py = hi - need }
      }
    }
    return out
  }, [line, proj, g])

  if (!games.length) {
    return <View style={s.empty}><Text style={s.emptyText}>No games to chart yet.</Text></View>
  }

  const base = g.y(0)
  const right = w - PAD.r
  const hv = hover != null && hover < games.length ? games[hover] : null
  const over = line != null ? games.filter(x => x.value > line).length : null
  const pickAt = (x: number) => {
    const i = Math.floor((x - PAD.l) / g.slot)
    setHover(x >= PAD.l && i >= 0 && i < games.length ? i : null)
  }
  const xOf = (e: GestureResponderEvent) =>
    pageLeft.current != null ? e.nativeEvent.pageX - pageLeft.current : e.nativeEvent.locationX
  const onGrant = (e: GestureResponderEvent) => {
    pickAt(xOf(e))
    box.current?.measure((_x, _y, _w, _h, px) => { if (Number.isFinite(px)) pageLeft.current = px })
  }
  const tipLeft = hover != null
    ? Math.max(2, Math.min(w - TIP_W - 2, PAD.l + g.slot * hover + g.slot / 2 - TIP_W / 2)) : 0

  return (
    <View accessible accessibilityLabel={`Last ${games.length} games against the line ${fmtLine(line)}: ${over ?? '—'} over.`}>
      <View style={s.legend}>
        {line != null ? (
          <View style={s.legItem}>
            <Svg width={18} height={4}><Line x1={0} x2={18} y1={2} y2={2} stroke="#ffffff" strokeWidth={2} /></Svg>
            <Text style={s.legText}>{/line$/i.test(bookName) ? bookName : `${bookName} line`} <Text style={s.legNum}>{fmtLine(line)}</Text></Text>
          </View>
        ) : null}
        {proj != null ? (
          <View style={s.legItem}>
            <Svg width={18} height={4}>
              <Line x1={0} x2={18} y1={2} y2={2} stroke={projTone} strokeWidth={2} strokeDasharray="5 3" />
            </Svg>
            <Text style={s.legText}>Baseline projection <Text style={[s.legNum, { color: projTone }]}>{proj.toFixed(1)}</Text></Text>
          </View>
        ) : null}
      </View>

      <View ref={box} style={{ height: H }}
            onLayout={(e: LayoutChangeEvent) => {
              setW(Math.round(e.nativeEvent.layout.width))
              box.current?.measure((_x, _y, _w, _h, px) => { if (Number.isFinite(px)) pageLeft.current = px })
            }}
            onStartShouldSetResponder={() => true}
            onResponderGrant={onGrant}
            onResponderMove={(e: GestureResponderEvent) => pickAt(xOf(e))}
            onResponderTerminationRequest={() => true}>
        {w > 0 ? (
          <Svg width={w} height={H}>
            <Defs>
              <LinearGradient id={ids.o} x1="0" y1="0" x2="0" y2="1">
                <Stop offset="0" stopColor={GR.over[1]} />
                <Stop offset="1" stopColor={GR.over[0]} stopOpacity={0.8} />
              </LinearGradient>
              <LinearGradient id={ids.u} x1="0" y1="0" x2="0" y2="1">
                <Stop offset="0" stopColor={GR.under[1]} />
                <Stop offset="1" stopColor={GR.under[0]} stopOpacity={0.8} />
              </LinearGradient>
            </Defs>
            {g.ticks.map(t => (
              <G key={t}>
                <Line x1={PAD.l} x2={right} y1={g.y(t)} y2={g.y(t)} stroke="rgba(150,170,255,0.08)" strokeWidth={1} />
                <SvgText x={PAD.l - 5} y={g.y(t) + 3.5} textAnchor="end" fontSize={9.5} fontFamily={F.cond}
                         fill={T.muted2}>{Number.isInteger(t) ? String(t) : t.toFixed(1)}</SvgText>
              </G>
            ))}

            {games.map((x, i) => {
              const v = x.value
              const cx = PAD.l + g.slot * i + g.slot / 2
              const top = g.y(Math.max(0, v))
              const h = Math.max(0, base - top)
              const c = line == null ? T.muted : v > line ? `url(#${ids.o})` : v < line ? `url(#${ids.u})` : T.muted2
              const r = Math.min(4, g.bw / 2, h)
              const xl = cx - g.bw / 2
              const d = h > 0
                ? `M${xl},${base} V${top + r} Q${xl},${top} ${xl + r},${top} H${xl + g.bw - r} Q${xl + g.bw},${top} ${xl + g.bw},${top + r} V${base} Z`
                : ''
              const inside = h > 18
              const labelled = (g.n - 1 - i) % g.every === 0
              return (
                <G key={i}>
                  {d ? <Path d={d} fill={c} opacity={hover == null || hover === i ? 0.92 : 0.4} /> : null}
                  {g.slot >= VALUE_SLOT ? (
                    <SvgText x={cx} y={inside ? top + 13 : top - 4} textAnchor="middle" fontSize={11}
                             fontFamily={F.condHeavy} fill={inside ? '#04120a' : T.white}>{valueText(v)}</SvgText>
                  ) : null}
                  {labelled ? (
                    <>
                      <SvgText x={cx} y={H - PAD.b + 15} textAnchor="middle" fontSize={AXIS} fontFamily={F.cond}
                               fill={T.muted2}>{x.label}</SvgText>
                      <SvgText x={cx} y={H - PAD.b + 28} textAnchor="middle" fontSize={AXIS} fontFamily={F.cond}
                               fill={T.muted}>{fitSub(x.sub, g.slot * g.every - 2)}</SvgText>
                    </>
                  ) : null}
                </G>
              )
            })}

            {/* The lines, over the bars, each on a dark edge so it reads across
                green, red and the background alike. */}
            {line != null ? (
              <G>
                <Line x1={PAD.l} x2={right} y1={g.y(line)} y2={g.y(line)} stroke="rgba(0,0,0,0.75)" strokeWidth={5} />
                <Line x1={PAD.l} x2={right} y1={g.y(line)} y2={g.y(line)} stroke="#ffffff" strokeWidth={2} />
              </G>
            ) : null}
            {proj != null ? (
              <G>
                <Line x1={PAD.l} x2={right} y1={g.y(proj)} y2={g.y(proj)} stroke="rgba(0,0,0,0.75)" strokeWidth={5} />
                <Line x1={PAD.l} x2={right} y1={g.y(proj)} y2={g.y(proj)} stroke={projTone} strokeWidth={2.5}
                      strokeDasharray="7 4" />
              </G>
            ) : null}

            {/* The pills in the gutter, joined to their line by a short tick. */}
            {pills.map(p => {
              const tone = p.k === 'line' ? '#ffffff' : projTone
              const x = right + 4
              return (
                <G key={p.k}>
                  <Line x1={right} x2={x} y1={p.y} y2={p.py} stroke={tone} strokeWidth={1.5} />
                  <Rect x={x} y={p.py - PILL_H / 2} width={PILL_W} height={PILL_H} rx={6}
                        fill={T.card} stroke={tone} strokeWidth={1.5} />
                  <SvgText x={x + PILL_W / 2} y={p.py + 3.8} textAnchor="middle" fontSize={11}
                           fontFamily={F.condHeavy} fill={tone}>
                    {p.k === 'line' ? `Line ${fmtLine(p.v)}` : `Proj ${p.v.toFixed(1)}`}
                  </SvgText>
                </G>
              )
            })}
          </Svg>
        ) : null}

        {hv && w > 0 ? (
          <View pointerEvents="none" style={[s.tip, { left: tipLeft }]}>
            <Text style={s.tipV}>{valueText(hv.value)}</Text>
            <Text style={s.tipT} numberOfLines={2}>{[hv.date, hv.matchup, hv.wl].filter(Boolean).join(' · ')}</Text>
            {hv.min != null ? <Text style={s.tipS}>{Math.round(hv.min)} minutes</Text> : null}
          </View>
        ) : null}
      </View>
    </View>
  )
}

const s = StyleSheet.create({
  empty: { paddingVertical: 40, alignItems: 'center' },
  emptyText: { fontFamily: F.body, fontSize: 13, color: T.muted2 },
  legend: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 4, marginBottom: 6 },
  legItem: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  legText: { fontFamily: F.body, fontSize: 12, color: T.white },
  legNum: { fontFamily: F.bodySemi, color: T.white },
  tip: { position: 'absolute', top: 2, width: TIP_W, paddingHorizontal: 10, paddingVertical: 7, borderRadius: 9,
         backgroundColor: 'rgba(11,16,25,0.97)', borderWidth: 1, borderColor: T.glassLineHi },
  tipV: { fontFamily: F.condHeavy, fontSize: 16, color: T.white },
  tipT: { fontFamily: F.body, fontSize: 11.5, color: T.muted, marginTop: 1 },
  tipS: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, marginTop: 1 },
})
