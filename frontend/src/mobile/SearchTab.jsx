import { useEffect, useState } from 'react'
import { T } from './theme'
import { Spinner, Empty, SectionLabel, PageTitle, PersonRow,
         GlassTabs } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { TeamMark } from './nflviz'
import { usePlayerSearch } from '../hooks/usePlayerSearch'
import { searchNflPlayers, searchNbaPlayers } from '../utils/api'
import { SPORT_TABS } from './teamdata'
import { useRecentPlayers } from './useRecent'

// Any player in the selected sport — tennis through the Sofascore search,
// NFL and NBA through the same indexes the Discord autocompletes use. The
// search field was tennis-only (operator, 2026-10-12).
export default function SearchTab({ onOpenPlayer, sport = 'tennis', setSport, initialQuery = '' }) {
  const [tour, setTour] = useState('ATP')
  const tennis = usePlayerSearch(tour)
  const team = useTeamSearch(sport)
  const { list: recentAll, push, clear } = useRecentPlayers()
  const recent = recentAll.filter(p => (p.sport || 'tennis') === sport)

  const isTennis = sport === 'tennis'
  const query = isTennis ? tennis.query : team.query
  const setQuery = isTennis ? tennis.setQuery : team.setQuery
  const loading = isTennis ? tennis.loading : team.loading
  const error = isTennis ? tennis.error : team.error
  const results = isTennis ? tennis.results : team.results
  const minChars = isTennis ? 3 : 2

  // The desktop top bar types here (2026-10-21): its query lands in this
  // sport's search box.
  useEffect(() => {
    if (initialQuery) setQuery(initialQuery)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuery, isTennis])

  const openTennis = (p) => {
    const t = p.gender === 'F' ? 'WTA' : p.gender === 'M' ? 'ATP' : (p.tour || tour)
    push({ id: p.id, name: p.name, currentRank: p.currentRank, tour: t })
    onOpenPlayer({ name: p.name, id: p.id, tour: t, currentRank: p.currentRank })
  }
  const openTeam = (p) => {
    push({ name: p.name, team: p.team, sport })
    onOpenPlayer({ sport, name: p.name, team: p.team, position: p.position })
  }

  return (
    <div>
      <PageTitle>Search</PageTitle>

      <GlassTabs value={sport} onChange={k => setSport?.(k)}
                 style={{ marginBottom: T.s2 }} options={SPORT_TABS} />

      {isTennis ? (
        <GlassTabs value={tour} onChange={setTour} style={{ marginBottom: T.s3 }}
                   options={[{ key: 'ATP', label: 'ATP' },
                             { key: 'WTA', label: 'WTA' }]} />
      ) : <div style={{ height: T.s2 }} />}

      <div style={{ position: 'relative', marginBottom: 18 }}>
        <span style={{ position: 'absolute', left: 14, top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none' }}>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke={T.muted} strokeWidth="2" strokeLinecap="round"><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" /></svg>
        </span>
        <input
          autoFocus
          value={query}
          onChange={e => setQuery(e.target.value)}
          placeholder={isTennis ? 'Search any player…' : `Search any ${sport.toUpperCase()} player…`}
          style={{
            width: '100%', minHeight: 50, padding: '0 16px 0 42px',
            background: 'rgba(255,255,255,0.04)',
            border: `1px solid ${T.glassLine}`, borderRadius: T.r2,
            color: T.white, fontSize: 16, outline: 'none', boxSizing: 'border-box',
          }}
          onFocus={e => e.target.style.border = `1px solid ${T.green}`}
          onBlur={e => e.target.style.border = `1px solid ${T.glassLine}`}
        />
      </div>

      {loading && <div style={{ display: 'flex', justifyContent: 'center', padding: 28 }}><Spinner /></div>}
      {error && <div style={{ color: T.red, fontSize: 13.5, textAlign: 'center', padding: '10px 16px', lineHeight: 1.5 }}>{error}</div>}

      {query.length >= minChars && !loading && !error && !results.length && (
        <Empty icon="🔍" title="No players found"
               hint={isTennis ? 'Try a different spelling or the other tour.' : 'Try a different spelling.'} />
      )}

      {!!results.length && results.map((p, i) => (
        isTennis
          ? <PlayerRow key={p.id} p={p} index={i} onClick={() => openTennis(p)} />
          : <TeamPlayerRow key={`${p.name}|${p.team}`} p={p} sport={sport} index={i}
                           onClick={() => openTeam(p)} />
      ))}

      {query.length < minChars && (
        <>
          {recent.length > 0 ? (
            <>
              <SectionLabel right={<button onClick={clear} style={{ background: 'transparent', border: 'none', color: T.muted, fontFamily: T.cond, fontWeight: 700, fontSize: 11, letterSpacing: 1, textTransform: 'uppercase', cursor: 'pointer' }}>Clear</button>}>Recent</SectionLabel>
              {recent.map((p, i) => (
                isTennis
                  ? <PlayerRow key={p.id || p.name} p={p} index={i}
                               onClick={() => { push(p); onOpenPlayer({ name: p.name, id: p.id, tour: p.tour, currentRank: p.currentRank }) }} />
                  : <TeamPlayerRow key={p.name} p={p} sport={sport} index={i}
                                   onClick={() => openTeam(p)} />
              ))}
            </>
          ) : (
            <Empty icon={isTennis ? '🎾' : sport === 'nfl' ? '🏈' : '🏀'}
                   title="Find a player"
                   hint={isTennis
                     ? 'Search by name to open their research dashboard — form, surface splits and hit rates.'
                     : 'Search by name to open their game log, the props priced on them and their history against the opponent.'} />
          )}
        </>
      )}
    </div>
  )
}

function PlayerRow({ p, onClick, index = 0 }) {
  return (
    <PersonRow index={index} onClick={onClick} name={p.name}
      photo={<PlayerPhoto id={p.id} name={p.name} size={44} />}
      meta={[p.currentRank ? `Rank #${p.currentRank}` : (p.tour || ''),
             p.countryAcr].filter(Boolean).join(' · ')} />
  )
}

function TeamPlayerRow({ p, sport, onClick, index = 0 }) {
  return (
    <PersonRow index={index} onClick={onClick} name={p.name}
      photo={sport === 'nfl'
        ? <TeamMark abbr={p.team} size={44} />
        : <PlayerPhoto id={null} name={p.name} size={44} sport="nba" />}
      meta={[p.position, p.team,
             p.games != null ? `${p.games} games` : ''].filter(Boolean).join(' · ')} />
  )
}

// NFL and NBA search, debounced, against /api/nfl/search and /api/nba/search.
// Two characters, because team searches are local to the backend and answer
// in microseconds; the tennis one goes to Sofascore and waits for three.
function useTeamSearch(sport) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => { setQuery(''); setResults([]) }, [sport])

  useEffect(() => {
    if (sport === 'tennis' || query.trim().length < 2) {
      setResults([]); setLoading(false); return undefined
    }
    let alive = true
    setLoading(true); setError(null)
    const t = setTimeout(() => {
      (sport === 'nfl'
        ? searchNflPlayers(query.trim()).then(d => (d?.players || []).map(p => ({
            name: p.name, team: p.team || '', position: p.position || '' })))
        : searchNbaPlayers(query.trim()).then(d => (Array.isArray(d) ? d : []).map(p => ({
            name: p.name, team: p.team || '', games: p.games ?? null }))))
        .then(r => { if (alive) setResults(r) })
        .catch(() => { if (alive) { setResults([]); setError('Search failed — try again.') } })
        .finally(() => { if (alive) setLoading(false) })
    }, 250)
    return () => { alive = false; clearTimeout(t) }
  }, [query, sport])

  return { query, setQuery, results, loading, error }
}
