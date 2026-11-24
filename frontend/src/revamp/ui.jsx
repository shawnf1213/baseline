// Small pieces every revamp screen shares (FREEZE_LOG 104). Colours come from
// the current sport's theme (sportTheme.js): no rainbow sweeps — a fill is one
// colour; OVER / UNDER are their own plain green and red on every sport.
import { T } from '../mobile/theme'
import { bookMeta, fmtAm, fmtLine, implied, pct, rateTone } from './data'
import { LEAN, tint, useTheme } from './sportTheme'

export function Glass({ children, style, onClick, glow }) {
  return (
    <div onClick={onClick} style={{
      background: '#0B1019', border: `1px solid ${T.glassLine}`, borderRadius: 18,
      boxShadow: glow ? `0 0 0 1px ${tint(glow, 0.14)}, 0 10px 36px -20px ${tint(glow, 0.55)}` : '0 10px 30px -20px rgba(0,0,0,0.8)',
      cursor: onClick ? 'pointer' : 'default', ...style,
    }}>{children}</div>
  )
}

export function BookDot({ book, size = 22 }) {
  const m = bookMeta(book)
  return (
    <span title={m.label} style={{
      width: size, height: size, borderRadius: 7, flex: `0 0 ${size}px`,
      background: tint(m.color, 0.14), border: `1px solid ${tint(m.color, 0.45)}`, color: m.color,
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      fontFamily: T.cond, fontWeight: 800, fontSize: size * (m.short.length > 2 ? 0.36 : 0.44), letterSpacing: 0.2,
    }}>{m.short}</span>
  )
}

// One book's price for the side shown: its line, the price, the implied %.
export function BookChip({ book, entry: raw, side, best, better, onClick }) {
  const th = useTheme()
  if (!raw) return null
  // A ladder-only book (Kalshi "N+") has no main line; its rung at the
  // consensus line prices the OVER. With neither, there is nothing to show.
  const entry = raw.line == null && raw.rung
    ? { ...raw, line: raw.rung.line, over: raw.rung.over, under: null, kind: 'ladder' } : raw
  if (entry.line == null) return null
  if (side === 'under' && entry.kind === 'ladder') return null
  const price = entry[side]
  const dfsOnly = entry.kind === 'standard' || entry.kind === 'goblin' || entry.kind === 'demon'
  const ip = implied(price)
  // the best price wears the sport's second colour (NBA yellow, CS2 blue,
  // tennis ball yellow, NFL football brown)
  const hl = th.highlight || th.secondary
  return (
    <button onClick={onClick} style={{
      flex: '0 0 auto', minWidth: 74, textAlign: 'left', cursor: onClick ? 'pointer' : 'default',
      background: best ? tint(hl, 0.12) : 'rgba(255,255,255,0.025)',
      border: `1px solid ${best ? tint(hl, 0.75) : T.glassLine}`, borderRadius: 12, padding: '7px 9px',
      color: T.white, fontFamily: T.font,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <BookDot book={book} size={18} />
        <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 14 }}>
          {side === 'under' ? 'U' : 'O'} {fmtLine(entry.line)}
        </span>
        {better ? <span title="Better line than the consensus" style={{ fontSize: 9, color: hl, fontWeight: 800 }}>★</span> : null}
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

// L5 / L10 / L20 / H2H / SZN as five bars with the rate under each. The bar
// colour is the rate's own (green cleared often, amber about half, red rarely).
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
                            background: p == null ? 'transparent' : c }} />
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

export function Ring({ value, color, size = 54, stroke = 5, children }) {
  const th = useTheme()
  const col = color || th.primary
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const v = Math.max(0, Math.min(1, value ?? 0))
  return (
    <div style={{ position: 'relative', width: size, height: size, flex: `0 0 ${size}px` }}>
      <svg width={size} height={size} style={{ transform: 'rotate(-90deg)' }}>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(255,255,255,0.07)" strokeWidth={stroke} fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={col} strokeWidth={stroke} fill="none"
                strokeLinecap="round" strokeDasharray={`${c * v} ${c}`} />
      </svg>
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
                    flexDirection: 'column' }}>{children}</div>
    </div>
  )
}

export function SideTag({ side, children }) {
  const under = side === 'under'
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', gap: 4, padding: '3px 8px', borderRadius: 999,
      background: under ? LEAN.under : LEAN.over, color: under ? LEAN.onUnder : LEAN.onOver, fontWeight: 900,
      fontFamily: T.cond, fontSize: 12, letterSpacing: 0.6,
    }}>{children || (under ? 'UNDER' : 'OVER')}</span>
  )
}

// OVER / UNDER switch: the active side in its plain lean colour.
export function SideSwitch({ side, onChange, size = 'sm' }) {
  return (
    <div style={{ display: 'flex', gap: 6 }}>
      {['over', 'under'].map(s => {
        const on = s === side
        return (
          <button key={s} onClick={() => onChange(s)} style={{
            padding: size === 'lg' ? '7px 13px' : '4px 10px', borderRadius: 999, cursor: 'pointer', fontFamily: T.cond,
            fontWeight: 900, fontSize: size === 'lg' ? 14 : 12.5, letterSpacing: 0.6,
            border: `1px solid ${on ? 'transparent' : T.glassLine}`,
            background: on ? (s === 'under' ? LEAN.under : LEAN.over) : 'transparent',
            color: on ? (s === 'under' ? LEAN.onUnder : LEAN.onOver) : T.muted,
          }}>{s.toUpperCase()}</button>
        )
      })}
    </div>
  )
}

// Pills. The active one fills with its own colour (o.color / o.on — a sport
// pill wears its sport) or the current sport's primary.
export function Pills({ options, value, onChange, scroll = true, size = 'md' }) {
  const th = useTheme()
  return (
    <div style={{ display: 'flex', gap: 8, overflowX: scroll ? 'auto' : 'visible', flexWrap: scroll ? 'nowrap' : 'wrap',
                  scrollbarWidth: 'none', paddingBottom: 2 }}>
      {options.map(o => {
        const on = o.key === value
        const col = o.color || th.primary
        return (
          <button key={o.key} onClick={() => onChange(o.key)} style={{
            flex: '0 0 auto', padding: size === 'sm' ? '6px 11px' : '9px 15px', borderRadius: 999,
            border: `1px solid ${on ? col : (o.color ? tint(o.color, 0.35) : T.glassLine)}`,
            background: on ? col : 'rgba(255,255,255,0.03)',
            color: on ? (o.on || th.on) : T.white, fontWeight: on ? 900 : 700, fontFamily: T.cond,
            fontSize: size === 'sm' ? 13 : 15, letterSpacing: 0.4, cursor: 'pointer', whiteSpace: 'nowrap',
            boxShadow: on ? `0 6px 20px -10px ${tint(col, 0.8)}` : 'none',
            display: 'inline-flex', alignItems: 'center', gap: 6,
          }}>
            {o.dot && !on ? <span style={{ width: 7, height: 7, borderRadius: 4, background: o.dot, flex: '0 0 7px' }} /> : null}
            {o.label}{o.badge != null ? <span style={{ opacity: 0.7, fontWeight: 700 }}>{o.badge}</span> : null}
          </button>
        )
      })}
    </div>
  )
}

export function Section({ title, right, children, style }) {
  const th = useTheme()
  return (
    <div style={{ marginTop: 18, ...style }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontFamily: T.cond, fontWeight: 800, fontSize: 13,
                      letterSpacing: 1.6, color: T.muted, textTransform: 'uppercase' }}>
          <span style={{ width: 3, height: 13, borderRadius: 2, background: th.primary }} />{title}
        </div>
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
