import { useEffect, useMemo, useState } from 'react'
import { T, FLAT_PANEL } from './theme'
import { Spinner } from './bits'
import PlayerPhoto from './PlayerPhoto'
import HitChart from './HitChart'
import { gameTime } from './games'
import { fetchHitRate } from '../utils/api'
import { WINDOWS, summarize, filterGames, windowGames, pctTone, CHIP_TONE, PROP_SHORT } from './hitrateLogic'
import { GradeChip, FdOdds } from './hitbits'

// ── THE PLAYER GRAPH (operator, 2026-11-03) ──────────────────────────────────
// Every recent game for one prop as a bar against TONIGHT's line — green over
// it, red under, the line dashed across — with SEASON AVG, GRAPH AVG and the
// HIT RATE above, and a filter bar below that re-reads all three:
//
//   window    L5 / L10 / L20 / this season / Max (every game we hold)
//   H2H       only games against tonight's opponent, any season we hold
//   role      NBA: games at or above ~his usual minutes (85% of his median);
//             NFL: the same on snap share; tennis: the match surface (ON by
//             default, as the list's strip is on it)
//   context   the opponent's defensive ranks for this stat — informational,
//             coloured soft -> tough, only measures the backend computes
//             (rank 1 always allows the least)
//
// The toggles filter first and the window counts within what is left, so
// "L10 + H2H" is his last ten meetings. The bar chart is HitChart, the prop
// page's own, with its line drawn dashed.
const cache = new Map()        // params -> answer, for the session
const label = { fontFamily: T.cond, fontWeight: 700, fontSize: 10, letterSpacing: 1.2,
                textTransform: 'uppercase', color: T.muted2 }

function paramsOf(sport, row) {
  const p = { sport, player: row.player, prop: row.prop, n: 10 }
  if (typeof row.line === 'number') p.line = row.line
  if (row.opponent) p.opponent = row.opponent
  if (row.position) p.position = row.position
  if (sport === 'tennis') {
    if (row.player_id) p.player_id = row.player_id
    if (row.opponent_id) p.opponent_id = row.opponent_id
    if (row.tour) p.tour = row.tour
    if (row.surface) p.surface = row.surface
  }
  return p
}

function Stat({ k, v, tone, sub }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={label}>{k}</div>
      <div style={{ fontSize: 21, fontWeight: 800, color: tone || T.white, lineHeight: 1.15,
                    fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>{v}</div>
      {sub ? <div style={{ color: T.muted2, fontSize: 10.5, whiteSpace: 'nowrap' }}>{sub}</div> : null}
    </div>
  )
}

// A window or toggle — pressed when on, quiet when it can do nothing.
function Toggle({ on, onClick, disabled, children, title }) {
  return (
    <button onClick={disabled ? undefined : onClick} disabled={disabled} aria-pressed={!!on} title={title}
            style={{
              flexShrink: 0, minHeight: 32, padding: '0 11px', borderRadius: 9, whiteSpace: 'nowrap',
              cursor: disabled ? 'default' : 'pointer', fontFamily: T.font, fontSize: 12.5,
              fontWeight: on ? 700 : 500, opacity: disabled ? 0.4 : 1,
              border: `1px solid ${on ? `${T.green}66` : T.glassLine}`,
              background: on ? 'rgba(0,230,118,0.10)' : 'rgba(255,255,255,0.03)',
              color: on ? T.white : T.muted,
            }}>{children}</button>
  )
}

// A defensive rank, coloured by where it sits. Not a button: it filters nothing.
function ContextChip({ c }) {
  const tone = CHIP_TONE[c.tone] || T.muted
  const tip = [c.note, c.rank ? `#${c.rank} of ${c.of} · 1 allows the least` : ''].filter(Boolean).join(' — ')
  return (
    <span title={tip} style={{
      flexShrink: 0, display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 28,
      padding: '0 10px', borderRadius: 999, whiteSpace: 'nowrap', fontSize: 12,
      background: `${tone}12`, border: `1px solid ${tone}40`, color: T.white,
    }}>
      <span style={{ width: 6, height: 6, borderRadius: 3, background: tone }} />
      <span>{c.label}</span>
      {c.key === 'pace' && c.value ? <b style={{ color: tone }}>{c.value}</b>
        : c.rank ? <b style={{ color: tone, fontVariantNumeric: 'tabular-nums' }}>#{c.rank}</b> : null}
      {c.key !== 'pace' && c.value ? <span style={{ color: T.muted2 }}>{c.value}</span> : null}
    </span>
  )
}

function roleText(role) {
  if (!role) return ''
  if (role.key === 'min') return `Minutes ${role.floor}+`
  if (role.key === 'snap_pct') return `Snaps ${role.floor}%+`
  return role.label || ''
}

function roleTitle(role, sport) {
  if (!role) return ''
  if (role.key === 'min') return `Only games where he played ${role.floor}+ minutes — about his usual (median ${role.usual ?? '—'}).`
  if (role.key === 'snap_pct') return `Only games where he played ${role.floor}%+ of the offensive snaps — about his usual share.`
  return sport === 'tennis' ? `Only matches on ${String(role.value || '').toLowerCase()} — the surface tonight.` : ''
}

export default function HitRateGraph({ sport, row, book = 'prizepicks', fd = null, onOpenFull, flat = false }) {
  const key = useMemo(() => JSON.stringify(paramsOf(sport, row)), [sport, row])
  // Answers by request, so a new row never shows the last one's games; the
  // filters belong to the request they were set on and start over with it.
  const [answers, setAnswers] = useState({})
  const [ui, setUi] = useState({ key: null })
  const data = answers[key] || cache.get(key) || null
  const cur = ui.key === key ? ui : { key, win: 'L10', h2h: false, roleOn: null }
  const set = (patch) => setUi({ ...cur, ...patch })
  const win = cur.win
  const h2h = cur.h2h
  const roleOn = cur.roleOn == null ? !!data?.role?.default : cur.roleOn

  useEffect(() => {
    if (cache.get(key)) return undefined
    const c = new AbortController()
    fetchHitRate(JSON.parse(key), c.signal)
      .then(d => {
        const v = d && typeof d === 'object' ? d : { games: [] }
        if (v.ready) cache.set(key, v)
        setAnswers(a => ({ ...a, [key]: v }))
      })
      .catch(e => {
        if (e?.name !== 'CanceledError' && e?.code !== 'ERR_CANCELED') {
          setAnswers(a => ({ ...a, [key]: { games: [], failed: true } }))
        }
      })
    return () => c.abort()
  }, [key])

  const line = typeof row.line === 'number' ? row.line : null
  const opp = data?.opponent || row.opponent || ''
  const games = useMemo(() => data?.games || [], [data])
  const filtered = useMemo(() => filterGames(games, {
    h2h, opponent: opp, opponentId: data?.h2h?.opponent_id || row.opponent_id, role: data?.role, roleOn,
  }), [games, h2h, opp, data, row.opponent_id, roleOn])
  const shown = useMemo(() => windowGames(filtered, win, data?.season?.key), [filtered, win, data])
  const s = summarize(shown.map(g => g.value), line)
  const meetings = data?.h2h?.n || 0
  const chartGames = useMemo(() => shown.slice().reverse().map(g => {
    const where = sport === 'tennis' ? String(g.opponent || '').split(' ').pop()
      : `${g.home === false ? '@' : 'vs'} ${g.opponent || ''}`
    return {
      value: g.value, label: g.label, sub: where, wl: g.wl, min: g.min,
      date: g.date || (g.season ? `${g.season} week ${g.week}` : ''),
      matchup: sport === 'nfl' && typeof g.snap_pct === 'number' ? `${where} · ${Math.round(g.snap_pct)}% snaps`
        : sport === 'tennis' ? `vs ${g.opponent}${g.surface ? ` · ${g.surface}` : ''}` : where,
    }
  }), [shown, sport])
  const propName = data?.prop_label || row.prop_label || row.prop
  const grade = data?.matchup?.grade ?? row.grade ?? null

  const panel = flat ? { padding: '12px 12px 14px', background: 'rgba(255,255,255,0.02)',
                         borderTop: `1px solid ${T.glassLine}` } : FLAT_PANEL

  return (
    <div style={panel}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        {flat ? null : <PlayerPhoto name={row.player} size={46} sport={sport} />}
        <div style={{ flex: 1, minWidth: 0 }}>
          {flat ? null : (
            <div style={{ color: T.white, fontWeight: 800, fontSize: 18, lineHeight: 1.15,
                          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{row.player}</div>
          )}
          <div style={{ color: T.muted, fontSize: 12.5, marginTop: flat ? 0 : 2 }}>
            {[sport === 'tennis' ? row.tour : row.team, opp ? `vs ${opp}` : '', gameTime(row.start)]
              .filter(Boolean).join(' · ')}
          </div>
          <div style={{ color: T.white, fontSize: 13, marginTop: 3 }}>
            Over <b>{line ?? '—'}</b> {propName}
            <FdOdds fd={fd} />
          </div>
        </div>
        {flat ? null : (
          <div title={data?.matchup?.basis || "Matchup grade — the opponent's defence on this stat. A reading, not a pick."}>
            <GradeChip grade={grade} />
          </div>
        )}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 12,
                    margin: '14px 0 10px' }}>
        <Stat k="Season avg" v={typeof data?.season_avg === 'number' ? data.season_avg.toFixed(1) : '—'}
              sub={data?.season?.label ? `${data.season.label} · ${data.season.n || 0} ${sport === 'tennis' ? 'matches' : 'games'}` : ' '} />
        <Stat k="Graph avg" v={typeof s.avg === 'number' ? s.avg.toFixed(1) : '—'}
              sub={`${s.n} shown`} />
        <Stat k="Hit rate" v={s.hit != null ? `${s.hit}/${s.n}` : '—'} tone={pctTone(s.pct)}
              sub={s.pct != null ? `${s.pct}% over ${line}` : ' '} />
      </div>

      {!data ? <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><Spinner /></div>
        : !games.length ? (
          <div style={{ color: T.muted2, fontSize: 13, padding: '28px 0', textAlign: 'center' }}>
            {data.failed ? 'Hit rates are not available right now.'
              : `No ${sport === 'tennis' ? 'matches' : 'games'} on record for ${row.player} yet.`}
          </div>
        ) : (
          <HitChart games={chartGames} line={line} lineDash
                    bookName={book === 'underdog' ? 'Underdog' : 'PrizePicks'} />
        )}

      {/* THE FILTER BAR — windows, then the two toggles, then the defence. */}
      <div style={{ marginTop: 10 }}>
        <div style={{ ...label, marginBottom: 6 }}>Window</div>
        <div className="no-scrollbar" style={{ display: 'flex', gap: 5, overflowX: 'auto' }}>
          {WINDOWS.map(w => {
            const text = w.key === 'SEASON' ? (data?.season?.label || 'Season')
              : w.key === 'MAX' ? `Max (${filtered.length})` : w.label
            const disabled = w.key === 'SEASON' && !filtered.some(g => String(g.season) === String(data?.season?.key))
            return <Toggle key={w.key} on={win === w.key} disabled={disabled} onClick={() => set({ win: w.key })}>{text}</Toggle>
          })}
        </div>
        <div style={{ ...label, margin: '10px 0 6px' }}>Filters</div>
        <div className="no-scrollbar" style={{ display: 'flex', gap: 5, overflowX: 'auto' }}>
          <Toggle on={h2h} disabled={!meetings && !h2h} onClick={() => set({ h2h: !h2h })}
                  title={`Only ${sport === 'tennis' ? 'matches' : 'games'} against ${opp || "tonight's opponent"}, any season we hold.`}>
            H2H{opp ? ` vs ${sport === 'tennis' ? String(opp).split(' ').pop() : opp}` : ''} · {meetings}
          </Toggle>
          {data?.role ? (
            <Toggle on={roleOn} onClick={() => set({ roleOn: !roleOn })} title={roleTitle(data.role, sport)}>
              {roleText(data.role)}
            </Toggle>
          ) : null}
        </div>
        {data?.context?.length ? (
          <>
            <div style={{ ...label, margin: '10px 0 6px' }}>
              {opp ? `${sport === 'tennis' ? String(opp).split(' ').pop() : opp} defence` : 'Defence'}
              <span style={{ textTransform: 'none', letterSpacing: 0, fontWeight: 500 }}> · #1 allows the least</span>
            </div>
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
              {data.context.map(c => <ContextChip key={c.key} c={c} />)}
            </div>
          </>
        ) : null}
        {grade && data?.matchup?.basis ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10 }}>
            <GradeChip grade={grade} size={24} caption={false} />
            <span style={{ color: T.muted, fontSize: 11.5, lineHeight: 1.4 }}>
              <b style={{ color: T.white }}>Matchup {grade}</b> · {data.matchup.basis}
            </span>
          </div>
        ) : null}
        <div style={{ color: T.muted2, fontSize: 11, marginTop: 10, lineHeight: 1.45 }}>
          Every bar is a {sport === 'tennis' ? 'match' : 'game'} against {sport === 'nfl' ? "this week's" : "tonight's"} line of {line ?? '—'}
          {' '}{PROP_SHORT[row.prop] || propName}. Defence chips and the matchup grade are context, not a pick.
        </div>
        {onOpenFull ? (
          <button onClick={onOpenFull} style={{
            marginTop: 12, minHeight: 36, padding: '0 14px', borderRadius: 10, cursor: 'pointer',
            background: 'rgba(0,230,118,0.08)', border: `1px solid ${T.green}55`, color: T.green,
            fontFamily: T.font, fontWeight: 700, fontSize: 13,
          }}>Full analysis →</button>
        ) : null}
      </div>
    </div>
  )
}
