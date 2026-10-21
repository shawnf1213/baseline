import { T } from './theme'
import { useAccess } from '../components/access'
import TrialButton from './TrialButton'

// ── THE TOP BAR (desktop) ────────────────────────────────────────────────────
// Search across the chosen sport, the book, and the account — the controls the
// board used to carry inside itself, lifted to where an analysis site keeps
// them. Typing opens the Search page with the query.
const BOOKS = [{ key: 'prizepicks', label: 'PrizePicks' }, { key: 'underdog', label: 'Underdog' }]

export default function TopBar({ query, onQuery, book, setBook, onAccount, sportLabel }) {
  const { member } = useAccess()
  return (
    <div style={{
      position: 'sticky', top: 0, zIndex: 50, display: 'flex', alignItems: 'center', gap: 12,
      padding: '10px 24px', background: 'rgba(7,7,7,0.92)', borderBottom: `1px solid ${T.glassLine}`,
      backdropFilter: 'blur(8px)', WebkitBackdropFilter: 'blur(8px)',
    }}>
      <label style={{ position: 'relative', flex: '1 1 auto', maxWidth: 560 }}>
        <span style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', display: 'inline-flex' }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={T.muted2} strokeWidth="2"
               strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" /></svg>
        </span>
        <input value={query} onChange={e => onQuery(e.target.value)}
               placeholder={`Search ${sportLabel || ''} players`.replace(/\s+/g, ' ')}
               aria-label="Search players"
               style={{ width: '100%', height: 38, boxSizing: 'border-box', padding: '0 12px 0 36px',
                        borderRadius: 10, background: 'rgba(255,255,255,0.04)',
                        border: `1px solid ${T.glassLine}`, color: T.white, fontSize: 14, fontFamily: T.font }} />
      </label>
      <div style={{ flex: 1 }} />
      <div role="group" aria-label="Book" style={{ display: 'flex', gap: 3, padding: 3, borderRadius: 999,
                                                  background: 'rgba(255,255,255,0.03)', border: `1px solid ${T.glassLine}` }}>
        {BOOKS.map(b => {
          const on = b.key === book
          return (
            <button key={b.key} onClick={() => setBook(b.key)} aria-pressed={on} style={{
              minHeight: 30, padding: '0 12px', borderRadius: 999, cursor: 'pointer',
              border: on ? `1px solid ${T.green}55` : '1px solid transparent',
              background: on ? `${T.green}1C` : 'transparent', color: on ? T.green : T.muted2,
              fontFamily: T.cond, fontWeight: 800, fontSize: 12, letterSpacing: 1, textTransform: 'uppercase',
            }}>{b.label}</button>
          )
        })}
      </div>
      {member ? (
        <button onClick={onAccount} aria-label="Account and subscription" style={{
          width: 34, height: 34, borderRadius: 999, display: 'grid', placeItems: 'center', cursor: 'pointer',
          background: 'transparent', border: `1px solid ${T.glassLine}`, color: T.muted, padding: 0,
        }}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
               strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" />
          </svg>
        </button>
      ) : <TrialButton />}
    </div>
  )
}

// ── PROP TABS ────────────────────────────────────────────────────────────────
// The prop types on the board for this sport, one tap each, like the
// reference's Points / Assists / Rebounds row. "All" first.
export function PropTabs({ options = [], value = 'All', onChange, sticky = true, top = 59, pad = '8px 24px' }) {
  const all = [{ key: 'All', label: 'All props' }, ...options]
  return (
    <div className="no-scrollbar" style={{
      ...(sticky ? { position: 'sticky', top, zIndex: 40 } : null),
      display: 'flex', gap: 4, overflowX: 'auto', padding: pad,
      background: 'rgba(7,7,7,0.92)', borderBottom: `1px solid ${T.glassLine}`,
    }}>
      {all.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} onClick={() => onChange(o.key)} aria-pressed={on} style={{
            flexShrink: 0, minHeight: 32, padding: '0 13px', borderRadius: 8, cursor: 'pointer',
            border: 'none', whiteSpace: 'nowrap',
            background: on ? 'rgba(255,255,255,0.10)' : 'transparent',
            color: on ? T.white : T.muted, fontFamily: T.font, fontSize: 13, fontWeight: on ? 700 : 500,
            boxShadow: on ? `inset 0 -2px 0 ${T.green}` : 'none',
          }}>{o.label}</button>
        )
      })}
    </div>
  )
}
