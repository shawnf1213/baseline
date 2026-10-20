import { useEffect, useMemo, useRef, useState } from 'react'
import { T } from './theme'
import { signed, shortDate } from './plFormat'

// ── THE CURVE ────────────────────────────────────────────────────────────────
// Cumulative P/L after each settled entry, in the order the games were played.
// ONE SERIES, so no legend: the card's title names it. The x-axis is the
// entry, not the clock, because a night of five entries would otherwise stack
// on one pixel.
//
// The line takes the overall result's colour, green when up and red when
// down. It is never the only signal: the hero figure above carries the sign
// and an Up or Down label, and every label here is in text ink.
//
// Hover, touch or the arrow keys pick an entry. The tooltip leads with the
// running total, then says which entry moved it. The entry list below the
// chart is its table.
const H = 196
const PAD = { l: 50, r: 70, t: 14, b: 26 }

function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw)))
  const f = raw / p
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p
}
function ticksFor(lo, hi) {
  const step = niceStep((hi - lo) / 3 || 1)
  const out = []
  for (let v = Math.floor(lo / step) * step; v <= hi + step * 1e-6; v += step) {
    out.push(Math.round(v * 100) / 100)
  }
  if (out[out.length - 1] < hi) out.push(out[out.length - 1] + step)
  return out
}

const srOnly = { position: 'absolute', width: 1, height: 1, overflow: 'hidden',
                 clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap' }

export default function PLChart({ series, describe }) {
  const wrap = useRef(null)
  const svg = useRef(null)
  const [w, setW] = useState(560)
  const [active, setActive] = useState(null)
  const [focused, setFocused] = useState(false)

  useEffect(() => {
    const el = wrap.current
    if (!el) return
    setW(Math.max(260, Math.round(el.getBoundingClientRect().width)))
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) =>
      setW(Math.max(260, Math.round(e.contentRect.width))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Point 0 is the start: nothing staked, nothing won.
  const pts = useMemo(() => [{ net: 0, entry: null }, ...series], [series])
  const n = pts.length - 1
  const g = useMemo(() => {
    const vals = pts.map(p => p.net)
    let lo = Math.min(0, ...vals)
    let hi = Math.max(0, ...vals)
    if (hi - lo < 0.01) { lo -= 1; hi += 1 }
    const ticks = ticksFor(lo, hi)
    lo = Math.min(lo, ticks[0])
    hi = Math.max(hi, ticks[ticks.length - 1])
    const iw = w - PAD.l - PAD.r
    const x = (i) => PAD.l + (n ? i / n : 1) * iw
    const y = (v) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b)
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.net).toFixed(1)}`).join('')
    const area = `${line}L${x(n).toFixed(1)},${y(0).toFixed(1)}L${x(0).toFixed(1)},${y(0).toFixed(1)}Z`
    return { x, y, ticks, line, area }
  }, [pts, n, w])

  const last = pts[n]
  const tone = last.net >= 0 ? T.green : T.red

  const pick = (clientX) => {
    const r = svg.current?.getBoundingClientRect()
    if (!r || !n) return
    const px = ((clientX - r.left) / r.width) * w
    const i = Math.round(((px - PAD.l) / (w - PAD.l - PAD.r)) * n)
    setActive(Math.max(1, Math.min(n, i)))
  }
  const onKey = (e) => {
    if (!n) return
    const cur = active ?? n
    const next = e.key === 'ArrowLeft' ? cur - 1 : e.key === 'ArrowRight' ? cur + 1
      : e.key === 'Home' ? 1 : e.key === 'End' ? n : null
    if (next == null) { if (e.key === 'Escape') setActive(null); return }
    e.preventDefault()
    setActive(Math.max(1, Math.min(n, next)))
  }

  const a = active != null ? pts[active] : null
  const tipW = 196
  const tipLeft = a ? Math.max(4, Math.min(w - tipW - 4, g.x(active) - tipW / 2)) : 0
  const tipText = a ? `${signed(a.net)} after ${active} entr${active === 1 ? 'y' : 'ies'}. ${describe?.(a.entry) || ''}` : ''

  return (
    <div ref={wrap}
         tabIndex={0}
         role="group"
         aria-roledescription="chart"
         aria-label={`Cumulative profit and loss over ${n} settled entr${n === 1 ? 'y' : 'ies'}, now ${signed(last.net)}. Use the arrow keys to step through entries.`}
         onKeyDown={onKey}
         onFocus={() => { setFocused(true); setActive(a => a ?? n) }}
         onBlur={() => { setFocused(false); setActive(null) }}
         style={{ position: 'relative', outline: 'none', borderRadius: 10,
                  boxShadow: focused ? `0 0 0 2px ${T.green}66` : 'none' }}>
      <svg ref={svg} width={w} height={H} style={{ display: 'block', touchAction: 'pan-y' }}
           onPointerMove={(e) => pick(e.clientX)}
           onPointerDown={(e) => pick(e.clientX)}
           onPointerLeave={() => { if (!focused) setActive(null) }}
           aria-hidden="true">
        {/* Recessive grid: hairlines, with the zero line a step stronger
            because it is the one the reader measures against. */}
        {g.ticks.map(t => (
          <g key={t}>
            <line x1={PAD.l} x2={w - PAD.r} y1={g.y(t)} y2={g.y(t)}
                  stroke={t === 0 ? 'rgba(255,255,255,0.30)' : 'rgba(255,255,255,0.07)'}
                  strokeWidth="1" shapeRendering="crispEdges" />
            <text x={PAD.l - 8} y={g.y(t) + 4} textAnchor="end" fontSize="11"
                  fill={T.muted2} style={{ fontVariantNumeric: 'tabular-nums' }}>
              {signed(t, true).replace('.00', '')}
            </text>
          </g>
        ))}

        <path d={g.area} fill={tone} opacity="0.09" />
        <path d={g.line} fill="none" stroke={tone} strokeWidth="2"
              strokeLinejoin="round" strokeLinecap="round" />

        {a && (
          <line x1={g.x(active)} x2={g.x(active)} y1={PAD.t} y2={H - PAD.b}
                stroke="rgba(255,255,255,0.28)" strokeWidth="1" shapeRendering="crispEdges" />
        )}

        {/* The end, ringed in the card's colour so it sits on the line rather
            than in it, and its value said in ink. */}
        <circle cx={g.x(n)} cy={g.y(last.net)} r="4.5" fill={tone}
                stroke={T.card} strokeWidth="2" />
        <text x={g.x(n) + 10} y={g.y(last.net) + 4} fontSize="12" fontWeight="800"
              fill={T.white} style={{ fontVariantNumeric: 'tabular-nums' }}>
          {signed(last.net, true)}
        </text>

        {a && (
          <circle cx={g.x(active)} cy={g.y(a.net)} r="4.5" fill={tone}
                  stroke={T.card} strokeWidth="2" />
        )}

        {n > 0 && pts[1].entry && (
          <text x={g.x(1)} y={H - 7} fontSize="11" fill={T.muted2}
                textAnchor={n === 1 ? 'end' : 'start'}>{shortDate(pts[1].entry.played_at)}</text>
        )}
        {n > 1 && last.entry && (
          <text x={g.x(n)} y={H - 7} fontSize="11" fill={T.muted2}
                textAnchor="end">{shortDate(last.entry.played_at)}</text>
        )}
      </svg>

      {a && (
        <div style={{
          position: 'absolute', top: 2, left: tipLeft, width: tipW, pointerEvents: 'none',
          padding: '8px 10px', borderRadius: 10, background: 'rgba(13,13,13,0.96)',
          border: `1px solid ${T.glassLineHi}`, boxShadow: '0 8px 22px rgba(0,0,0,0.5)',
        }}>
          <div style={{ color: T.white, fontSize: 16, fontWeight: 800,
                        fontVariantNumeric: 'tabular-nums' }}>{signed(a.net)}</div>
          <div style={{ color: T.muted2, fontSize: 11, marginTop: 1 }}>
            after {active} entr{active === 1 ? 'y' : 'ies'}
            {a.entry?.played_at ? ` · ${shortDate(a.entry.played_at)}` : ''}
          </div>
          {describe && a.entry && (
            <div style={{ color: T.muted, fontSize: 11.5, marginTop: 4, lineHeight: 1.35 }}>
              {describe(a.entry)}</div>
          )}
        </div>
      )}
      <div aria-live="polite" style={srOnly}>{tipText}</div>
    </div>
  )
}
