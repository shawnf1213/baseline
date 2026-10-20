import { useMemo } from 'react'
import { T } from './theme'
import { Spinner, Empty, SectionLabel, PageTitle, PersonRow, GlassTabs } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { TeamMark } from './nflviz'
import { boardPlayers, mergedBoardRows } from './data'
import { SPORT_TABS, teamBoardPlayers, etWeekday } from './teamdata'
import { useRecentPlayers } from './useRecent'

// Everyone on the live board, for the sport selected — the same switch the
// Boards tab draws. This was tennis-only (operator, 2026-10-12: "players tab
// on the app does not cater to NFL or NBA at all"); NFL and NBA read the
// board the bot published and open their own sheets.
export default function PlayersTab({ boards, loading, onOpenPlayer,
                                     sport = 'tennis', setSport, teamData }) {
  // Both books — a player appearing only on Underdog belongs on this list.
  const players = useMemo(() => boardPlayers(mergedBoardRows(boards)), [boards])
  const board = boards?.prizepicks || boards?.underdog
  const { list: recentAll } = useRecentPlayers()
  const recent = recentAll.filter(p => (p.sport || 'tennis') === sport)

  const team = teamData?.[sport] || {}
  const teamPlayers = useMemo(
    () => (sport === 'tennis' ? [] : teamBoardPlayers(team.rows || [])),
    [sport, team.rows])
  const teamLoading = sport !== 'tennis' && team.rows == null && !team.error

  const PropCount = ({ n }) => (
    /* The prop count is why this player is on this list, so it is a figure
       rather than a clause buried in the metadata line. */
    <div style={{ textAlign: 'right', flexShrink: 0, marginRight: 2 }}>
      <div style={{ fontSize: 17, fontWeight: 800, color: T.green,
                    lineHeight: 1 }}>{n}</div>
      <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9,
                    letterSpacing: 1, color: T.muted2 }}>
        {n === 1 ? 'PROP' : 'PROPS'}
      </div>
    </div>
  )

  return (
    <div>
      <PageTitle>Players</PageTitle>

      <GlassTabs value={sport} onChange={k => setSport?.(k)}
                 style={{ marginBottom: T.s3 }} options={SPORT_TABS} />

      {recent.length > 0 && (
        <>
          <SectionLabel>Recently Viewed</SectionLabel>
          <div className="no-scrollbar" style={{ display: 'flex', gap: 10, overflowX: 'auto', paddingBottom: 6, marginBottom: 18 }}>
            {recent.map(p => (
              <div key={p.id || p.name}
                onClick={() => onOpenPlayer(sport === 'tennis'
                  ? { name: p.name, id: p.id, tour: p.tour, currentRank: p.currentRank }
                  : { sport, name: p.name, team: p.team })}
                style={{ flex: '0 0 auto', width: 78, textAlign: 'center',
                         cursor: 'pointer', WebkitTapHighlightColor: 'transparent' }}>
                <div style={{ display: 'flex', justifyContent: 'center' }}>
                  {sport === 'nfl'
                    ? <TeamMark abbr={p.team} size={54} />
                    : <PlayerPhoto id={p.id} name={p.name} size={54}
                                   sport={sport === 'nba' ? 'nba' : 'tennis'} />}
                </div>
                <div style={{ color: T.white, fontSize: 11.5, marginTop: 6, lineHeight: 1.2, overflow: 'hidden', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}>{p.name}</div>
              </div>
            ))}
          </div>
        </>
      )}

      {sport === 'tennis' ? (
        <>
          <SectionLabel right={board?.date && <span style={{ color: T.muted2, fontSize: 11 }}>{board.isToday ? 'today' : 'latest slate'}</span>}>
            On the Board
          </SectionLabel>

          {loading && <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><Spinner size={26} /></div>}

          {!loading && !players.length && (
            <Empty icon="🎾" title="No players on the board yet"
              hint="The slate populates after the evening update. Use Search to open any player now." />
          )}

          <div className="baseline-cols">
          {!loading && players.map((p, i) => (
            <PersonRow key={p.player} index={i}
              name={p.player}
              photo={<PlayerPhoto id={null} name={p.player} size={44} />}
              meta={[p.surface, p.tour].filter(Boolean).join(' · ')}
              right={<PropCount n={p.props} />}
              onClick={() => onOpenPlayer({ name: p.player, tour: p.tour })} />
          ))}
          </div>
        </>
      ) : (
        <>
          <SectionLabel right={teamPlayers.length
            ? <span style={{ color: T.muted2, fontSize: 11 }}>{teamPlayers.length} players</span>
            : null}>
            On the Board
          </SectionLabel>

          {teamLoading && <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><Spinner size={26} /></div>}

          {!teamLoading && !teamPlayers.length && (
            <Empty icon={sport === 'nfl' ? '🏈' : '🏀'}
              title={`No ${sport.toUpperCase()} players on the board yet`}
              hint="Players appear here as soon as the next board is priced. Use Search to open any player now." />
          )}

          <div className="baseline-cols">
          {!teamLoading && teamPlayers.map((p, i) => {
            const day = etWeekday(p.kickoff)
            return (
              <PersonRow key={p.player} index={i}
                name={p.player}
                photo={sport === 'nfl'
                  ? <TeamMark abbr={p.team} size={44} />
                  : <PlayerPhoto id={null} name={p.player} size={44} sport="nba" />}
                meta={[p.team, p.opponent ? `vs ${p.opponent}` : '',
                       day, p.posted ? '⭐' : ''].filter(Boolean).join(' · ')}
                right={<PropCount n={p.props} />}
                onClick={() => onOpenPlayer({ sport, name: p.player, team: p.team,
                                              slate_date: p.slate_date })} />
            )
          })}
          </div>
        </>
      )}
    </div>
  )
}
