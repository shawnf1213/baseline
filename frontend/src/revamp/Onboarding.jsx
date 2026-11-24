// First open of the revamp (FREEZE_LOG 104): four quick choices that set the
// order of the sports, the books shown first, the markets surfaced and how
// much explanation the pages carry. Kept on this device; changeable any time.
import { useState } from 'react'
import { T } from '../mobile/theme'
import { BOOKS, SPORTS } from './data'
import { BookDot } from './ui'
import { BRAND, themeFor, tint } from './sportTheme'

const BET_TYPES = ['Player props', 'DFS pick’ems', 'Straight bets', 'Parlays', 'Same-game parlays', 'Arbitrage / EV', 'Live / in-game']
const LEVELS = [
  { key: 'new', label: 'New to betting', sub: 'Explain things as I go' },
  { key: 'casual', label: 'Casual', sub: 'I bet now and then' },
  { key: 'regular', label: 'Experienced', sub: 'I bet most weeks' },
  { key: 'sharp', label: 'Sharp', sub: 'Just the numbers' },
]

// Selected options light up in `color`: a sport in its own colours, the rest
// in Baseline green.
function Option({ on, onClick, children, wide, color = BRAND.primary }) {
  return (
    <button onClick={onClick} style={{
      display: 'flex', alignItems: 'center', gap: 10, justifyContent: 'space-between', width: wide ? '100%' : 'auto',
      padding: '13px 14px', borderRadius: 14, cursor: 'pointer', color: T.white, fontFamily: T.font, fontSize: 14.5, fontWeight: 700,
      border: `1px solid ${on ? color : T.glassLine}`,
      background: on ? tint(color, 0.14) : 'rgba(255,255,255,0.03)',
      boxShadow: on ? `0 0 0 1px ${tint(color, 0.35)}, 0 10px 30px -18px ${tint(color, 0.8)}` : 'none',
    }}>
      <span style={{ display: 'flex', alignItems: 'center', gap: 10, textAlign: 'left' }}>{children}</span>
      <span style={{ color: on ? color : T.muted2, fontSize: 16 }}>{on ? '✓' : '+'}</span>
    </button>
  )
}

export default function Onboarding({ initial, onDone }) {
  const [step, setStep] = useState(0)
  const [sports, setSports] = useState(initial?.sports || [])
  const [books, setBooks] = useState(initial?.books || [])
  const [types, setTypes] = useState(initial?.types || [])
  const [level, setLevel] = useState(initial?.level || null)
  const toggle = (arr, set, v) => set(arr.includes(v) ? arr.filter(x => x !== v) : [...arr, v])
  const steps = [
    { title: 'Which sports do you follow?', sub: 'Pick a few. They go first everywhere.', ok: sports.length > 0 },
    { title: 'Where do you bet?', sub: 'The books and apps you use. Their prices show first.', ok: books.length > 0 },
    { title: 'What do you bet on?', sub: 'We surface these markets first.', ok: types.length > 0 },
    { title: 'How experienced are you?', sub: 'Sets how much explanation the pages carry.', ok: !!level },
  ]
  const s = steps[step]
  const finish = () => onDone({ sports, books, types, level, at: Date.now() })
  return (
    <div style={{ maxWidth: 560, margin: '0 auto', padding: '28px 18px 120px' }}>
      <div style={{ display: 'flex', gap: 6, marginBottom: 22 }}>
        {steps.map((_, i) => (
          <div key={i} style={{ flex: 1, height: 4, borderRadius: 3, background: i <= step ? BRAND.primary : 'rgba(255,255,255,0.08)' }} />
        ))}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ fontSize: 11.5, letterSpacing: 1.6, color: T.muted, fontWeight: 800 }}>STEP {step + 1} OF {steps.length}</div>
        <button onClick={finish} style={{ background: 'none', border: 'none', color: T.muted, cursor: 'pointer', fontWeight: 700 }}>Skip</button>
      </div>
      <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 32, marginTop: 6, lineHeight: 1.05 }}>{s.title}</div>
      <div style={{ color: T.muted, fontSize: 14, marginTop: 8, marginBottom: 20 }}>{s.sub}</div>

      {step === 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
          {SPORTS.map(sp => (
            <Option key={sp.key} on={sports.includes(sp.key)} onClick={() => toggle(sports, setSports, sp.key)} wide
                    color={themeFor(sp.key).primary}>
              <span style={{ width: 9, height: 9, borderRadius: 5, flex: '0 0 9px',
                             background: `linear-gradient(135deg, ${themeFor(sp.key).primary} 0 50%, ${themeFor(sp.key).secondary} 50% 100%)` }} />
              {sp.label}{sp.esports ? <span style={{ fontSize: 10, color: T.muted, fontWeight: 800 }}>ESPORTS</span> : null}
            </Option>
          ))}
        </div>
      )}
      {step === 1 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
          {Object.entries(BOOKS).map(([k, b]) => (
            <Option key={k} on={books.includes(k)} onClick={() => toggle(books, setBooks, k)}>
              <BookDot book={k} size={22} />{b.label}
            </Option>
          ))}
        </div>
      )}
      {step === 2 && (
        <div style={{ display: 'grid', gap: 10 }}>
          {BET_TYPES.map(t => <Option key={t} wide on={types.includes(t)} onClick={() => toggle(types, setTypes, t)}>{t}</Option>)}
        </div>
      )}
      {step === 3 && (
        <div style={{ display: 'grid', gap: 10 }}>
          {LEVELS.map(l => (
            <Option key={l.key} wide on={level === l.key} onClick={() => setLevel(l.key)}>
              <span><div>{l.label}</div><div style={{ fontSize: 12, color: T.muted, fontWeight: 600, marginTop: 2 }}>{l.sub}</div></span>
            </Option>
          ))}
        </div>
      )}

      <div style={{ position: 'fixed', left: 0, right: 0, bottom: 0, padding: '14px 18px calc(18px + env(safe-area-inset-bottom, 0px))',
                    background: 'linear-gradient(180deg, rgba(5,7,13,0), rgba(5,7,13,0.96) 40%)' }}>
        <div style={{ maxWidth: 560, margin: '0 auto', display: 'flex', gap: 10 }}>
          {step > 0 ? (
            <button onClick={() => setStep(step - 1)} style={{ padding: '15px 18px', borderRadius: 16, border: `1px solid ${T.glassLine}`,
                                                               background: 'transparent', color: T.white, fontWeight: 800, cursor: 'pointer' }}>‹</button>
          ) : null}
          <button disabled={!s.ok} onClick={() => (step < steps.length - 1 ? setStep(step + 1) : finish())} style={{
            flex: 1, padding: 15, borderRadius: 16, border: 'none', cursor: s.ok ? 'pointer' : 'default', fontWeight: 900, fontSize: 16,
            background: s.ok ? BRAND.primary : 'rgba(255,255,255,0.06)', color: s.ok ? BRAND.on : T.muted2 }}>
            {step < steps.length - 1 ? 'Continue' : 'Let’s go'}
          </button>
        </div>
      </div>
    </div>
  )
}
