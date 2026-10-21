import { useEffect, useMemo, useRef, useState } from 'react'
import { T } from './theme'

// ── THE HIT CHART ────────────────────────────────────────────────────────────
// Every recent game as a bar against the line — the heart of an analysis page
// (website revamp, 2026-10-21). Green cleared the line, red fell short, grey
// landed on it; the count above the chart says the same in words, so colour
// is never the only signal. The dashed line is the book's number, the dotted
// one ours. Hover or touch a bar for the game.
const H = 230
const PAD = { l: 34, r: 14, t: 18, b: 40 }

function niceMax(v) {
  if (!(v > 0)) return 1
  const p = Math.pow(10, Math.floor(Math.log10(v)))
  const f = v / p
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p
}

// The second label under a bar, cut to what the bar's slot can hold (about
// 6px a character at 10px) so neighbours never run together on a phone.
function fit(text, slot) {
  const t = String(text || '')
  const max = Math.max(2, Math.floor((slot - 4) / 6))
  return t.length <= max ? t : t.slice(0, max)
}

export default function HitChart({ games = [], line = null, proj = null, projTone = T.green }) {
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
    const ymax = niceMax(top * 1.12)
    const n = Math.max(1, games.length)
    const iw = w - PAD.l - PAD.r
    const slot = iw / n
    const bw = Math.max(6, Math.min(46, slot - 4))
    const x0 = PAD.l + (iw - slot * n) / 2
    const y = (v) => PAD.t + (1 - v / ymax) * (H - PAD.t - PAD.b)
    const ticks = [0, ymax / 2, ymax]
    return { ymax, slot, bw, x0, y, ticks }
  }, [games, line, proj, w])

  if (!games.length) {
    return <div ref={wrap} style={{ color: T.muted2, fontSize: 13, padding: '40px 0', textAlign: 'center' }}>
      No games to chart yet.</div>
  }
  const base = g.y(0)
  const hv = hover != null ? games[hover] : null
  const over = typeof line === 'number' ? games.filter(x => x.value > line).length : null

  return (
    <div ref={wrap} style={{ position: 'relative' }}
         role="img" aria-label={`Last ${games.length} games against the line ${line ?? ''}: ${over ?? '—'} over.`}>
      <svg width={w} height={H} style={{ display: 'block' }} onMouseLeave={() => setHover(null)}>
        {g.ticks.map(t => (
          <g key={t}>
            <line x1={PAD.l} x2={w - PAD.r} y1={g.y(t)} y2={g.y(t)} stroke="rgba(255,255,255,0.06)"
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
              {path ? <path d={path} fill={c} opacity={hover == null || hover === i ? 0.92 : 0.45} /> : null}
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
        {typeof line === 'number' ? (
          <g pointerEvents="none">
            <line x1={PAD.l} x2={w - PAD.r} y1={g.y(line)} y2={g.y(line)} stroke="rgba(255,255,255,0.75)"
                  strokeWidth="1.5" strokeDasharray="5 4" />
            <text x={w - PAD.r} y={g.y(line) - 5} textAnchor="end" fontSize="10.5" fontWeight="700" fill={T.white}>
              Line {line}
            </text>
          </g>
        ) : null}
        {typeof proj === 'number' ? (
          <g pointerEvents="none">
            <line x1={PAD.l} x2={w - PAD.r} y1={g.y(proj)} y2={g.y(proj)} stroke={projTone}
                  strokeWidth="1.5" strokeDasharray="2 3" />
            <text x={PAD.l + 4} y={g.y(proj) - 5} fontSize="10.5" fontWeight="700" fill={T.white}>
              Proj {proj.toFixed(1)}
            </text>
          </g>
        ) : null}
      </svg>
      {hv ? (
        <div style={{
          position: 'absolute', top: 4, pointerEvents: 'none', padding: '7px 10px', borderRadius: 9,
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
