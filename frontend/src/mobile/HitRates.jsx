import { useEffect, useMemo, useState } from 'react'
import { T, useIsWide } from './theme'
import { Spinner, Empty, Pill } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { gameTime, matchKey } from './games'
import { gameOf } from './teamFilters'
import { fetchHitRateBoard, fetchFanduelProps } from '../utils/api'
import { sortRows, PROP_SHORT, fdKey, fanduelMap } from './hitrateLogic'
import { HitStrip, GradeChip, FdOdds } from './hitbits'
import HitRateGraph from './HitRateGraph'

// ── HIT RATES — TONIGHT'S PROPS BY L10 (operator, 2026-11-03) ────────────────
// Every line on tonight's board for one sport and prop: who, his last ten
// games against TONIGHT's line as a strip with the count, the matchup grade
// (the opponent's defence on the stat, A softest -> F toughest — a reading,
// not a pick) and the line. One request for the whole list
// (/api/hitrate/board); a tap opens the player graph with its filter bar —
// beside the list on a wide screen, under the row on a phone.
//
// NBA and NFL rate every prop the board carries; tennis rates Aces, Total
// Games and Double Faults, the props whose lines it actually lists.
//
// `fanduel` is the FanDuel slot: a map fdKey(row) -> {line, over, under}.
// Not passed, the list reads /api/fanduel/props for its sport itself
// (operator 2026-11-03: show FanDuel's odds wherever the props can be
// fetched). A row FanDuel does not list draws nothing, and the column only
// appears when at least one row on screen has a FanDuel price.

const TTL = 4 * 60 * 1000
const cache = new Map()        // `${sport}|${book}` -> {at, data}
const fresh = (k) => {
  const hit = cache.get(k)
  return hit && Date.now() - hit.at < TTL ? hit.data : null
}
// FanDuel by sport — the same for every book tab, and the backend already
// caches its reads ~7 min, so one read per sport per TTL is plenty.
const fdCache = new Map()      // sport -> {at, data: fdKey map}
const fdFresh = (s) => {
  const hit = fdCache.get(s)
  return hit && Date.now() - hit.at < TTL ? hit.data : null
}
const canceled = (e) => e?.name === 'CanceledError' || e?.code === 'ERR_CANCELED'
const HEAD = { fontSize: 10.5, fontWeight: 700, letterSpacing: 0.8, textTransform: 'uppercase', color: T.muted2 }
const SORTS = [{ key: 'l10', label: 'L10 %' }, { key: 'matchup', label: 'Matchup' }, { key: 'time', label: 'Time' }]
const SPORT_NAME = { nba: 'NBA', nfl: 'NFL', tennis: 'Tennis' }

function metaOf(r, sport) {
  const when = gameTime(r.start)
  if (sport === 'tennis') return [`vs ${r.opponent}`, r.surface, when].filter(Boolean).join(' · ')
  return [r.team && r.opponent ? `${r.team} vs ${r.opponent}` : r.opponent ? `vs ${r.opponent}` : '', when]
    .filter(Boolean).join(' · ')
}

function LineCell({ r, stacked }) {
  return (
    <span style={{ display: 'inline-flex', flexDirection: stacked ? 'column' : 'row',
                   alignItems: stacked ? 'flex-end' : 'baseline', gap: stacked ? 0 : 5, whiteSpace: 'nowrap' }}>
      <b style={{ color: T.white, fontSize: 15.5, fontVariantNumeric: 'tabular-nums' }}>{r.line ?? '—'}</b>
      <span style={{ color: T.muted, fontSize: 12 }}>{PROP_SHORT[r.prop] || r.prop_label}</span>
    </span>
  )
}

export default function HitRatesBoard({ sport = 'nba', book = 'prizepicks', game = 'All', match = 'All',
                                        onOpenPlayer, fanduel = null }) {
  const wide = useIsWide()
  const ck = `${sport}|${book}`
  // Answers by sport and book, so switching either never shows the other's
  // list for a frame; the open row belongs to the list it was opened on.
  const [answers, setAnswers] = useState({})
  const data = fresh(ck) || answers[ck] || null
  const [prop, setProp] = useState(null)
  const [sort, setSort] = useState('l10')
  const [open, setOpen] = useState({ ck: null, key: null })
  const openKey = open.ck === ck ? open.key : null
  const setOpenKey = (k) => setOpen({ ck, key: typeof k === 'function' ? k(openKey) : k })

  useEffect(() => {
    if (fresh(ck)) return undefined
    const c = new AbortController()
    fetchHitRateBoard(sport, book, 10, c.signal)
      .then(d => {
        const v = d && typeof d === 'object' ? d : { rows: [], ready: false }
        if (v.ready) cache.set(ck, { at: Date.now(), data: v })
        setAnswers(a => ({ ...a, [ck]: v }))
      })
      .catch(e => { if (!canceled(e)) setAnswers(a => ({ ...a, [ck]: { rows: [], props: [], ready: false } })) })
    return () => c.abort()
  }, [ck, sport, book])

  // FanDuel's line and prices. A failed or empty read leaves the map empty —
  // the list never waits on FanDuel and never shows an error for it.
  const [fdAnswers, setFdAnswers] = useState({})
  const fdMap = fanduel || fdFresh(sport) || fdAnswers[sport] || null
  useEffect(() => {
    if (fanduel || fdFresh(sport)) return undefined
    const c = new AbortController()
    fetchFanduelProps(sport, c.signal)
      .then(d => {
        const m = fanduelMap(sport, d?.rows)
        if (d?.available) fdCache.set(sport, { at: Date.now(), data: m })
        setFdAnswers(a => ({ ...a, [sport]: m }))
      })
      .catch(e => { if (!canceled(e)) setFdAnswers(a => ({ ...a, [sport]: {} })) })
    return () => c.abort()
  }, [sport, fanduel])

  const props = data?.props || []
  const active = props.some(p => p.key === prop) ? prop : (props[0]?.key || null)
  const rows = useMemo(() => {
    const mine = (data?.rows || []).filter(r => r.prop === active).filter(r => (sport === 'tennis'
      ? (!match || match === 'All' || matchKey(r.player, r.opponent) === match)
      : (!game || game === 'All' || gameOf(r) === game)))
    // The key never depends on the sort, so the open row survives a re-sort.
    return sortRows(mine, sort).map(r => ({ ...r, key: `${r.player}|${r.prop}|${r.line}|${r.opponent}|${r.start}` }))
  }, [data, active, sport, game, match, sort])
  const fdOf = (r) => (fdMap ? fdMap[fdKey({ ...r, sport })] || null : null)
  const showFd = rows.some(r => fdOf(r))
  const selected = rows.find(r => r.key === openKey) || (wide ? rows[0] : null)

  const openFull = (r) => (onOpenPlayer ? () => (sport === 'tennis'
    ? onOpenPlayer({ name: r.player, opponent: r.opponent, prop: r.prop, line: r.line, tour: r.tour })
    : onOpenPlayer({ sport, name: r.player, team: r.team, opponent: r.opponent, prop: r.prop, line: r.line,
                     slate_date: r.slate_date, tipoff: r.start })) : null)

  const rated = rows.filter(r => r.n).length
  const header = (
    <div style={{ marginBottom: 12 }}>
      <h1 style={{ margin: 0, fontFamily: T.font, fontWeight: 800, fontSize: wide ? 26 : 22, color: T.white,
                   letterSpacing: -0.3 }}>🔥 Hit Rates</h1>
      <div style={{ color: T.muted, fontSize: 12.5, marginTop: 4, display: 'flex', alignItems: 'center',
                    gap: 8, flexWrap: 'wrap' }}>
        <Pill live>Live</Pill>
        <span style={{ color: T.muted2 }}>
          {SPORT_NAME[sport]} · {book === 'underdog' ? 'Underdog' : 'PrizePicks'}
          {data?.rows ? ` · ${rated} of ${rows.length} lines rated` : ''} · last 10 against
          {sport === 'nfl' ? " this week's line" : " tonight's line"}
        </span>
      </div>
    </div>
  )

  const propBar = props.length > 1 ? (
    <div className="no-scrollbar" style={{ display: 'flex', gap: 4, overflowX: 'auto', marginBottom: 8 }}>
      {props.map(p => {
        const on = p.key === active
        return (
          <button key={p.key} onClick={() => { setProp(p.key); setOpenKey(null) }} aria-pressed={on} style={{
            flexShrink: 0, minHeight: 34, padding: '0 12px', borderRadius: 9, cursor: 'pointer', whiteSpace: 'nowrap',
            border: `1px solid ${on ? `${T.green}66` : T.glassLine}`,
            background: on ? 'rgba(0,230,118,0.10)' : 'rgba(255,255,255,0.03)',
            color: on ? T.white : T.muted, fontSize: 12.5, fontWeight: on ? 700 : 500,
          }}>{p.label} <span style={{ color: T.muted2 }}>{p.count}</span></button>
        )
      })}
    </div>
  ) : null

  const sortBar = (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10, flexWrap: 'wrap' }}>
      <span style={{ ...HEAD, marginRight: 2 }}>Sort</span>
      {SORTS.map(o => {
        const on = sort === o.key
        return (
          <button key={o.key} onClick={() => setSort(o.key)} aria-pressed={on} style={{
            minHeight: 30, padding: '0 10px', borderRadius: 999, cursor: 'pointer',
            border: `1px solid ${on ? `${T.green}55` : T.glassLine}`,
            background: on ? `${T.green}14` : 'transparent', color: on ? T.green : T.muted,
            fontSize: 12, fontWeight: on ? 700 : 500,
          }}>{o.label}</button>
        )
      })}
      <span style={{ flex: 1 }} />
      <span style={{ color: T.muted2, fontSize: 11 }}>
        <span style={{ color: T.green }}>■</span> over · <span style={{ color: T.red }}>■</span> under · oldest → newest
      </span>
    </div>
  )

  if (!data) return <div>{header}<div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}><Spinner size={28} /></div></div>
  if (!data.ready) {
    return <div>{header}<Empty icon="⚠️" title="Hit rates unavailable"
                              hint="The hit-rate service did not answer. Try again in a minute." /></div>
  }
  if (!props.length) {
    return <div>{header}<Empty icon="🔥" title={`No ${SPORT_NAME[sport]} lines to rate right now`}
      hint={sport === 'tennis'
        ? 'Tennis hit rates cover Aces, Total Games and Double Faults, once the board has priced the players.'
        : 'Hit rates appear once tonight\'s board is published.'} /></div>
  }

  const GRID = `minmax(190px, 1.6fr) 150px 48px 92px${showFd ? ' minmax(120px, 0.8fr)' : ''}`
  const list = (
    <div style={{ background: '#0f0f0f', border: `1px solid ${T.glassLine}`, borderRadius: 14, overflow: 'hidden' }}>
      {wide ? (
        <div style={{ display: 'grid', gridTemplateColumns: GRID, gap: 12, padding: '10px 14px',
                      borderBottom: `1px solid ${T.glassLine}` }}>
          <span style={HEAD}>Player</span><span style={HEAD}>L10 vs line</span>
          <span style={HEAD}>Matchup</span><span style={HEAD}>Line</span>
          {showFd ? <span style={HEAD}>FanDuel</span> : null}
        </div>
      ) : null}
      {!rows.length ? <div style={{ color: T.muted, padding: 24, textAlign: 'center' }}>No lines for this game.</div>
        : rows.map(r => {
          const on = selected?.key === r.key
          const name = (
            <span style={{ display: 'block', color: T.white, fontWeight: 700, fontSize: 14, whiteSpace: 'nowrap',
                           overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.player}</span>
          )
          const meta = (
            <span style={{ display: 'block', color: T.muted2, fontSize: 11.5, whiteSpace: 'nowrap',
                           overflow: 'hidden', textOverflow: 'ellipsis' }}>{metaOf(r, sport)}</span>
          )
          if (wide) {
            return (
              <div key={r.key} onClick={() => setOpenKey(r.key)} className="tap-press" style={{
                display: 'grid', gridTemplateColumns: GRID, alignItems: 'center', gap: 12, cursor: 'pointer',
                padding: '9px 14px', borderBottom: '1px solid rgba(255,255,255,0.05)',
                background: on ? 'rgba(255,255,255,0.045)' : 'transparent',
                boxShadow: on ? `inset 3px 0 0 ${T.green}` : 'none',
              }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                  <PlayerPhoto name={r.player} size={34} ring={false} sport={sport} />
                  <span style={{ minWidth: 0 }}>{name}{meta}</span>
                </span>
                <HitStrip strip={r.strip} hit={r.hit} n={r.n} line={r.line} />
                <GradeChip grade={r.grade} size={28} caption={false} />
                <LineCell r={r} />
                {showFd ? <FdOdds fd={fdOf(r)} block /> : null}
              </div>
            )
          }
          return (
            <div key={r.key}>
              <div onClick={() => setOpenKey(k => (k === r.key ? null : r.key))} className="tap-press" style={{
                display: 'grid', gridTemplateColumns: '40px minmax(0, 1fr) auto', alignItems: 'center', gap: 10,
                padding: '11px 12px', cursor: 'pointer', borderBottom: '1px solid rgba(255,255,255,0.05)',
                background: on ? 'rgba(255,255,255,0.04)' : 'transparent',
              }}>
                <PlayerPhoto name={r.player} size={40} ring={false} sport={sport} />
                <span style={{ minWidth: 0 }}>
                  {name}{meta}
                  <span style={{ display: 'block', marginTop: 5 }}>
                    <HitStrip strip={r.strip} hit={r.hit} n={r.n} line={r.line} size="sm" />
                  </span>
                  <FdOdds fd={fdOf(r)} block />
                </span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                  <LineCell r={r} stacked />
                  <GradeChip grade={r.grade} size={28} />
                </span>
              </div>
              {on ? <HitRateGraph sport={sport} row={r} book={book} fd={fdOf(r)} onOpenFull={openFull(r)} flat /> : null}
            </div>
          )
        })}
    </div>
  )

  return (
    <div style={{ paddingBottom: 8 }}>
      {header}
      {propBar}
      {sortBar}
      {wide ? (
        <div style={{ display: 'grid', gap: 18, alignItems: 'start', gridTemplateColumns: 'minmax(0, 1fr) minmax(360px, 460px)' }}>
          <div style={{ minWidth: 0 }}>{list}</div>
          <div style={{ minWidth: 0, position: 'sticky', top: 120 }}>
            {selected ? <HitRateGraph key={selected.key} sport={sport} row={selected} book={book}
                                      fd={fdOf(selected)} onOpenFull={openFull(selected)} /> : null}
          </div>
        </div>
      ) : list}
      <div style={{ color: T.muted2, fontSize: 11, marginTop: 10, lineHeight: 1.5 }}>
        Each square is one {sport === 'tennis' ? 'match' : 'game'} against tonight's line, oldest to newest.
        {sport === 'tennis'
          ? ' The matchup grade (Aces only) reads the opponent as a returner — A the softest fifth of the field, F the toughest.'
          : ' The matchup grade reads the opponent\'s defence on the stat — A the softest fifth of the league, F the toughest.'}
        {' '}History and context, not a pick.
      </div>
    </div>
  )
}
