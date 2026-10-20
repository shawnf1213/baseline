import { useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { T, SAFE_BOTTOM, useIsWide } from './theme'
import { sideTone } from './bits'
import { fmt } from './data'
import { useSlip, defaultMult, typeFor, MAX_LEGS } from './useSlip'
import { money } from './plFormat'
import { createPLEntry } from '../utils/api'

const affix = (side) => ({
  position: 'absolute', [side]: 12, top: '50%', transform: 'translateY(-50%)',
  color: T.muted2, fontSize: 16, pointerEvents: 'none',
})
// 16px or larger, or iOS zooms the page on focus.
const inputStyle = {
  width: '100%', height: 48, borderRadius: 12, boxSizing: 'border-box',
  background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLineHi}`,
  color: T.white, fontSize: 18, fontWeight: 700, fontFamily: T.font,
  fontVariantNumeric: 'tabular-nums',
}
const hint = { color: T.muted2, fontSize: 12, lineHeight: 1.5, marginTop: 8 }
const linkBtn = {
  background: 'transparent', border: 'none', color: T.muted, cursor: 'pointer',
  fontFamily: T.cond, fontWeight: 700, fontSize: 13, letterSpacing: 1,
  textTransform: 'uppercase',
}
const errBox = {
  marginTop: 14, padding: '11px 13px', borderRadius: 10,
  background: 'rgba(255,68,68,0.10)', border: '1px solid rgba(255,68,68,0.35)',
  color: T.white, fontSize: 13, lineHeight: 1.45,
}

// ── ADD TO SLIP ──────────────────────────────────────────────────────────────
// The one control the boards gain. A plus while the line is off the slip, a
// check once it is on; a second tap takes it off. Propagation is stopped
// because it sits inside rows whose own tap opens the player.
export function SlipAdd({ leg, size = 30 }) {
  const { has, toggle } = useSlip()
  const [full, setFull] = useState(false)
  if (!leg || leg.line == null || !leg.prop_key) return null
  const on = has(leg)
  const label = full ? `Slip is full (${MAX_LEGS} legs)`
    : on ? `Remove ${leg.player} ${leg.prop} from slip`
      : `Add ${leg.player} ${leg.prop} to slip`
  return (
    <button
      onClick={(e) => {
        e.stopPropagation()
        const r = toggle(leg)
        if (r === 'full') { setFull(true); setTimeout(() => setFull(false), 1800) }
      }}
      aria-label={label} title={label} aria-pressed={on}
      style={{
        // 40px of hit area round a smaller mark, as Heart does.
        minWidth: 40, minHeight: 40, padding: 0, flexShrink: 0,
        display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
        background: 'transparent', border: 'none', cursor: 'pointer',
        WebkitTapHighlightColor: 'transparent',
      }}>
      <span style={{
        width: size, height: size, borderRadius: 999,
        display: 'grid', placeItems: 'center',
        background: on ? T.green : full ? `${T.red}22` : 'rgba(255,255,255,0.05)',
        border: `1px solid ${on ? T.green : full ? `${T.red}88` : T.glassLineHi}`,
        transition: 'background 140ms ease, border-color 140ms ease',
      }}>
        <svg width={size * 0.5} height={size * 0.5} viewBox="0 0 24 24" fill="none"
             stroke={on ? '#000' : full ? T.red : T.white} strokeWidth="2.6"
             strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          {on ? <path d="M5 12.5l4.5 4.5L19 7.5" /> : <path d="M12 5v14M5 12h14" />}
        </svg>
      </span>
    </button>
  )
}

// ── THE DOCK ─────────────────────────────────────────────────────────────────
// Appears once the slip holds a leg, sits clear of the bottom nav, and opens
// the slip. It is the only sign the slip exists, so it carries the count.
export function SlipDock({ onOpen, hidden }) {
  const { slip } = useSlip()
  const wide = useIsWide()
  const n = slip.legs.length
  return (
    <AnimatePresence>
      {n > 0 && !hidden && (
        <motion.button
          key="dock"
          initial={{ opacity: 0, y: 16, scale: 0.96 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 16, scale: 0.96 }}
          transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
          onClick={onOpen}
          aria-label={`Open slip, ${n} leg${n === 1 ? '' : 's'}`}
          style={{
            position: 'fixed', zIndex: 90,
            right: wide ? 30 : 16,
            bottom: wide ? 26 : `calc(72px + ${SAFE_BOTTOM})`,
            display: 'inline-flex', alignItems: 'center', gap: 10,
            minHeight: 48, padding: '0 18px 0 14px', borderRadius: 999,
            background: T.green, color: '#000', border: 'none', cursor: 'pointer',
            boxShadow: `0 10px 28px rgba(0,0,0,0.55), 0 0 0 1px ${T.green}`,
            fontFamily: T.cond, fontWeight: 800, fontSize: 15, letterSpacing: 1,
            textTransform: 'uppercase', WebkitTapHighlightColor: 'transparent',
          }}>
          <span style={{
            minWidth: 26, height: 26, borderRadius: 999, background: '#000',
            color: T.green, display: 'grid', placeItems: 'center',
            fontSize: 14, fontVariantNumeric: 'tabular-nums',
          }}>{n}</span>
          Slip · Log entry
        </motion.button>
      )}
    </AnimatePresence>
  )
}

const BOOKS = [
  { key: 'prizepicks', label: 'PrizePicks' },
  { key: 'underdog', label: 'Underdog' },
  { key: 'other', label: 'Other' },
]
const TYPE_LABEL = { power: 'Power', flex: 'Flex', single: 'Single' }

// ── THE SLIP ITSELF ──────────────────────────────────────────────────────────
// The member records what they placed: the legs (side and line as THEY took
// them), the book, the kind of entry, the stake and what the app said it
// pays. Logged once, it lives on the P/L tab and grades itself.
export default function SlipSheet({ open, onClose, onOpenPL }) {
  const { slip, remove, patchLeg, set, clearLegs } = useSlip()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState(null)

  // Every way out of the sheet goes through here, so it opens fresh next
  // time rather than on the last entry's confirmation or error.
  const close = () => { setErr(''); setDone(null); onClose() }

  const n = slip.legs.length
  const type = typeFor(slip.entryType, n)
  const dflt = defaultMult(type, n)
  const multStr = slip.mult ?? String(dflt)
  const stake = Number(slip.stake)
  const mult = Number(multStr)
  const ok = n > 0 && stake >= 0.01 && stake <= 100000 && mult >= 1 && mult <= 2000
    && slip.legs.every(l => Number.isFinite(Number(l.line)) && Number(l.line) >= 0)
  const payout = ok ? stake * mult : null

  const mixedBooks = useMemo(
    () => new Set(slip.legs.map(l => l.book).filter(Boolean)).size > 1, [slip.legs])

  const submit = async () => {
    if (!ok || busy) return
    setBusy(true); setErr('')
    try {
      const entry = await createPLEntry({
        book: slip.book, entry_type: type,
        stake: Math.round(stake * 100) / 100, payout_mult: mult,
        legs: slip.legs.map(l => ({
          sport: l.sport, player: l.player, opponent: l.opponent, team: l.team,
          prop: l.prop, prop_key: l.prop_key, line: Number(l.line), side: l.side,
          slate_date: l.slate_date, start_ts: l.start_ts,
          projection: l.projection, confidence: l.confidence,
        })),
      })
      setDone(entry)
      clearLegs()
    } catch (e) {
      const st = e?.response?.status
      setErr(st === 401 ? 'Sign in to track your P/L. Reload the page and sign in again.'
        : st === 403 ? 'Logging entries is part of the membership.'
          : st === 400 ? (e?.response?.data?.detail || 'Check the stake and the payout.')
            : 'Could not log the entry. Try again in a moment.')
    } finally {
      setBusy(false)
    }
  }

  if (!open) return null
  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1400, display: 'flex',
                  alignItems: 'flex-end', justifyContent: 'center' }}>
      <div onClick={close} style={{ position: 'absolute', inset: 0,
                                      background: 'rgba(0,0,0,0.6)',
                                      animation: 'fade-in 160ms ease' }} />
      <div role="dialog" aria-label="Your slip" className="no-scrollbar" style={{
        position: 'relative', width: '100%', maxWidth: 560, maxHeight: '88vh',
        overflowY: 'auto', background: T.card, borderTop: `1px solid ${T.border}`,
        borderTopLeftRadius: 20, borderTopRightRadius: 20,
        padding: `14px 18px calc(20px + ${SAFE_BOTTOM})`,
        animation: 'sheet-up 220ms cubic-bezier(.2,.8,.2,1)',
      }}>
        <div style={{ width: 36, height: 4, background: T.border, borderRadius: 2,
                      margin: '0 auto 16px' }} />

        {done ? (
          <Logged entry={done} onOpenPL={() => { close(); onOpenPL?.() }} onClose={close} />
        ) : (
          <>
            <div style={{ display: 'flex', alignItems: 'center', marginBottom: 14 }}>
              <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 20,
                             color: T.white, letterSpacing: 0.5, flex: 1 }}>
                Your slip{n ? ` · ${n} leg${n === 1 ? '' : 's'}` : ''}
              </span>
              {n > 0 && (
                <button onClick={clearLegs} style={linkBtn}>Clear</button>
              )}
            </div>

            {!n && (
              <div style={{ color: T.muted, fontSize: 13.5, lineHeight: 1.5,
                            padding: '18px 2px 8px' }}>
                Nothing on the slip. Tap <b style={{ color: T.white }}>+</b> on any
                play on the Boards to add it.
              </div>
            )}

            <div style={{ display: 'grid', gap: 8 }}>
              {slip.legs.map(l => (
                <LegRow key={l.id} leg={l}
                        onSide={(side) => patchLeg(l.id, { side })}
                        onLine={(line) => patchLeg(l.id, { line })}
                        onRemove={() => remove(l.id)} />
              ))}
            </div>

            {n > 0 && (
              <>
                <Field label="Book">
                  <Chips options={BOOKS} value={slip.book} onChange={(book) => set({ book })} />
                  {mixedBooks && (
                    <div style={hint}>These legs came from both boards. The entry is
                      logged under the book picked here.</div>
                  )}
                </Field>

                <Field label="Entry">
                  {n === 1 ? (
                    <div style={{ color: T.muted, fontSize: 13 }}>
                      Single. One leg, paid at the multiplier below.</div>
                  ) : (
                    <Chips
                      options={[{ key: 'power', label: 'Power' },
                                { key: 'flex', label: 'Flex', disabled: n < 3 }]}
                      value={type}
                      onChange={(entryType) => set({ entryType, mult: null })} />
                  )}
                  {n === 2 && <div style={hint}>Flex needs three legs or more.</div>}
                </Field>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10,
                              marginTop: 16 }}>
                  <NumberField label="Stake" prefix="$" value={slip.stake}
                               placeholder="10" onChange={(stake) => set({ stake })} />
                  <NumberField label="Pays (x)" suffix="x" value={multStr}
                               onChange={(m) => set({ mult: m })} />
                </div>
                <div style={hint}>
                  {n > 1 ? `${n}-pick ${TYPE_LABEL[type]} usually pays ${fmt(dflt, dflt % 1 ? 1 : 0)}x. ` : ''}
                  Use the payout your app shows. Boosts, goblins, demons and some
                  states pay different numbers.
                  {type === 'flex' ? ' This is the pay when every leg hits. If one misses, you enter what the app paid.' : ''}
                </div>

                <div style={{ display: 'flex', alignItems: 'baseline', gap: 8,
                              marginTop: 16, padding: '12px 14px', borderRadius: 12,
                              background: 'rgba(255,255,255,0.03)',
                              border: `1px solid ${T.glassLine}` }}>
                  <span style={{ color: T.muted2, fontFamily: T.cond, fontWeight: 700,
                                 fontSize: 11, letterSpacing: 1.2,
                                 textTransform: 'uppercase' }}>
                    {type === 'flex' ? 'Pays if all hit' : 'Pays'}
                  </span>
                  <span style={{ flex: 1 }} />
                  <span style={{ color: T.white, fontSize: 20, fontWeight: 800,
                                 fontVariantNumeric: 'tabular-nums' }}>
                    {payout != null ? money(payout) : '—'}
                  </span>
                  {payout != null && (
                    <span style={{ color: T.muted, fontSize: 12.5,
                                   fontVariantNumeric: 'tabular-nums' }}>
                      ({money(payout - stake)} profit)
                    </span>
                  )}
                </div>

                {err && <div style={errBox}>{err}</div>}

                <button onClick={submit} disabled={!ok || busy} style={{
                  marginTop: 16, width: '100%', minHeight: 52, border: 'none',
                  borderRadius: 13, cursor: ok && !busy ? 'pointer' : 'default',
                  background: ok ? T.green : T.border, color: ok ? '#000' : T.muted2,
                  fontFamily: T.cond, fontWeight: 800, fontSize: 16, letterSpacing: 1,
                  textTransform: 'uppercase', opacity: busy ? 0.7 : 1,
                }}>{busy ? 'Logging…' : ok ? 'Log entry' : 'Enter a stake to log'}</button>
                <div style={{ ...hint, textAlign: 'center', marginTop: 10 }}>
                  Log it once you have placed it. Baseline does not place entries.
                </div>
              </>
            )}

            <button onClick={close} style={{ ...linkBtn, width: '100%', marginTop: 12,
                                               padding: 12 }}>Close</button>
          </>
        )}
      </div>
    </div>
  )
}

function Logged({ entry, onOpenPL, onClose }) {
  return (
    <div style={{ padding: '6px 2px 4px', textAlign: 'center' }}>
      <div style={{ width: 52, height: 52, borderRadius: 999, margin: '4px auto 12px',
                    display: 'grid', placeItems: 'center', background: `${T.green}1F`,
                    border: `1px solid ${T.green}66` }}>
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke={T.green}
             strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 12.5l4.5 4.5L19 7.5" />
        </svg>
      </div>
      <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 22, color: T.white }}>
        Entry logged</div>
      <div style={{ color: T.muted, fontSize: 13.5, marginTop: 6, lineHeight: 1.5 }}>
        {entry.legs.length}-leg {TYPE_LABEL[entry.entry_type] || ''} · {money(entry.stake)} to
        pay {money(entry.stake * entry.payout_mult)}. The legs grade themselves as the
        results come in.
      </div>
      <button onClick={onOpenPL} style={{
        marginTop: 18, width: '100%', minHeight: 50, border: 'none', borderRadius: 13,
        background: T.green, color: '#000', cursor: 'pointer',
        fontFamily: T.cond, fontWeight: 800, fontSize: 16, letterSpacing: 1,
        textTransform: 'uppercase',
      }}>Open P/L</button>
      <button onClick={onClose} style={{ ...linkBtn, width: '100%', marginTop: 10, padding: 12 }}>
        Back to the boards</button>
    </div>
  )
}

// The side and the line are the member's — what they actually took, which is
// what the leg is graded at. Both start as the board's.
function LegRow({ leg, onSide, onLine, onRemove }) {
  const st = sideTone(leg.side)
  return (
    <div style={{ padding: '9px 6px 10px 12px', borderRadius: 12,
                  background: 'rgba(255,255,255,0.03)', border: `1px solid ${T.glassLine}`,
                  borderLeft: `3px solid ${st.tone}` }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <span style={{ flex: 1, minWidth: 0, fontFamily: T.cond, fontWeight: 800, fontSize: 16,
                       color: T.white, whiteSpace: 'nowrap', overflow: 'hidden',
                       textOverflow: 'ellipsis' }}>{leg.player}</span>
        <button onClick={onRemove} aria-label={`Remove ${leg.player} ${leg.prop}`} style={{
          minWidth: 36, minHeight: 32, border: 'none', background: 'transparent',
          color: T.muted2, cursor: 'pointer', fontSize: 20, lineHeight: 1, padding: 0,
        }}>×</button>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
        <span style={{ flex: 1, minWidth: 0, color: T.muted2, fontSize: 11.5,
                       whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {leg.sport.toUpperCase()} · {leg.prop}{leg.opponent ? ` · vs ${leg.opponent}` : ''}
        </span>
        <div role="group" aria-label="Side" style={{ display: 'flex', borderRadius: 9,
              overflow: 'hidden', border: `1px solid ${T.glassLine}`, flexShrink: 0 }}>
          {['OVER', 'UNDER'].map(s => {
            const on = leg.side === s
            const t = sideTone(s)
            return (
              <button key={s} onClick={() => onSide(s)} aria-pressed={on} style={{
                minHeight: 36, padding: '0 9px', border: 'none', cursor: 'pointer',
                background: on ? `rgba(${t.rgb},0.18)` : 'transparent',
                color: on ? t.tone : T.muted2, fontFamily: T.cond, fontWeight: 800,
                fontSize: 12, letterSpacing: 0.6,
              }}>{s}</button>
            )
          })}
        </div>
        <input aria-label={`${leg.player} ${leg.prop} line`} inputMode="decimal"
               value={leg.line}
               onChange={(e) => onLine(e.target.value.replace(/[^0-9.]/g, ''))}
               style={{ ...inputStyle, width: 66, height: 38, fontSize: 16, padding: '0 6px',
                        textAlign: 'center', flexShrink: 0 }} />
      </div>
    </div>
  )
}

function Field({ label, children }) {
  return (
    <div style={{ marginTop: 16 }}>
      <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 11, letterSpacing: 1.4,
                    textTransform: 'uppercase', color: T.muted2, marginBottom: 8 }}>{label}</div>
      {children}
    </div>
  )
}

function Chips({ options, value, onChange }) {
  return (
    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} disabled={o.disabled} onClick={() => onChange(o.key)}
                  aria-pressed={on} style={{
            minHeight: 40, padding: '0 16px', borderRadius: 999,
            cursor: o.disabled ? 'default' : 'pointer', opacity: o.disabled ? 0.4 : 1,
            border: `1px solid ${on ? `${T.green}88` : T.glassLine}`,
            background: on ? `linear-gradient(160deg, ${T.green}2E, ${T.green}12)`
              : 'rgba(255,255,255,0.035)',
            color: on ? T.green : T.muted, fontFamily: T.cond, fontWeight: 800,
            fontSize: 13.5, letterSpacing: 1, textTransform: 'uppercase',
          }}>{o.label}</button>
        )
      })}
    </div>
  )
}

function NumberField({ label, value, onChange, prefix, suffix, placeholder }) {
  return (
    <label style={{ display: 'block' }}>
      <span style={{ display: 'block', fontFamily: T.cond, fontWeight: 700, fontSize: 11,
                     letterSpacing: 1.4, textTransform: 'uppercase', color: T.muted2,
                     marginBottom: 8 }}>{label}</span>
      <span style={{ position: 'relative', display: 'block' }}>
        {prefix && <span style={affix('left')}>{prefix}</span>}
        <input inputMode="decimal" value={value ?? ''} placeholder={placeholder}
               onChange={(e) => onChange(e.target.value.replace(/[^0-9.]/g, ''))}
               style={{ ...inputStyle, paddingLeft: prefix ? 28 : 14,
                        paddingRight: suffix ? 30 : 14 }} />
        {suffix && <span style={affix('right')}>{suffix}</span>}
      </span>
    </label>
  )
}
