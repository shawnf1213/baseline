import { T } from './theme'
import { useAccess } from '../components/access'

// ── THE WAY IN, WHERE A MEMBER HAS THE ACCOUNT BUTTON (operator, 2026-10-21) ─
// The same weekly checkout as the landing page's "Start free trial": the
// backend hands a first-time visitor the weekly Payment Link that carries the
// trial, and someone who has already had one the plain weekly checkout
// (billing.py, operator 2026-09-21) — so the rule lives in one place. The free
// look's countdown rides inside it, since the gate's bar no longer stays
// pinned above the header.
export default function TrialButton() {
  const { previewLeft, startTrial, busy } = useAccess()
  const left = typeof previewLeft === 'number' ? Math.max(0, previewLeft) : null
  return (
    <button onClick={startTrial || undefined} disabled={busy || !startTrial} style={{
      height: 34, padding: '0 13px', borderRadius: 999, border: 'none', flexShrink: 0,
      display: 'inline-flex', alignItems: 'center', gap: 7, whiteSpace: 'nowrap',
      cursor: busy ? 'default' : 'pointer', opacity: busy ? 0.7 : 1,
      background: `linear-gradient(135deg, ${T.green}, #00B85C)`, color: '#04240f',
      fontFamily: T.cond, fontWeight: 800, fontSize: 13.5, letterSpacing: 0.9, textTransform: 'uppercase',
      boxShadow: `0 6px 20px ${T.green}33`,
    }}>
      {busy ? 'Opening…' : 'Free trial'}
      {left != null && !busy ? (
        <span style={{ fontFamily: T.font, fontWeight: 700, fontSize: 11.5, letterSpacing: 0, opacity: 0.75,
                       fontVariantNumeric: 'tabular-nums' }}>
          {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}
        </span>
      ) : null}
    </button>
  )
}
