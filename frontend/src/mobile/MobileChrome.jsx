import { T, SAFE_TOP } from './theme'
import PlayerPhoto from './PlayerPhoto'
import { TeamMark } from './nflviz'
import { gameTime } from './games'
import { useAccess } from '../components/access'
import TrialButton from './TrialButton'

// ── THE PHONE FRAME (operator, 2026-10-21: "im happy with the website layout
// and would like to make the changes for mobile") ───────────────────────────
// The desktop sidebar and top bar, folded for a phone: a slim header with
// search and the account, the sports with their counts and the book, and
// today's games as a strip to swipe — tap one to narrow the board to it.

const iconBtn = {
  width: 34, height: 34, borderRadius: 999, display: 'grid', placeItems: 'center', cursor: 'pointer',
  background: 'transparent', border: `1px solid ${T.glassLine}`, color: T.muted, padding: 0, flexShrink: 0,
}

export function MobileHeader({ onSearch, onAccount }) {
  const { member } = useAccess()
  return (
    <header style={{
      position: 'sticky', top: 0, zIndex: 50, paddingTop: SAFE_TOP,
      background: 'rgba(7,7,7,0.94)', borderBottom: `1px solid ${T.glassLine}`,
      backdropFilter: 'blur(8px)', WebkitBackdropFilter: 'blur(8px)',
    }}>
      {/* 50px ROW, border-box (index.css), so the 34px buttons sit inside it
          rather than across the rule: the row was 30px including its padding,
          and the buttons hung over the line (operator, 2026-10-21). With the
          1px rule this is the 51px the sticky prop tabs are pinned under. */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '0 14px', height: 50 }}>
        {/* The wordmark cropped to its letters: the full logo file is mostly
            transparent margin, so at this height "BASELINE" drew ~6px tall. */}
        <img src="/baseline-wordmark.png" alt="Baseline"
             style={{ height: 28, maxWidth: 'calc(100vw - 210px)', objectFit: 'contain',
                      objectPosition: 'left center', display: 'block' }} />
        <span style={{ flex: 1 }} />
        <button onClick={onSearch} aria-label="Search players" style={iconBtn}>
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
               strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" /></svg>
        </button>
        {member ? (
          <button onClick={onAccount} aria-label="Account and subscription" style={iconBtn}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                 strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" />
            </svg>
          </button>
        ) : <TrialButton />}
      </div>
    </header>
  )
}

const SPORTS = [
  { key: 'tennis', label: 'Tennis', icon: '🎾' },
  { key: 'nba', label: 'NBA', icon: '🏀' },
  { key: 'nfl', label: 'NFL', icon: '🏈' },
]
const BOOKS = [{ key: 'prizepicks', label: 'PP' }, { key: 'underdog', label: 'UD' }]

export function SportBar({ sport, setSport, counts = {}, book, setBook }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10 }}>
      <div className="no-scrollbar" style={{ display: 'flex', gap: 6, overflowX: 'auto', flex: 1, minWidth: 0 }}>
        {SPORTS.map(s => {
          const on = s.key === sport
          return (
            <button key={s.key} onClick={() => setSport(s.key)} aria-pressed={on} style={{
              flexShrink: 0, display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 34, padding: '0 11px',
              borderRadius: 999, cursor: 'pointer', whiteSpace: 'nowrap',
              border: `1px solid ${on ? `${T.green}66` : T.glassLine}`,
              background: on ? 'rgba(0,230,118,0.10)' : 'rgba(255,255,255,0.03)',
              color: on ? T.white : T.muted, fontSize: 13, fontWeight: on ? 700 : 500,
            }}>
              <span>{s.icon}</span>{s.label}
              {counts[s.key] ? <span style={{ color: on ? T.green : T.muted2, fontSize: 11 }}>{counts[s.key]}</span> : null}
            </button>
          )
        })}
      </div>
      <div role="group" aria-label="Book" style={{ display: 'flex', gap: 2, padding: 2, borderRadius: 999, flexShrink: 0,
                                                  background: 'rgba(255,255,255,0.03)', border: `1px solid ${T.glassLine}` }}>
        {BOOKS.map(b => {
          const on = b.key === book
          return (
            <button key={b.key} onClick={() => setBook(b.key)} aria-pressed={on}
                    aria-label={b.key === 'prizepicks' ? 'PrizePicks' : 'Underdog'} style={{
              minHeight: 30, minWidth: 38, padding: '0 8px', borderRadius: 999, cursor: 'pointer',
              border: on ? `1px solid ${T.green}55` : '1px solid transparent',
              background: on ? `${T.green}1C` : 'transparent', color: on ? T.green : T.muted2,
              fontFamily: T.cond, fontWeight: 800, fontSize: 12, letterSpacing: 1,
            }}>{b.label}</button>
          )
        })}
      </div>
    </div>
  )
}

export function GameStrip({ sport, games = [], activeGame, onGame }) {
  if (!games.length) return null
  const photoSport = sport === 'tennis' ? 'tennis' : sport
  return (
    <div className="no-scrollbar" style={{ display: 'flex', gap: 8, overflowX: 'auto', margin: '0 -16px 12px',
                                           padding: '0 16px' }}>
      {games.map(g => {
        const on = activeGame === g.key
        const teams = sport !== 'tennis' && /\s@\s/.test(g.label || '')
          ? String(g.label).split(/\s@\s/).map(x => x.trim()) : null
        return (
          <button key={g.key} onClick={() => onGame?.(on ? null : g)} aria-pressed={on} style={{
            flexShrink: 0, width: teams ? 128 : 170, textAlign: 'left', cursor: 'pointer', padding: '8px 10px',
            borderRadius: 12, background: on ? 'rgba(0,230,118,0.08)' : '#0f0f0f',
            border: `1px solid ${on ? `${T.green}66` : T.glassLine}`,
          }}>
            <div style={{ color: T.muted2, fontSize: 10.5, fontWeight: 600, whiteSpace: 'nowrap' }}>
              {gameTime(g.start || g.startTs) || g.slate || ''}
            </div>
            {teams ? teams.map(abbr => (
              <div key={abbr} style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 4 }}>
                <TeamMark abbr={abbr} size={18} sport={sport} />
                <span style={{ color: T.white, fontSize: 12.5, fontWeight: 700 }}>{abbr}</span>
              </div>
            )) : (
              <div style={{ color: T.white, fontSize: 12, fontWeight: 700, marginTop: 3, lineHeight: 1.3,
                            display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>
                {g.label}</div>
            )}
            <div style={{ display: 'flex', alignItems: 'center', marginTop: 6 }}>
              {g.players.slice(0, 3).map((p, i) => (
                <span key={p.name} style={{ marginLeft: i ? -6 : 0, borderRadius: 999, boxShadow: '0 0 0 2px #0f0f0f',
                                            display: 'inline-flex' }}>
                  <PlayerPhoto name={p.name} size={18} ring={false} sport={photoSport} />
                </span>
              ))}
              <span style={{ marginLeft: 6, color: T.muted2, fontSize: 10.5 }}>{g.props}</span>
            </div>
          </button>
        )
      })}
    </div>
  )
}
