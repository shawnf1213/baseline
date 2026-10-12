import { useMemo, useState } from 'react'
import { T } from './theme'
import { Card, Spinner, Empty, ResultBadge, SectionLabel, sideTone, SideRail,
         TierBadge, ConfBar, tierCardStyle, PageTitle, GlassTabs } from './bits'
import { shortProp, fmt, prettyDate, etToday, derivePicks, monthRecord, etMonthLabel, resultMeta, PROP_TYPES } from './data'
import { SPORT_TABS, deriveTeamPicks, etWeekday } from './teamdata'
import { resolvePlayer } from './project'

const BOOKS = [
  { key: 'prizepicks', label: 'PrizePicks' },
  { key: 'underdog', label: 'Underdog' },
]

// Baseline's OWN picks, per sport and per book. This is the one surface that
// mirrors the bot — the Boards tabs are independent research views of the
// live market.
//
// The two books are never merged. Underdog has its own lines and its own
// market, so it earns its own record, exactly as the backend scores it.
// The sport switch is the one the Boards tab draws (operator, 2026-10-12:
// "the picks tab, nothing for switching between nfl and tennis and nba").
export default function PicksTab({ record, slate, loading, error, onOpenPlayer, onProject,
                                   sport = 'tennis', setSport, teamData }) {
  const [book, setBook] = useState('prizepicks')

  const team = teamData?.[sport] || {}
  const { days } = useMemo(() => (
    sport === 'tennis'
      ? derivePicks(record, book, slate)
      : deriveTeamPicks(sport, team.posted || [], book)
  ), [record, book, slate, sport, team.posted])
  const month = useMemo(() => monthRecord(days), [days])
  const monthName = etMonthLabel()
  const today = etToday()
  const isLoading = sport === 'tennis' ? loading : (team.posted == null && !team.error)
  const isError = sport === 'tennis' ? error : team.error

  // RENDER A WINDOW, NOT THE WHOLE LOG. Every pick ever released was mounted at
  // once — hundreds of animated cards in a single commit. React stayed busy long
  // enough that the entrance animation had no frames to run in, so the list
  // appeared to snap into place instead of arriving, and the tab felt frozen on
  // open.
  //
  // The window is THE CURRENT MONTH, matching the headline above it. Showing a
  // month-to-date rate over a list that stops partway through the month invites
  // exactly one question — "these rows don't add up to that number" — and the
  // answer would just be an implementation detail. Bounded at 31 days by the
  // calendar, so unlike the full log this cannot creep back up over time.
  //
  // Floored at 14 so the 1st of a month isn't a single row, and extended rather
  // than replaced by Show more, so paging back never shrinks what's on screen.
  const monthDays = days.filter(d => String(d.date || '').startsWith(today.slice(0, 7))).length
  const baseWindow = Math.max(14, monthDays)
  const [extraDays, setExtraDays] = useState(0)
  const visibleDays = days.slice(0, baseWindow + extraDays)
  const moreDays = days.length - visibleDays.length
  const bookName = book === 'underdog' ? 'Underdog' : 'PrizePicks'
  const sportName = sport === 'tennis' ? '' : ` ${sport.toUpperCase()}`

  return (
    <div style={{ paddingBottom: 8 }}>
      <PageTitle>Baseline Picks</PageTitle>

      <GlassTabs value={sport} onChange={k => { setSport?.(k); setExtraDays(0) }}
                 style={{ marginBottom: T.s2 }} options={SPORT_TABS} />

      <GlassTabs value={book} onChange={b => { setBook(b); setExtraDays(0) }}
                 style={{ marginBottom: T.s4 }}
                 options={BOOKS.map(b => ({ key: b.key, label: b.label }))} />

      {isLoading && <div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}><Spinner size={28} /></div>}

      {!isLoading && isError && (
        <Empty icon="⚠️" title="Couldn't load the record" hint="The pick log didn't load. Pull to retry." />
      )}

      {!isLoading && !isError && !days.length && (
        <Empty icon="📋"
          title={`No ${bookName}${sportName} picks logged`}
          hint={sport === 'tennis'
            ? 'Boards are released in the evening. Check back after the next scan.'
            : sport === 'nfl'
              ? 'NFL boards post the evening before each game day.'
              : 'NBA boards post in the afternoon on game days.'} />
      )}

      {!isLoading && !isError && !!days.length && (
        <>
          {month.decided > 0 && (
            <Card style={{ padding: '12px 14px', marginBottom: 14, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11, letterSpacing: 1.6, textTransform: 'uppercase', color: T.muted2 }}>
                  {monthName} so far
                </div>
                <div style={{ color: T.muted, fontSize: 12, marginTop: 3 }}>
                  {month.wins}W–{month.losses}L · pushes count as wins
                </div>
              </div>
              <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 30, color: T.green, letterSpacing: 0.5 }}>
                {month.winRate != null ? `${month.winRate}%` : '—'}
              </div>
            </Card>
          )}

          {visibleDays.map(d => (
            <div key={d.date} style={{ marginBottom: 20 }}>
              <SectionLabel right={<DayTally day={d} />}>
                {prettyDate(d.date)}{d.date === today ? ' · Today' : ''}
              </SectionLabel>
              {d.rows.map(r => (
                <PickRow key={r.key} r={r} sport={sport} onProject={onProject}
                         onOpen={() => onOpenPlayer(sport === 'tennis'
                           ? { name: r.player, tour: r.tour, prop: r.propType, line: r.line }
                           : { sport, name: r.player, team: r.team, slate_date: r.date })} />
              ))}
            </div>
          ))}

          {moreDays > 0 && (
            <button
              onClick={() => setExtraDays(n => n + 30)}
              style={{
                width: '100%', minHeight: 46, marginTop: 4, borderRadius: 12,
                background: 'transparent', border: `1px solid ${T.border}`,
                color: T.muted, fontFamily: T.cond, fontWeight: 800, fontSize: 12.5,
                letterSpacing: 1.2, textTransform: 'uppercase', cursor: 'pointer',
                WebkitTapHighlightColor: 'transparent',
              }}>
              Show {moreDays} more {moreDays === 1 ? 'day' : 'days'}
            </button>
          )}
        </>
      )}
    </div>
  )
}

function DayTally({ day }) {
  const txt = day.pending > 0
    ? `${day.pending} pending`
    : day.winRate != null ? `${day.wins}–${day.losses} · ${day.winRate}%` : '—'
  return (
    <span style={{
      fontFamily: T.cond, fontWeight: 700, fontSize: 11.5, letterSpacing: 0.8,
      textTransform: 'uppercase', color: day.pending > 0 ? T.amber : T.muted,
    }}>{txt}</span>
  )
}

function PickRow({ r, sport = 'tennis', onOpen, onProject }) {
  const meta = resultMeta(r.result)
  const dim = meta.tone === 'void'
  const isTennis = sport === 'tennis'
  // STRAIGHT TO THE FULL PROJECTION, the same handoff a board row makes
  // (operator, 2026-10-08: tapping a pick "should work" like the board). A
  // tennis pick carries names, not ids, and the Projections tab only auto-runs
  // with both ids — so they are resolved here first, exactly as the board's
  // own pricing resolves them, and the tab opens filled and running. If either
  // name cannot be resolved the tab still opens with the prop, the line and
  // the surface set, and the reader picks the players. An NFL or NBA pick
  // carries everything the projection needs on the row.
  const [busy, setBusy] = useState(false)
  const go = async () => {
    if (!onProject) { onOpen(); return }
    if (!isTennis) {
      onProject({ sport, player: r.player, team: r.team, prop: r.prop, line: r.line })
      return
    }
    if (busy) return
    setBusy(true)
    let p = null, o = null
    try {
      p = await resolvePlayer(r.player, r.tour)
      if (r.opponent) o = await resolvePlayer(r.opponent, p?.tour || r.tour)
    } catch { /* fall through with what resolved */ }
    setBusy(false)
    onProject({
      sport: 'tennis',
      player: r.player, playerId: p?.id,
      opponent: r.opponent, opponentId: o?.id,
      tour: p?.tour || r.tour,
      surface: r.surface || undefined,
      court: r.tournament || '',
      // Only a prop the Projections tab knows; an unknown key would leave its
      // picker pointing at nothing.
      prop: PROP_TYPES.some(t => t.key === r.propType) ? r.propType : undefined,
      line: r.line,
    })
  }
  const day = !isTennis ? etWeekday(r.kickoff) : ''
  return (
    <Card onClick={go} style={{
      padding: '12px 12px 12px 16px', marginBottom: 10, opacity: dim ? 0.55 : 1,
      position: 'relative', overflow: 'hidden',
      // Same rail and glow as the board, so a pick reads identically whether it
      // is being offered or being scored.
      ...tierCardStyle(r.confidence, sideTone(r.lean).rgb),
    }}>
      <SideRail rgb={sideTone(r.lean).rgb} weight={2} />
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8 }}>
        <div style={{ minWidth: 0, flex: 1 }}>
          {/* The NAME still opens the player sheet — that is where the form,
              the hit strips and the history live — while the rest of the
              card goes to the projection. */}
          <span role="link" tabIndex={0}
                onClick={(e) => { e.stopPropagation(); onOpen() }}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); onOpen() } }}
                style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 19, color: T.white, letterSpacing: 0.3,
                         textDecoration: 'underline', textDecorationColor: `${T.green}55`,
                         textUnderlineOffset: 3, cursor: 'pointer' }}>
            {r.isPotd ? '⭐ ' : ''}{r.player}
          </span>
          <TierBadge conf={r.confidence} tone={sideTone(r.lean).tone} rgb={sideTone(r.lean).rgb} />
          {r.isThreeX && (
            <span style={{
              marginLeft: 6, fontFamily: T.cond, fontWeight: 800, fontSize: 10, letterSpacing: 1,
              color: T.amber, border: `1px solid ${T.amber}44`, borderRadius: 5, padding: '1px 5px',
            }}>3X</span>
          )}
          <div style={{ color: T.muted, fontSize: 12.5, marginTop: 2 }}>
            {isTennis ? (
              <>
                vs {r.opponent}{r.surface ? ` · ${r.surface}` : ''}
                {r.tour && !r.tourInferred ? ` · ${r.tour}` : ''}
              </>
            ) : (
              <>
                {r.team ? `${r.team} · ` : ''}vs {r.opponent || '—'}{day ? ` · ${day}` : ''}
              </>
            )}
          </div>
        </div>
        <ResultBadge tone={meta.tone} label={meta.label}
          value={meta.tone === 'pending' || meta.tone === 'void' ? null : r.resultValue} />
      </div>

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginTop: 10 }}>
        <span style={{
          fontFamily: T.cond, fontWeight: 700, fontSize: 12.5, letterSpacing: 0.6, textTransform: 'uppercase',
          color: r.lean === 'UNDER' ? T.red : T.green,
          background: r.lean === 'UNDER' ? 'rgba(255,82,82,0.08)' : 'rgba(0,230,118,0.08)',
          border: `1px solid ${T.border}`, padding: '4px 10px', borderRadius: 8,
        }}>
          {r.lean} {fmt(r.line, Number.isInteger(r.line) ? 0 : 1)} {isTennis ? shortProp(r.propType) : r.propType}
        </span>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 12 }}>
          <Metric label="Proj" value={fmt(r.projection)} accent />
          {r.confidence != null && (
            <ConfBar conf={r.confidence} tone={sideTone(r.lean).tone} max={104} />
          )}
        </div>
      </div>

      {onProject && (
        /* The card is tappable and nothing said so — the same label the
           player sheet's prop cards carry. */
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 9 }}>
          {busy ? <Spinner size={12} /> : null}
          <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 10, letterSpacing: 1.1,
                         color: T.muted2, whiteSpace: 'nowrap' }}>
            {busy ? 'OPENING PROJECTION…' : 'FULL PROJECTION →'}
          </span>
        </div>
      )}
    </Card>
  )
}

function Metric({ label, value, accent, muted }) {
  return (
    <div style={{ textAlign: 'center' }}>
      <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 16, color: accent ? T.green : muted ? T.muted : T.white }}>{value}</div>
      <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5, letterSpacing: 1, textTransform: 'uppercase', color: T.muted2 }}>{label}</div>
    </div>
  )
}
