import { useEffect, useMemo, useRef, useState } from 'react'
import { T } from './theme'

// ── THE HIT CHART ────────────────────────────────────────────────────────────
// Every recent game as a bar against the line — the heart of an analysis page
// (website revamp, 2026-10-21). Green cleared the line, red fell short, grey
// landed on it; the count under the chart says the same in words, so colour
// is never the only signal.
//
// THE TWO LINES MUST READ AT A GLANCE (operator, 2026-10-21: "the proj line
// and prop line need to be more visible and decipherable"). The book's line is
// solid white, ours is dashed in its lean colour; both sit on top of the bars
// with a dark edge, each is named in a pill in the right-hand gutter (pushed
// apart when the two are close, so they never overlap), and the legend above
// says which is which. The scale stops just above the tallest bar instead of
// at the next power of ten, so the lines and bars have the height to read.
const H = 250
const PAD = { l: 30, r: 70, t: 14, b: 40 }
const PILL_H = 20

function niceStep(raw) {
  if (!(raw > 0)) return 1
  const p = Math.pow(10, Math.floor(Math.log10(raw)))
  const f = raw / p
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p
}

// The second label under a bar, cut to what the bar's slot can hold (about
// 6px a character at 10px) so neighbours never run together on a phone.
function fit(text, slot) {
  const t = String(text || '')
  const max = Math.max(2, Math.floor((slot - 4) / 6))
  return t.length <= max ? t : t.slice(0, max)
}

// `lineDash` draws the book's line dashed — the hit-rate graph (HitRateGraph,
// 2026-11-03), which charts history against the line with no projection
// beside it. Off by default, so the prop page keeps its solid line.
export default function HitChart({ games = [], line = null, proj = null, projTone = T.green, bookName = 'Book',
                                   lineDash = false }) {
  const wrap = useRef(null)
  const [w, setW] = useState(640)
  const [hover, setHover] = useState(null)
  useEffect(() => {
    const el = wrap.current
    if (!el) return undefined
    setW(Math.max(280, Math.round(el.getBoundingClientRect().width)))
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(([e]) => setW(Math.max(280, Math.round(e.contentRect.width))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const g = useMemo(() => {
    const vals = games.map(x => (typeof x.value === 'number' ? x.value : 0))
    const top = Math.max(1, ...vals, typeof line === 'number' ? line : 0, typeof proj === 'number' ? proj : 0)
    const step = niceStep(top / 4)
    const ymax = Math.ceil((top * 1.06) / step) * step
    const n = Math.max(1, games.length)
    const iw = w - PAD.l - PAD.r
    const slot = iw / n
    const bw = Math.max(6, Math.min(46, slot - 4))
    const x0 = PAD.l + (iw - slot * n) / 2
    const y = (v) => PAD.t + (1 - v / ymax) * (H - PAD.t - PAD.b)
    const ticks = []
    for (let t = 0; t <= ymax + 1e-9; t += step) ticks.push(Math.round(t * 100) / 100)
    return { ymax, slot, bw, x0, y, ticks }
  }, [games, line, proj, w])

  // The two pills, nudged apart when their lines are close.
  const pills = useMemo(() => {
    const out = []
    if (typeof line === 'number') out.push({ k: 'line', v: line, y: g.y(line) })
    if (typeof proj === 'number') out.push({ k: 'proj', v: proj, y: g.y(proj) })
    if (out.length === 2) {
      const [a, b] = out[0].y <= out[1].y ? [out[0], out[1]] : [out[1], out[0]]
      const gap = b.y - a.y
      if (gap < PILL_H + 4) {
        const push = (PILL_H + 4 - gap) / 2
        a.py = a.y - push
        b.py = b.y + push
      }
    }
    out.forEach(p => { p.py = Math.max(PILL_H / 2, Math.min(H - PAD.b - PILL_H / 2, p.py ?? p.y)) })
    return out
  }, [line, proj, g])

  if (!games.length) {
    return <div ref={wrap} style={{ color: T.muted2, fontSize: 13, padding: '40px 0', textAlign: 'center' }}>
      No games to chart yet.</div>
  }
  const base = g.y(0)
  const hv = hover != null ? games[hover] : null
  const over = typeof line === 'number' ? games.filter(x => x.value > line).length : null
  const right = w - PAD.r

  return (
    <div ref={wrap} style={{ position: 'relative' }}
         role="img" aria-label={`Last ${games.length} games against the line ${line ?? ''}: ${over ?? '—'} over.`}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, marginBottom: 6, fontSize: 12 }}>
        {typeof line === 'number' ? (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: T.white }}>
            <span style={{ width: 18, height: 0, borderTop: `2px ${lineDash ? 'dashed' : 'solid'} #fff` }} />
            {bookName} line <b>{line}</b>
          </span>
        ) : null}
        {typeof proj === 'number' ? (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: T.white }}>
            <span style={{ width: 18, height: 0, borderTop: `2px dashed ${projTone}` }} />
            Baseline projection <b style={{ color: projTone }}>{proj.toFixed(1)}</b>
          </span>
        ) : null}
      </div>
      <svg width={w} height={H} style={{ display: 'block' }} onMouseLeave={() => setHover(null)}>
        {g.ticks.map(t => (
          <g key={t}>
            <line x1={PAD.l} x2={right} y1={g.y(t)} y2={g.y(t)} stroke="rgba(255,255,255,0.06)"
                  strokeWidth="1" shapeRendering="crispEdges" />
            <text x={PAD.l - 6} y={g.y(t) + 4} textAnchor="end" fontSize="10.5" fill={T.muted2}>
              {Number.isInteger(t) ? t : t.toFixed(1)}
            </text>
          </g>
        ))}
        {games.map((x, i) => {
          const v = typeof x.value === 'number' ? x.value : 0
          const cx = g.x0 + g.slot * i + g.slot / 2
          const top = g.y(v)
          const h = Math.max(0, base - top)
          const c = typeof line !== 'number' ? T.muted
            : v > line ? T.green : v < line ? T.red : T.muted2
          const r = Math.min(4, g.bw / 2, h)
          const xl = cx - g.bw / 2
          const path = h > 0
            ? `M${xl},${base} V${top + r} Q${xl},${top} ${xl + r},${top} H${xl + g.bw - r} Q${xl + g.bw},${top} ${xl + g.bw},${top + r} V${base} Z`
            : ''
          const labelInside = h > 18
          return (
            <g key={i} onMouseEnter={() => setHover(i)} onTouchStart={() => setHover(i)}>
              <rect x={g.x0 + g.slot * i} y={PAD.t} width={g.slot} height={H - PAD.t - PAD.b + 4}
                    fill="transparent" />
              {path ? <path d={path} fill={c} opacity={hover == null || hover === i ? 0.78 : 0.4} /> : null}
              <text x={cx} y={labelInside ? top + 13 : top - 4} textAnchor="middle" fontSize="11"
                    fontWeight="800" fill={labelInside ? '#04120a' : T.white}
                    style={{ fontVariantNumeric: 'tabular-nums' }}>
                {Number.isInteger(v) ? v : v.toFixed(1)}
              </text>
              <text x={cx} y={H - PAD.b + 15} textAnchor="middle" fontSize="10" fill={T.muted2}>{x.label}</text>
              <text x={cx} y={H - PAD.b + 28} textAnchor="middle" fontSize="10" fill={T.muted}>
                {fit(x.sub, g.slot)}
              </text>
            </g>
          )
        })}

        {/* The lines, over the bars, each on a dark edge so it reads across
            green, red and the background alike. */}
        {typeof line === 'number' ? (
          <g pointerEvents="none">
            <line x1={PAD.l} x2={right} y1={g.y(line)} y2={g.y(line)} stroke="rgba(0,0,0,0.75)" strokeWidth="5" />
            <line x1={PAD.l} x2={right} y1={g.y(line)} y2={g.y(line)} stroke="#ffffff" strokeWidth="2"
                  strokeDasharray={lineDash ? '7 5' : undefined} />
          </g>
        ) : null}
        {typeof proj === 'number' ? (
          <g pointerEvents="none">
            <line x1={PAD.l} x2={right} y1={g.y(proj)} y2={g.y(proj)} stroke="rgba(0,0,0,0.75)" strokeWidth="5" />
            <line x1={PAD.l} x2={right} y1={g.y(proj)} y2={g.y(proj)} stroke={projTone} strokeWidth="2.5"
                  strokeDasharray="7 4" />
          </g>
        ) : null}

        {/* The pills in the gutter, joined to their line by a short tick. */}
        {pills.map(p => {
          const isLine = p.k === 'line'
          const x = right + 6
          const label = isLine ? `Line ${p.v}` : `Proj ${p.v.toFixed(1)}`
          return (
            <g key={p.k} pointerEvents="none">
              <line x1={right} x2={x} y1={p.y} y2={p.py} stroke={isLine ? '#fff' : projTone} strokeWidth="1.5" />
              <rect x={x} y={p.py - PILL_H / 2} width={PAD.r - 8} height={PILL_H} rx="6"
                    fill="#0b0b0b" stroke={isLine ? '#ffffff' : projTone} strokeWidth="1.5" />
              <text x={x + (PAD.r - 8) / 2} y={p.py + 4} textAnchor="middle" fontSize="11" fontWeight="800"
                    fill={isLine ? '#ffffff' : projTone} style={{ fontVariantNumeric: 'tabular-nums' }}>{label}</text>
            </g>
          )
        })}
      </svg>
      {hv ? (
        <div style={{
          position: 'absolute', top: 30, pointerEvents: 'none', padding: '7px 10px', borderRadius: 9,
          left: Math.max(4, Math.min(w - 180, g.x0 + g.slot * hover + g.slot / 2 - 90)), width: 180,
          background: 'rgba(13,13,13,0.96)', border: `1px solid ${T.glassLineHi}`, fontSize: 11.5,
        }}>
          <div style={{ color: T.white, fontWeight: 800, fontSize: 15 }}>{hv.value}</div>
          <div style={{ color: T.muted }}>{hv.date} · {hv.matchup}{hv.wl ? ` · ${hv.wl}` : ''}</div>
          {typeof hv.min === 'number' ? <div style={{ color: T.muted2 }}>{Math.round(hv.min)} minutes</div> : null}
        </div>
      ) : null}
    </div>
  )
}
