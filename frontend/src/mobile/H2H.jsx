import { useEffect, useState } from 'react'
import { T } from './theme'
import { Card, Spinner } from './bits'
import { GameLogChart, HitRing, FormStrip } from './viz'
import { TeamMark } from './nflviz'
import { fetchNflH2h, fetchNflHistory, fetchNbaH2h, fetchNbaHistory } from '../utils/api'
import { propLabelFor } from './teamdata'

// ── HEAD TO HEAD, FOR THE TEAM SPORTS ────────────────────────────────────────
// The tennis player page has always answered two questions the NFL and NBA
// cards could not: how have these two met before, and how has THIS player
// done against THIS opponent. Both now have endpoints (/api/{sport}/h2h and
// /api/{sport}/history) that read three NFL seasons / two NBA seasons, and
// these two blocks render them on the projection card and the player sheet.
//
// NUMBERS, NEVER A SENTENCE. The operator removed every line of explanatory
// prose from the cards on 2026-10-12; these say what happened and nothing
// about what to make of it.

const fmt = (v, nd = 1) => (typeof v === 'number' ? v.toFixed(nd) : '—')

const Label = ({ children, right }) => (
  <div style={{ display: 'flex', alignItems: 'baseline', gap: 8,
                marginBottom: 8 }}>
    <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11,
                   letterSpacing: 1.2, textTransform: 'uppercase',
                   color: T.muted, flex: 1 }}>{children}</span>
    {right ? <span style={{ fontSize: 11.5, color: T.muted2 }}>{right}</span> : null}
  </div>
)

// ── THE TWO CLUBS ────────────────────────────────────────────────────────────
// Record between them and the last few scores, from the player's team's side.
export function H2HBlock({ sport, team, opponent, style }) {
  const [d, setD] = useState(undefined)   // undefined = loading
  // Ten most recent meetings by default; divisional rivals have fifty-odd
  // since 1999 and the whole list is one tap away rather than a wall.
  const [all, setAll] = useState(false)
  useEffect(() => {
    let alive = true
    setD(undefined); setAll(false)
    if (!team || !opponent) { setD(null); return undefined }
    ;(sport === 'nba' ? fetchNbaH2h(team, opponent) : fetchNflH2h(team, opponent))
      .then(r => { if (alive) setD(r && r.ready !== false ? r : null) })
      .catch(() => { if (alive) setD(null) })
    return () => { alive = false }
  }, [sport, team, opponent])

  if (!team || !opponent) return null
  if (d === undefined) {
    return (
      <Card style={{ padding: 13, marginBottom: 9, ...style }}>
        <Label>Head to head</Label>
        <Spinner size={16} />
      </Card>
    )
  }
  const meetings = (d && d.meetings) || []
  const aw = d ? d.a_wins || 0 : 0
  const bw = d ? d.b_wins || 0 : 0
  const ties = d ? d.ties || 0 : 0
  const total = aw + bw + ties
  const tone = aw > bw ? T.green : aw < bw ? T.red : T.muted
  return (
    <Card style={{ padding: 13, marginBottom: 9, ...style }}>
      <Label right={total ? `${total} ${total === 1 ? 'meeting' : 'meetings'}` : ''}>
        Head to head
      </Label>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1,
                      minWidth: 0 }}>
          <TeamMark abbr={team} size={34} sport={sport} />
          <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 13,
                         letterSpacing: 0.8, color: T.white }}>{team}</span>
        </div>
        <div style={{ textAlign: 'center' }}>
          <div style={{ fontSize: 26, fontWeight: 800, color: tone,
                        lineHeight: 1, fontVariantNumeric: 'tabular-nums',
                        letterSpacing: -0.5 }}>
            {total ? `${aw}–${bw}${ties ? `–${ties}` : ''}` : '—'}
          </div>
          <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9,
                        letterSpacing: 1.2, color: T.muted2, marginTop: 3 }}>
            {sport === 'nba' ? 'LAST TWO SEASONS' : `SINCE ${(d && d.since) || 1999}`}
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1,
                      minWidth: 0, justifyContent: 'flex-end' }}>
          <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 13,
                         letterSpacing: 0.8, color: T.white }}>{opponent}</span>
          <TeamMark abbr={opponent} size={34} sport={sport} />
        </div>
      </div>

      {meetings.length ? (
        <div style={{ marginTop: 10, paddingTop: 8,
                      borderTop: `1px solid ${T.border}` }}>
          {[...meetings].reverse().slice(0, all ? meetings.length : 10).map((m, i) => {
            // Scores from the player's team's side, whoever was home.
            let mine, theirs, won, when
            if (sport === 'nba') {
              mine = m.a_pts; theirs = m.b_pts; won = m.winner === team
              when = `${m.date || ''}${m.home ? ' · home' : ' · away'}`
            } else {
              const home = m.home === team
              mine = home ? m.home_score : m.away_score
              theirs = home ? m.away_score : m.home_score
              won = m.winner === team
              const gt = m.game_type && m.game_type !== 'REG' ? ` ${m.game_type}` : ''
              when = `${m.season} wk ${m.week}${gt}${home ? ' · home' : ' · away'}`
            }
            const tn = m.winner == null ? T.muted2 : won ? T.green : T.red
            return (
              <div key={i} style={{
                display: 'flex', alignItems: 'center', gap: 10,
                padding: '5px 2px', fontSize: 12.5,
                background: i % 2 ? 'rgba(255,255,255,0.018)' : 'transparent',
              }}>
                <span style={{ width: 18, height: 18, borderRadius: 5,
                               display: 'flex', alignItems: 'center',
                               justifyContent: 'center', fontSize: 9.5,
                               fontWeight: 800, color: tn, background: `${tn}22`,
                               border: `1px solid ${tn}66`, flexShrink: 0 }}>
                  {m.winner == null ? 'T' : won ? 'W' : 'L'}
                </span>
                <span style={{ color: T.muted2, fontSize: 11, flex: 1,
                               whiteSpace: 'nowrap', overflow: 'hidden',
                               textOverflow: 'ellipsis' }}>{when}</span>
                <span style={{ color: T.white, fontWeight: 800,
                               fontVariantNumeric: 'tabular-nums' }}>
                  {mine ?? '—'}<span style={{ color: T.muted2, fontWeight: 500 }}>–</span>{theirs ?? '—'}
                </span>
              </div>
            )
          })}
          {meetings.length > 10 ? (
            <button onClick={() => setAll(v => !v)} style={{
              width: '100%', minHeight: 36, marginTop: 4, background: 'transparent',
              border: 'none', borderTop: `1px solid ${T.border}`,
              color: T.muted, fontFamily: T.cond, fontWeight: 700, fontSize: 11,
              letterSpacing: 1, textTransform: 'uppercase', cursor: 'pointer',
            }}>{all ? 'Show less' : `All ${meetings.length} meetings`}</button>
          ) : null}
        </div>
      ) : (
        <div style={{ color: T.muted2, fontSize: 11.5, marginTop: 8 }}>
          No meetings on record.
        </div>
      )}
    </Card>
  )
}

// ── THE PLAYER AGAINST THIS OPPONENT ─────────────────────────────────────────
// Every game he has played against them in the window, charted against the
// line, with the hit count on OUR side and his average in those games beside
// his average overall. `lean` decides which side counts as a hit.
export function VsOpponentBlock({ sport, player, opponent, prop, line, lean, style }) {
  const [d, setD] = useState(undefined)
  useEffect(() => {
    let alive = true
    setD(undefined)
    if (!player || !opponent) { setD(null); return undefined }
    const ln = typeof line === 'number' ? line : undefined
    ;(sport === 'nba'
      ? fetchNbaHistory(player, opponent, prop, ln)
      : fetchNflHistory(player, opponent, prop, ln))
      .then(r => { if (alive) setD(r && r.ready !== false ? r : null) })
      .catch(() => { if (alive) setD(null) })
    return () => { alive = false }
  }, [sport, player, opponent, prop, line])

  if (!player || !opponent) return null
  const label = propLabelFor(sport, prop)
  if (d === undefined) {
    return (
      <Card style={{ padding: 13, marginBottom: 9, ...style }}>
        <Label>{player} vs {opponent}</Label>
        <Spinner size={16} />
      </Card>
    )
  }
  const games = (d && d.games) || []
  const played = games
    .filter(g => typeof g.value === 'number')
    .map(g => ({ v: g.value, opp: g.opponent,
                 wk: sport === 'nba' ? (g.game_date || '').slice(5) : g.week,
                 when: sport === 'nba' ? g.game_date : `${g.season} wk ${g.week}`,
                 g }))
  const under = String(lean || '').toUpperCase() === 'UNDER'
  const ln = typeof line === 'number' ? line : null
  const hits = ln == null ? null
    : played.filter(p => (under ? p.v < ln : p.v > ln)).length
  const mean = d ? d.mean : null
  const overall = d ? d.overall_mean : null
  const accent = under ? T.red : T.green

  return (
    <Card style={{ padding: 13, marginBottom: 9, ...style }}>
      <Label right={played.length
        ? `${played.length} ${played.length === 1 ? 'game' : 'games'}`
          + (d && d.seasons && d.seasons.length ? ` · ${d.seasons[0]}–${d.seasons[d.seasons.length - 1]}` : '')
        : ''}>
        {player} vs {opponent}{label ? ` · ${label}` : ''}
      </Label>

      {!played.length ? (
        <div style={{ color: T.muted2, fontSize: 11.5 }}>
          No games against {opponent} on record.
        </div>
      ) : (
        <>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            {ln != null ? <HitRing hits={hits} n={played.length}
                                   label={under ? 'UNDER RATE' : 'OVER RATE'} /> : null}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}>
                <div>
                  <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5,
                                letterSpacing: 1.1, color: T.muted2 }}>VS {opponent}</div>
                  <div style={{ fontSize: 22, fontWeight: 800, color: T.white,
                                lineHeight: 1.1, fontVariantNumeric: 'tabular-nums' }}>
                    {fmt(mean)}
                  </div>
                </div>
                {typeof overall === 'number' ? (
                  <div>
                    <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5,
                                  letterSpacing: 1.1, color: T.muted2 }}>ALL GAMES</div>
                    <div style={{ fontSize: 22, fontWeight: 800, color: T.muted,
                                  lineHeight: 1.1, fontVariantNumeric: 'tabular-nums' }}>
                      {fmt(overall)}
                    </div>
                  </div>
                ) : null}
                {ln != null ? (
                  <div>
                    <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5,
                                  letterSpacing: 1.1, color: T.muted2 }}>LINE</div>
                    <div style={{ fontSize: 22, fontWeight: 800, color: accent,
                                  lineHeight: 1.1, fontVariantNumeric: 'tabular-nums' }}>
                      {fmt(ln, Number.isInteger(ln) ? 0 : 1)}
                    </div>
                  </div>
                ) : null}
              </div>
              {ln != null ? (
                <div style={{ marginTop: 8 }}>
                  <FormStrip games={played} line={ln} over={!under} />
                </div>
              ) : null}
            </div>
          </div>

          <div style={{ marginTop: 10 }}>
            <GameLogChart games={played} line={ln} over={!under} accent={accent}
                          height={92} />
          </div>

          <div style={{ marginTop: 8, paddingTop: 6,
                        borderTop: `1px solid ${T.border}` }}>
            {[...played].reverse().slice(0, 8).map((p, i) => (
              <div key={i} style={{
                display: 'flex', alignItems: 'center', gap: 10,
                padding: '4px 2px', fontSize: 12,
                background: i % 2 ? 'rgba(255,255,255,0.018)' : 'transparent',
              }}>
                <span style={{ color: T.muted2, fontSize: 11, minWidth: 80 }}>{p.when}</span>
                <span style={{ color: T.muted, fontSize: 11, flex: 1,
                               whiteSpace: 'nowrap', overflow: 'hidden',
                               textOverflow: 'ellipsis' }}>
                  {sport === 'nba' ? nbaLine(p.g) : nflLine(p.g)}
                </span>
                <span style={{ color: ln == null ? T.white
                                 : p.v === ln ? T.amber
                                 : (under ? p.v < ln : p.v > ln) ? T.green : T.red,
                               fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>
                  {p.v}
                </span>
              </div>
            ))}
          </div>
        </>
      )}
    </Card>
  )
}

// One game's counting line, the way a box score prints it.
function nflLine(g) {
  const bits = []
  if (g.attempts) bits.push(`${g.completions || 0}/${g.attempts} · ${g.passing_yards || 0} pass yds`)
  if (g.carries) bits.push(`${g.carries} car · ${g.rushing_yards || 0} yds`)
  if (g.targets != null && !g.attempts) bits.push(`${g.receptions || 0}/${g.targets} · ${g.receiving_yards || 0} yds`)
  return bits.join('   ')
}
function nbaLine(g) {
  const bits = []
  if (typeof g.min === 'number') bits.push(`${Math.round(g.min)} min`)
  if (typeof g.pts === 'number') bits.push(`${g.pts} pts`)
  if (typeof g.reb === 'number') bits.push(`${g.reb} reb`)
  if (typeof g.ast === 'number') bits.push(`${g.ast} ast`)
  if (g.wl) bits.push(g.wl)
  return bits.join(' · ')
}
