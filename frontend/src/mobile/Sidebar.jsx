import { T } from './theme'
import { Icon, memberTabs } from './BottomNav'
import { useAccess } from '../components/access'
import PlayerPhoto from './PlayerPhoto'
import { gameTime } from './games'
import { TeamMark } from './nflviz'

// ── THE DESKTOP SIDEBAR ──────────────────────────────────────────────────────
// Operator, 2026-10-21: the site should read as analysis, like the reference
// he sent — sports and today's games down the left, the work in the middle.
// Navigation, the three sports with how many props each has, then the games
// on the board for the chosen sport. Tapping a game narrows the board to it.
export const SIDEBAR_W = 248

const NAV = [
  { key: 'board', label: 'Props', icon: 'board' },
  { key: 'project', label: 'Projections', icon: 'project' },
  { key: 'picks', label: 'Picks', icon: 'picks' },
  { key: 'pl', label: 'P/L', icon: 'pl' },
  { key: 'research', label: 'Saved', icon: 'bookmark' },
  { key: 'players', label: 'Players', icon: 'players' },
]
const SPORTS = [
  { key: 'tennis', label: 'Tennis', icon: '🎾' },
  { key: 'nba', label: 'NBA', icon: '🏀' },
  { key: 'nfl', label: 'NFL', icon: '🏈' },
]

const sectionLabel = {
  fontFamily: T.cond, fontWeight: 700, fontSize: 10.5, letterSpacing: 1.6,
  textTransform: 'uppercase', color: T.muted2, padding: '14px 14px 6px',
}

export default function Sidebar({ tab, setTab, sport, setSport, counts = {}, games = [],
                                  activeGame, onGame }) {
  const photoSport = sport === 'tennis' ? 'tennis' : sport
  // Picks is for members (BottomNav.memberTabs, FREEZE_LOG 100).
  const { member } = useAccess()
  const nav = memberTabs(NAV, member)
  return (
    <aside style={{
      position: 'fixed', left: 0, top: 0, bottom: 0, width: SIDEBAR_W, zIndex: 60,
      background: '#0a0a0a', borderRight: `1px solid ${T.glassLine}`,
      display: 'flex', flexDirection: 'column',
    }}>
      <div style={{ padding: '16px 18px 8px' }}>
        {/* The wordmark cropped to its letters, as in the phone header. */}
        <img src="/baseline-wordmark.png" alt="Baseline" style={{ height: 26, display: 'block' }} />
      </div>

      <nav style={{ padding: '6px 8px' }}>
        {nav.map(n => {
          const on = tab === n.key
          return (
            <button key={n.key} onClick={() => setTab(n.key)} style={{
              display: 'flex', alignItems: 'center', gap: 11, width: '100%', minHeight: 38,
              padding: '0 10px', borderRadius: 9, border: 'none', cursor: 'pointer', textAlign: 'left',
              background: on ? 'rgba(0,230,118,0.10)' : 'transparent',
              color: on ? T.green : T.muted, fontFamily: T.font, fontSize: 13.5, fontWeight: on ? 700 : 500,
            }}>
              <span style={{ transform: 'scale(0.82)', display: 'inline-flex' }}><Icon name={n.icon} active={on} /></span>
              {n.label}
            </button>
          )
        })}
      </nav>

      <div style={sectionLabel}>Sports</div>
      <div style={{ padding: '0 8px' }}>
        {SPORTS.map(s => {
          const on = sport === s.key
          return (
            <button key={s.key} onClick={() => setSport(s.key)} style={{
              display: 'flex', alignItems: 'center', gap: 10, width: '100%', minHeight: 36,
              padding: '0 10px', borderRadius: 9, border: 'none', cursor: 'pointer', textAlign: 'left',
              background: on ? 'rgba(255,255,255,0.06)' : 'transparent',
              color: on ? T.white : T.muted, fontFamily: T.font, fontSize: 13.5, fontWeight: on ? 700 : 500,
            }}>
              <span style={{ width: 18, textAlign: 'center' }}>{s.icon}</span>
              <span style={{ flex: 1 }}>{s.label}</span>
              {counts[s.key] ? (
                <span style={{ fontSize: 11, color: on ? T.green : T.muted2, fontVariantNumeric: 'tabular-nums' }}>
                  {counts[s.key]}
                </span>
              ) : null}
            </button>
          )
        })}
      </div>

      <div style={{ ...sectionLabel, display: 'flex', alignItems: 'center' }}>
        <span style={{ flex: 1 }}>{sport === 'tennis' ? 'Matches' : 'Games'}</span>
        {activeGame && activeGame !== 'All' ? (
          <button onClick={() => onGame?.(null)} style={{
            background: 'transparent', border: 'none', color: T.green, cursor: 'pointer',
            fontFamily: T.cond, fontWeight: 700, fontSize: 10.5, letterSpacing: 1.2,
          }}>CLEAR</button>
        ) : null}
      </div>
      <div className="no-scrollbar" style={{ flex: 1, overflowY: 'auto', padding: '0 8px 16px' }}>
        {!games.length ? (
          <div style={{ color: T.muted2, fontSize: 12, padding: '4px 10px' }}>Nothing on the board yet.</div>
        ) : games.map(g => {
          const on = activeGame === g.key
          return (
            <button key={g.key} onClick={() => onGame?.(g)} style={{
              display: 'block', width: '100%', textAlign: 'left', cursor: 'pointer',
              padding: '9px 10px', marginBottom: 6, borderRadius: 10,
              background: on ? 'rgba(0,230,118,0.08)' : 'rgba(255,255,255,0.025)',
              border: `1px solid ${on ? `${T.green}66` : T.glassLine}`,
            }}>
              <div style={{ color: T.muted2, fontSize: 10.5, fontWeight: 600 }}>
                {gameTime(g.start || g.startTs) || (g.slate || '')}
              </div>
              {sport !== 'tennis' && /\s@\s/.test(g.label || '') ? (
                <div style={{ marginTop: 5 }}>
                  {String(g.label).split(/\s@\s/).map(abbr => abbr.trim()).map(abbr => (
                    <div key={abbr} style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 3 }}>
                      <TeamMark abbr={abbr} size={20} sport={sport} />
                      <span style={{ color: T.white, fontSize: 13, fontWeight: 700 }}>{abbr}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div style={{ color: T.white, fontSize: 12.5, fontWeight: 700, marginTop: 2, lineHeight: 1.3,
                              overflow: 'hidden', textOverflow: 'ellipsis' }}>{g.label}</div>
              )}
              <div style={{ display: 'flex', alignItems: 'center', marginTop: 6 }}>
                {g.players.slice(0, 4).map((p, i) => (
                  <span key={p.name} style={{ marginLeft: i ? -6 : 0, borderRadius: 999,
                                              boxShadow: '0 0 0 2px #0a0a0a', display: 'inline-flex' }}>
                    <PlayerPhoto name={p.name} size={22} ring={false} sport={photoSport} />
                  </span>
                ))}
                <span style={{ marginLeft: 8, color: T.muted2, fontSize: 10.5 }}>
                  {g.props} prop{g.props === 1 ? '' : 's'}
                </span>
              </div>
            </button>
          )
        })}
      </div>
    </aside>
  )
}
