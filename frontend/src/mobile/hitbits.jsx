import { T } from './theme'
import { GRADE_TONE, pctTone } from './hitrateLogic'

// ── THE HIT-RATE ATOMS (operator, 2026-11-03) ────────────────────────────────
// The pieces the "Props Today" list (HitRates.jsx) and the player graph
// (HitRateGraph.jsx) share: the L10 strip, the matchup grade chip and the
// FanDuel slot. Baseline's own dark language — glass lines, the board's green
// and red, Barlow Condensed for the small capitals.

// TEN SEGMENTS, OLDEST LEFT -> NEWEST RIGHT, so the most recent game always
// sits at the right edge and a short record leaves its empty slots on the
// left. Green: that game went over tonight's line. Red: under. Grey: exactly
// on it. The count beside it says the same in words — colour is never the
// only signal.
export function HitStrip({ strip = [], hit = null, n = 0, slots = 10, size = 'md', line = null }) {
  const w = size === 'sm' ? 6 : 8
  const h = size === 'sm' ? 13 : 17
  const segs = (strip || []).slice(0, slots).slice().reverse()
  const pad = Math.max(0, slots - segs.length)
  const pct = n && hit != null ? Math.round((hit / n) * 100) : null
  const said = hit != null ? `Last ${n}: over ${line ?? 'the line'} in ${hit} of ${n}` : 'No games yet'
  return (
    <span role="img" aria-label={said} title={said}
          style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
      <span style={{ display: 'inline-flex', gap: 2 }}>
        {Array.from({ length: pad }, (_, i) => (
          <span key={`e${i}`} style={{ width: w, height: h, borderRadius: 2.5,
                                       background: 'rgba(255,255,255,0.05)',
                                       border: '1px solid rgba(255,255,255,0.06)', boxSizing: 'border-box' }} />
        ))}
        {segs.map((s, i) => (
          <span key={i} style={{
            width: w, height: h, borderRadius: 2.5,
            background: s === 1 ? T.green : s === 0 ? T.red : T.muted2,
            opacity: s == null ? 0.7 : 0.92,
            boxShadow: s === 1 ? `0 0 6px ${T.green}44` : 'none',
          }} />
        ))}
      </span>
      <b style={{ color: pctTone(pct), fontSize: size === 'sm' ? 12 : 13.5, minWidth: 34,
                  fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
        {hit != null ? `${hit}/${n}` : '—'}
      </b>
    </span>
  )
}

// THE MATCHUP GRADE — the opponent's defence on this stat, A the softest
// fifth of the league, F the toughest. Captioned "matchup" so it can never be
// read as a pick grade.
export function GradeChip({ grade, size = 32, caption = true }) {
  const tone = GRADE_TONE[grade] || T.muted2
  return (
    <span title="Matchup grade: the opponent's defence on this stat, A softest to F toughest. A reading, not a pick."
          style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 2, flexShrink: 0 }}>
      <span style={{
        width: size, height: size, borderRadius: 8, display: 'grid', placeItems: 'center',
        background: grade ? `${tone}1A` : 'rgba(255,255,255,0.03)',
        border: `1px solid ${grade ? `${tone}66` : T.glassLine}`,
        color: tone, fontFamily: T.cond, fontWeight: 800, fontSize: size * 0.5, lineHeight: 1,
      }}>{grade || '—'}</span>
      {caption ? (
        <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 8, letterSpacing: 1,
                       color: T.muted2, textTransform: 'uppercase' }}>matchup</span>
      ) : null}
    </span>
  )
}

// THE FANDUEL SLOT. `fd` = {line, over, under} (American prices) from
// fanduel.js; absent (FanDuel does not list the prop) it draws nothing.
const px = (v) => (typeof v === 'number' ? (v > 0 ? `+${v}` : `${v}`) : '—')
// `unit` names the prop when the line stands alone ("FanDuel 24.5 PTS"); with
// `side` (the bot's OVER / UNDER) that side's price reads white and bold.
export function FdOdds({ fd, block = false, label = 'FD', unit = '', side = null }) {
  if (!fd || (fd.line == null && fd.over == null && fd.under == null)) return null
  const lean = String(side || '').toUpperCase()
  const price = (v, me) => (lean
    ? <b style={{ color: lean === me ? T.white : T.muted, fontWeight: lean === me ? 800 : 500 }}>{px(v)}</b>
    : px(v))
  return (
    <span style={{ display: block ? 'block' : 'inline', marginLeft: block ? 0 : 8, color: T.muted,
                   fontSize: 11.5, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums',
                   ...(block ? { overflow: 'hidden', textOverflow: 'ellipsis' } : null) }}>
      <span style={{ color: '#1493FF', fontWeight: 800 }}>{label}</span>
      {fd.line != null ? ` ${fd.line}` : ''}{unit ? ` ${unit}` : ''} · O {price(fd.over, 'OVER')} / U {price(fd.under, 'UNDER')}
    </span>
  )
}
