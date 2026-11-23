// Small pieces every revamp screen shares (FREEZE_LOG 104). The 1.3 colourway:
// blue-black ground, glass cards, OVER green→cyan, UNDER rose→orange, market violet.
import { T, G, grad } from '../mobile/theme'
import { bookMeta, fmtAm, fmtLine, implied, pct, rateTone } from './data'
import { SIDE_G } from './logic'

export function Glass({ children, style, onClick, glow }) {
  return (
    <div onClick={onClick} style={{
      background: T.glass, border: `1px solid ${T.glassLine}`, borderRadius: 18,
      boxShadow: glow ? `0 0 0 1px ${glow}22, 0 10px 40px -18px ${glow}66` : '0 10px 30px -20px rgba(0,0,0,0.8)',
      cursor: onClick ? 'pointer' : 'default', ...style,
    }}>{children}</div>
  )
}

export function BookDot({ book, size = 22 }) {
  const m = bookMeta(book)
  return (
    <span title={m.label} style={{
      width: size, height: size, borderRadius: 7, flex: `0 0 ${size}px`,
      background: `${m.color}22`, border: `1px solid ${m.color}66`, color: m.color,
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      fontFamily: T.cond, fontWeight: 800, fontSize: size * (m.short.length > 2 ? 0.36 : 0.44), letterSpacing: 0.2,
    }}>{m.short}</span>
  )
}

// One book's price for the side shown: its line, the price, the implied %.
export function BookChip({ book, entry: raw, side, best, better, onClick }) {
  if (!raw) return null
  // A ladder-only book (Kalshi "N+") has no main line; its rung at the
  // consensus line prices the OVER. With neither, there is nothing to show.
  const entry = raw.line == null && raw.rung
    ? { ...raw, line: raw.rung.line, over: raw.rung.over, under: null, kind: 'ladder' } : raw
  if (entry.line == null) return null
  if (side === 'under' && entry.kind === 'ladder') return null
  const m = bookMeta(book)
  const price = entry[side]
  const dfsOnly = entry.kind === 'standard' || entry.kind === 'goblin' || entry.kind === 'demon'
  const ip = implied(price)
  return (
    <button onClick={onClick} style={{
      flex: '0 0 auto', minWidth: 74, textAlign: 'left', cursor: onClick ? 'pointer' : 'default',
      background: best ? `linear-gradient(160deg, ${m.color}26, rgba(255,255,255,0.02))` : 'rgba(255,255,255,0.025)',
      border: `1px solid ${best ? m.color + '99' : T.glassLine}`, borderRadius: 12, padding: '7px 9px',
      color: T.white, fontFamily: T.font,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <BookDot book={book} size={18} />
        <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 14 }}>
          {side === 'under' ? 'U' : 'O'} {fmtLine(entry.line)}
        </span>
        {better ? <span style={{ fontSize: 9, color: T.cyan, fontWeight: 800 }}>★</span> : null}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 3, gap: 6 }}>
        <span style={{ fontSize: 12.5, fontWeight: 700, color: price == null ? T.muted2 : T.white }}>
          {price == null ? (dfsOnly ? (entry.kind === 'standard' ? 'Std' : entry.kind) : '—') : fmtAm(price)}
        </span>
        <span style={{ fontSize: 11, color: T.muted }}>{ip == null ? '' : pct(ip)}</span>
      </div>
    </button>
  )
}

// L5 / L10 / L20 / H2H / SZN as five bars with the rate under each.
export function HitBars({ hits, side = 'over', compact }) {
  const cols = [['l5', 'L5'], ['l10', 'L10'], ['l20', 'L20'], ['h2h', 'H2H'], ['szn', 'SZN']]
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 6 }}>
      {cols.map(([k, label]) => {
        const w = hits?.[k]
        const raw = w?.pct
        const p = raw == null ? null : side === 'under' ? 100 - raw : raw
        const c = rateTone(p)
        return (
          <div key={k} style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: T.muted,
                          fontWeight: 700, letterSpacing: 0.4, marginBottom: 4 }}>
              <span>{label}</span>
              {!compact && w?.n ? <span style={{ color: T.muted2 }}>{w.n}</span> : null}
            </div>
            <div style={{ height: 6, borderRadius: 4, background: 'rgba(255,255,255,0.06)', overflow: 'hidden' }}>
              <div style={{ width: `${p == null ? 0 : Math.max(4, p)}%`, height: '100%', borderRadius: 4,
                            background: p == null ? 'transparent' : `linear-gradient(90deg, ${c}aa, ${c})`,
                            boxShadow: p == null ? 'none' : `0 0 10px ${c}55` }} />
            </div>
            <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: compact ? 13 : 15, marginTop: 4,
                          color: p == null ? T.muted2 : c }}>
              {p == null ? '—' : `${p}%`}
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function Ring({ value, colors = G.over, size = 54, stroke = 5, children }) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const v = Math.max(0, Math.min(1, value ?? 0))
  const id = `rg${colors.join('').replace(/#/g, '')}${size}`
  return (
    <div style={{ position: 'relative', width: size, height: size, flex: `0 0 ${size}px` }}>
      <svg width={size} height={size} style={{ transform: 'rotate(-90deg)' }}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={colors[0]} /><stop offset="100%" stopColor={colors[colors.length - 1]} />
          </linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(255,255,255,0.07)" strokeWidth={stroke} fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={`url(#${id})`} strokeWidth={stroke} fill="none"
                strokeLinecap="round" strokeDasharray={`${c * v} ${c}`} />
      </svg>
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
                    flexDirection: 'column' }}>{children}</div>
    </div>
  )
}

export function SideTag({ side, children }) {
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4, padding: '3px 8px', borderRadius: 999,
      background: grad(SIDE_G[side] || G.neutral, 100), color: '#04110A', fontWeight: 900,
      fontFamily: T.cond, fontSize: 12, letterSpacing: 0.6,
    }}>{children || (side === 'under' ? 'UNDER' : 'OVER')}</span>
  )
}

export function Pills({ options, value, onChange, scroll = true, size = 'md' }) {
  return (
    <div style={{ display: 'flex', gap: 8, overflowX: scroll ? 'auto' : 'visible', flexWrap: scroll ? 'nowrap' : 'wrap',
                  scrollbarWidth: 'none', paddingBottom: 2 }}>
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} onClick={() => onChange(o.key)} style={{
            flex: '0 0 auto', padding: size === 'sm' ? '6px 11px' : '9px 15px', borderRadius: 999,
            border: `1px solid ${on ? 'transparent' : T.glassLine}`,
            background: on ? grad(o.grad || G.brand, 110) : 'rgba(255,255,255,0.03)',
            color: on ? '#04110A' : T.white, fontWeight: on ? 900 : 700, fontFamily: T.cond,
            fontSize: size === 'sm' ? 13 : 15, letterSpacing: 0.4, cursor: 'pointer', whiteSpace: 'nowrap',
            boxShadow: on ? '0 6px 22px -10px rgba(34,211,238,0.7)' : 'none',
          }}>
            {o.label}{o.badge != null ? <span style={{ marginLeft: 6, opacity: 0.7, fontWeight: 700 }}>{o.badge}</span> : null}
          </button>
        )
      })}
    </div>
  )
}

export function Section({ title, right, children, style }) {
  return (
    <div style={{ marginTop: 18, ...style }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
        <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 13, letterSpacing: 1.6, color: T.muted,
                      textTransform: 'uppercase' }}>{title}</div>
        {right}
      </div>
      {children}
    </div>
  )
}

export function EmptyState({ title, hint }) {
  return (
    <Glass style={{ padding: '30px 20px', textAlign: 'center' }}>
      <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 20 }}>{title}</div>
      {hint ? <div style={{ color: T.muted, fontSize: 13.5, marginTop: 8, lineHeight: 1.5 }}>{hint}</div> : null}
    </Glass>
  )
}

export function Loading({ label = 'Reading every book…' }) {
  return (
    <div style={{ display: 'grid', gap: 12 }}>
      {[0, 1, 2].map(i => (
        <Glass key={i} style={{ padding: 16, height: 170, opacity: 0.6 - i * 0.15 }}>
          <div style={{ width: '45%', height: 14, borderRadius: 6, background: 'rgba(255,255,255,0.07)' }} />
          <div style={{ width: '30%', height: 10, borderRadius: 6, background: 'rgba(255,255,255,0.05)', marginTop: 10 }} />
          <div style={{ display: 'flex', gap: 8, marginTop: 22 }}>
            {[0, 1, 2, 3].map(j => <div key={j} style={{ width: 74, height: 44, borderRadius: 12, background: 'rgba(255,255,255,0.04)' }} />)}
          </div>
          {i === 0 ? <div style={{ color: T.muted2, fontSize: 12, marginTop: 16 }}>{label}</div> : null}
        </Glass>
      ))}
    </div>
  )
}
