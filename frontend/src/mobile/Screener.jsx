import { useMemo, useState } from 'react'
import { T, G, grad, useIsWide } from './theme'
import { Pager, Spinner } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { TeamMark } from './nflviz'
import { SlipAdd } from './SlipSheet'
import { useRowHistory, hitRate } from './rowHistory'
import { gameTime } from './games'
import { FdOdds } from './hitbits'
import { useFanduel, fanduelFor } from './fanduel'

// ── THE SCREENER (website revamp, 2026-10-21) ────────────────────────────────
// Operator: "our website is still nowhere near as visually appealing" — next
// to a screener that shows every prop as one dense row. One row per prop:
// the player and the line, his last ten against it as bars, our projection
// and edge, his L10 and L5 hit rates, our confidence and the matchup. Sorted
// by any column; every row opens the prop page. Rows arrive normalised from
// the board (see BoardTab): {key, sport, player, team, pos, opponent, prop,
// propLabel, line, lean, projection, edge, confidence, start, raw, leg, star}.
const PAGE = 30
const HEAD = { fontSize: 10.5, fontWeight: 700, letterSpacing: 0.8, textTransform: 'uppercase', color: T.muted2 }

const pctTone = (p) => (p == null ? T.muted2 : p >= 60 ? T.green : p <= 40 ? T.red : T.white)
const one = (x) => (typeof x === 'number' ? x.toFixed(1) : '—')

function Bars({ values, line, w = 7, h = 26 }) {
  if (!values) return <span style={{ display: 'inline-block', width: w * 10 + 18, height: 2, background: T.glassLine }} />
  if (!values.length) return <span style={{ color: T.muted2, fontSize: 11 }}>no log</span>
  const v = values.slice(0, 10).slice().reverse()
  const max = Math.max(...v, typeof line === 'number' ? line : 0, 1)
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 2, height: h }} aria-hidden="true">
      {v.map((x, i) => (
        <span key={i} style={{
          width: w, height: Math.max(3, (x / max) * h), borderRadius: '2px 2px 0 0',
          background: typeof line !== 'number' ? T.muted : x > line ? T.green : x < line ? T.red : T.muted2,
          opacity: 0.9,
        }} />
      ))}
    </div>
  )
}

function ConfCell({ c }) {
  if (typeof c !== 'number') return <span style={{ color: T.muted2 }}>—</span>
  const tone = c >= 72 ? T.green : c >= 64 ? T.white : T.muted
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
      <b style={{ color: tone, fontVariantNumeric: 'tabular-nums', minWidth: 20 }}>{Math.round(c)}</b>
      <span style={{ width: 46, height: 4, borderRadius: 2, background: 'rgba(255,255,255,0.08)', overflow: 'hidden' }}>
        <span style={{ display: 'block', height: '100%', width: `${Math.max(0, Math.min(100, (c - 50) * 2))}%`,
                       background: tone }} />
      </span>
    </span>
  )
}

function Matchup({ r }) {
  const team = r.sport === 'nba' || r.sport === 'nfl'
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
      {team ? <TeamMark abbr={r.opponent} size={22} sport={r.sport} />
        : <PlayerPhoto name={r.opponent} size={22} ring={false} sport="tennis" />}
      <span style={{ minWidth: 0 }}>
        <span style={{ display: 'block', color: T.white, fontSize: 12.5, fontWeight: 600, whiteSpace: 'nowrap',
                       overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {team ? `vs ${r.opponent}` : String(r.opponent || '').split(' ').pop()}
        </span>
        <span style={{ display: 'block', color: T.muted2, fontSize: 10.5, whiteSpace: 'nowrap' }}>{gameTime(r.start)}</span>
      </span>
    </span>
  )
}

const COLS = [
  { key: 'player', label: 'Lines', w: 'minmax(220px, 2.4fr)' },
  { key: 'l10chart', label: 'L10', w: '104px' },
  { key: 'projection', label: 'Proj', w: '64px', sort: r => r.projection },
  { key: 'edge', label: 'Edge', w: '64px', sort: r => (typeof r.edge === 'number' ? Math.abs(r.edge) : null) },
  { key: 'l10', label: 'L10 %', w: '62px' },
  { key: 'l5', label: 'L5 %', w: '58px' },
  { key: 'confidence', label: 'Conf', w: '96px', sort: r => r.confidence },
  { key: 'matchup', label: 'Matchup', w: 'minmax(120px, 1.1fr)', sort: r => r.start },
  { key: 'add', label: '', w: '44px' },
]

export default function Screener({ rows = [], loading, title, sub, right, onOpen, empty }) {
  const wide = useIsWide()
  const [sort, setSort] = useState({ key: 'confidence', dir: -1 })
  const [page, setPage] = useState(0)
  const hist = useRowHistory(useMemo(() => rows.slice(0, 200), [rows]))
  // FanDuel's line and prices under each line FanDuel lists (operator
  // 2026-11-04). One shared read per sport; a row FanDuel does not list, or
  // a read that has not answered, draws exactly what it drew before.
  const fdIdx = useFanduel(rows[0]?.sport)
  const fdOf = (r) => fanduelFor(fdIdx, { player: r.player, prop: r.prop, line: r.line,
                                          opponent: r.opponent, start: r.start })

  const sorted = useMemo(() => {
    const col = COLS.find(c => c.key === sort.key)
    const val = (r) => {
      if (sort.key === 'l10' || sort.key === 'l5') return hitRate(hist(r), r.line, sort.key === 'l10' ? 10 : 5)?.pct ?? null
      return col?.sort ? col.sort(r) : null
    }
    return rows.slice().sort((a, b) => {
      if (a.star !== b.star) return (b.star ? 1 : 0) - (a.star ? 1 : 0)
      const va = val(a), vb = val(b)
      if (va == null && vb == null) return 0
      if (va == null) return 1
      if (vb == null) return -1
      return (va - vb) * sort.dir
    })
  }, [rows, sort, hist])
  const pages = Math.max(1, Math.ceil(sorted.length / PAGE))
  const pg = Math.min(page, pages - 1)
  const pageRows = sorted.slice(pg * PAGE, pg * PAGE + PAGE)
  const cols = wide ? COLS : COLS.filter(c => ['player', 'l10chart', 'projection', 'confidence'].includes(c.key))
  const grid = cols.map(c => c.w).join(' ')

  const head = (
    <div style={{ display: 'grid', gridTemplateColumns: grid, alignItems: 'center', gap: 10,
                  padding: '10px 14px', borderBottom: `1px solid ${T.glassLine}` }}>
      {cols.map(c => {
        const sortable = !!c.sort || c.key === 'l10' || c.key === 'l5'
        const on = sort.key === c.key
        return (
          <button key={c.key} disabled={!sortable}
                  onClick={() => setSort(s => ({ key: c.key, dir: s.key === c.key ? -s.dir : -1 }))}
                  style={{ ...HEAD, background: 'transparent', border: 'none', padding: 0, textAlign: 'left',
                           cursor: sortable ? 'pointer' : 'default', color: on ? T.white : T.muted2 }}>
            {c.label}{on ? (sort.dir < 0 ? ' ▼' : ' ▲') : ''}
          </button>
        )
      })}
    </div>
  )

  if (!wide) {
    return (
      <PhoneScreener title={title} sub={sub} right={right} loading={loading} empty={empty}
                     rows={rows} pageRows={pageRows} hist={hist} sort={sort} setSort={setSort}
                     pg={pg} pages={pages} setPage={setPage} total={sorted.length} onOpen={onOpen}
                     fdOf={fdOf} />
    )
  }

  return (
    <div style={{ display: 'grid', gap: 18, alignItems: 'start',
                  gridTemplateColumns: wide ? 'minmax(0, 1fr) 320px' : '1fr' }}>
      <div style={{ minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h1 style={{ margin: 0, fontFamily: T.font, fontWeight: 800, fontSize: 26, color: T.white, letterSpacing: -0.3 }}>{title}</h1>
            {sub ? <div style={{ color: T.muted, fontSize: 13, marginTop: 4, display: 'flex', alignItems: 'center', gap: 8 }}>{sub}</div> : null}
          </div>
          {right}
        </div>
        <div style={{ background: T.card, border: `1px solid ${T.glassLine}`, borderRadius: 14, overflow: 'hidden' }}>
          {head}
          {loading ? <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><Spinner /></div>
            : !pageRows.length ? <div style={{ color: T.muted, padding: 28, textAlign: 'center' }}>{empty || 'No props match.'}</div>
              : pageRows.map(r => {
                const values = hist(r)
                const l10 = hitRate(values, r.line, 10)
                const l5 = hitRate(values, r.line, 5)
                const leanUp = r.lean === 'OVER'
                const lt = r.lean === 'OVER' ? T.green : r.lean === 'UNDER' ? T.red : T.muted2
                return (
                  <div key={r.key} onClick={() => onOpen?.(r)} className="tap-press" style={{
                    display: 'grid', gridTemplateColumns: grid, alignItems: 'center', gap: 10, cursor: 'pointer',
                    padding: '9px 14px', borderBottom: `1px solid rgba(255,255,255,0.05)`,
                  }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.03)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'transparent' }}>
                    {cols.map(c => {
                      switch (c.key) {
                        case 'player': return (
                          <span key={c.key} style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
                            <PlayerPhoto name={r.player} size={36} ring={false} sport={r.sport} />
                            <span style={{ minWidth: 0 }}>
                              <span style={{ display: 'flex', alignItems: 'baseline', gap: 6, minWidth: 0 }}>
                                <span style={{ color: T.white, fontWeight: 700, fontSize: 14, whiteSpace: 'nowrap',
                                               overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.player}</span>
                                {r.star ? <span title="Pick of the Day">⭐</span> : null}
                                {r.tag ? <span style={{ color: T.muted2, fontSize: 10.5, whiteSpace: 'nowrap' }}>{r.tag}</span> : null}
                              </span>
                              <span style={{ display: 'block', fontSize: 12.5, color: T.muted, marginTop: 1, whiteSpace: 'nowrap',
                                             overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                <b style={{ color: lt }}>{r.lean ? r.lean[0] : '·'}</b> {r.line} {r.propLabel}
                              </span>
                              <FdOdds fd={fdOf(r)} block label="FanDuel" side={r.lean} />
                            </span>
                          </span>
                        )
                        case 'l10chart': return <span key={c.key}><Bars values={values} line={r.line} /></span>
                        case 'projection': return (
                          <span key={c.key} style={{ color: T.white, fontWeight: 700, fontSize: 14, fontVariantNumeric: 'tabular-nums' }}>
                            {r.state === 'loading' ? <Spinner size={12} /> : one(r.projection)}
                            {r.lean ? <span style={{ color: lt, fontSize: 10, marginLeft: 3 }}>{leanUp ? '▲' : '▼'}</span> : null}
                          </span>
                        )
                        case 'edge': return (
                          <span key={c.key} style={{ color: typeof r.edge !== 'number' ? T.muted2 : r.edge > 0 ? T.green : T.red,
                                                     fontWeight: 700, fontSize: 13.5, fontVariantNumeric: 'tabular-nums' }}>
                            {typeof r.edge === 'number' ? `${r.edge > 0 ? '+' : ''}${r.edge.toFixed(1)}` : '—'}
                          </span>
                        )
                        case 'l10': return <b key={c.key} style={{ color: pctTone(l10?.pct), fontSize: 13.5 }}>{l10 ? `${l10.pct}%` : '—'}</b>
                        case 'l5': return <b key={c.key} style={{ color: pctTone(l5?.pct), fontSize: 13.5 }}>{l5 ? `${l5.pct}%` : '—'}</b>
                        case 'confidence': return <span key={c.key}><ConfCell c={r.confidence} /></span>
                        case 'matchup': return <span key={c.key} style={{ minWidth: 0 }}><Matchup r={r} /></span>
                        case 'add': return <span key={c.key} onClick={e => e.stopPropagation()}>{r.leg ? <SlipAdd leg={r.leg} size={26} /> : null}</span>
                        default: return null
                      }
                    })}
                  </div>
                )
              })}
        </div>
        <Pager page={pg} pages={pages} onPage={setPage} total={sorted.length} label="props" />
      </div>
      {wide ? <Rail rows={rows} hist={hist} onOpen={onOpen} /> : null}
    </div>
  )
}

// ── THE RIGHT RAIL ───────────────────────────────────────────────────────────
function RailCard({ title, children }) {
  return (
    <div style={{ background: T.card, border: `1px solid ${T.glassLine}`, borderRadius: 14, padding: 12, marginBottom: 14 }}>
      <div style={{ color: T.white, fontWeight: 800, fontSize: 14, marginBottom: 8 }}>{title}</div>
      {children}
    </div>
  )
}

function RailRow({ r, right, sub, onOpen }) {
  const lt = r.lean === 'OVER' ? T.green : r.lean === 'UNDER' ? T.red : T.muted2
  return (
    <div onClick={() => onOpen?.(r)} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 0', cursor: 'pointer',
                                              borderTop: `1px solid rgba(255,255,255,0.05)` }}>
      <PlayerPhoto name={r.player} size={32} ring={false} sport={r.sport} />
      <span style={{ flex: 1, minWidth: 0 }}>
        <span style={{ display: 'block', color: T.white, fontWeight: 700, fontSize: 13, whiteSpace: 'nowrap',
                       overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.player}</span>
        <span style={{ display: 'block', color: T.muted, fontSize: 11.5, whiteSpace: 'nowrap', overflow: 'hidden',
                       textOverflow: 'ellipsis' }}>
          {sub || <><b style={{ color: lt }}>{r.lean ? r.lean[0] : ''}</b> {r.line} {r.propLabel}</>}
        </span>
      </span>
      {right}
    </div>
  )
}

function Rail({ rows, hist, onOpen }) {
  const priced = rows.filter(r => typeof r.confidence === 'number' && typeof r.edge === 'number')
  const top = priced.slice().sort((a, b) => b.confidence - a.confidence).slice(0, 4)
  const edges = priced.slice()
    .sort((a, b) => Math.abs(b.edge) / Math.max(1, b.line) - Math.abs(a.edge) / Math.max(1, a.line)).slice(0, 5)
  const hot = priced.map(r => ({ r, h: hitRate(hist(r), r.line, 5) }))
    .filter(({ r, h }) => h && h.n >= 5 && ((r.lean === 'OVER' && h.o >= 4) || (r.lean === 'UNDER' && h.o <= 1)))
    .sort((a, b) => b.r.confidence - a.r.confidence).slice(0, 5)
  return (
    <div style={{ position: 'sticky', top: 120 }}>
      <RailCard title="Top plays">
        {top.length ? top.map(r => (
          <RailRow key={r.key} r={r} onOpen={onOpen}
                   right={<b style={{ color: T.green, fontVariantNumeric: 'tabular-nums' }}>{Math.round(r.confidence)}</b>} />
        )) : <div style={{ color: T.muted2, fontSize: 12 }}>Pricing…</div>}
      </RailCard>
      <RailCard title="Biggest edges">
        {edges.map(r => (
          <RailRow key={r.key} r={r} onOpen={onOpen}
                   right={<b style={{ color: r.edge > 0 ? T.green : T.red, fontVariantNumeric: 'tabular-nums' }}>
                     {r.edge > 0 ? '+' : ''}{r.edge.toFixed(1)}</b>} />
        ))}
      </RailCard>
      <RailCard title="Hot streaks · L5">
        {hot.length ? hot.map(({ r, h }) => (
          <RailRow key={r.key} r={r} onOpen={onOpen}
                   right={<b style={{ color: T.green }}>{r.lean === 'OVER' ? `${h.o}/5` : `${h.n - h.o}/5`}</b>}
                   sub={<>{r.lean === 'OVER' ? 'Over' : 'Under'} {r.line} {r.propLabel} in {r.lean === 'OVER' ? h.o : h.n - h.o} of 5</>} />
        )) : <div style={{ color: T.muted2, fontSize: 12 }}>Streaks appear as each player's log loads.</div>}
      </RailCard>
    </div>
  )
}


// ── THE PHONE SCREENER ───────────────────────────────────────────────────────
// The same rows, two lines each: who and what on the left with his last ten,
// our number on the right. Sorting moves to chips; the rail's top plays
// become a strip to swipe above the list.
const PHONE_SORTS = [
  { key: 'confidence', label: 'Conf' }, { key: 'edge', label: 'Edge' },
  { key: 'l10', label: 'L10 %' }, { key: 'matchup', label: 'Time' },
]

function PhoneScreener({ title, sub, right, loading, empty, rows, pageRows, hist, sort, setSort,
                         pg, pages, setPage, total, onOpen, fdOf = () => null }) {
  const top = rows.filter(r => typeof r.confidence === 'number' && typeof r.edge === 'number')
    .sort((a, b) => b.confidence - a.confidence).slice(0, 5)
  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h1 style={{ margin: 0, fontFamily: T.font, fontWeight: 800, fontSize: 22, color: T.white, letterSpacing: -0.3 }}>{title}</h1>
          {sub ? <div style={{ color: T.muted, fontSize: 12.5, marginTop: 3, display: 'flex', alignItems: 'center', gap: 8 }}>{sub}</div> : null}
        </div>
        {right}
      </div>

      {top.length ? (
        <div className="no-scrollbar" style={{ display: 'flex', gap: 8, overflowX: 'auto', margin: '0 -16px 12px', padding: '0 16px' }}>
          {top.map(r => {
            const lt = r.lean === 'OVER' ? T.green : r.lean === 'UNDER' ? T.red : T.muted2
            return (
              <button key={r.key} onClick={() => onOpen?.(r)} style={{
                flexShrink: 0, width: 190, display: 'flex', alignItems: 'center', gap: 9, textAlign: 'left',
                padding: '9px 10px', borderRadius: 12, cursor: 'pointer', background: T.card,
                border: `1px solid ${T.glassLine}`,
              }}>
                <PlayerPhoto name={r.player} size={34} ring={false} sport={r.sport} />
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span style={{ display: 'block', color: T.white, fontWeight: 700, fontSize: 13, whiteSpace: 'nowrap',
                                 overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.player}</span>
                  <span style={{ display: 'block', color: T.muted, fontSize: 11.5, whiteSpace: 'nowrap', overflow: 'hidden',
                                 textOverflow: 'ellipsis' }}>
                    <b style={{ color: lt }}>{r.lean ? r.lean[0] : ''}</b> {r.line} {r.propLabel}</span>
                </span>
                <b style={{ color: T.green, fontSize: 14 }}>{Math.round(r.confidence)}</b>
              </button>
            )
          })}
        </div>
      ) : null}

      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
        <span style={{ ...HEAD, marginRight: 2 }}>Sort</span>
        {PHONE_SORTS.map(o => {
          const on = sort.key === o.key
          return (
            <button key={o.key}
                    onClick={() => setSort(s => ({ key: o.key, dir: s.key === o.key ? -s.dir : (o.key === 'matchup' ? 1 : -1) }))}
                    aria-pressed={on} style={{
              minHeight: 30, padding: '0 10px', borderRadius: 999, cursor: 'pointer',
              border: `1px solid ${on ? `${T.green}55` : T.glassLine}`,
              background: on ? `${T.green}14` : 'transparent', color: on ? T.green : T.muted,
              fontSize: 12, fontWeight: on ? 700 : 500,
            }}>{o.label}{on ? (sort.dir < 0 ? ' ▼' : ' ▲') : ''}</button>
          )
        })}
      </div>

      <div style={{ background: T.card, border: `1px solid ${T.glassLine}`, borderRadius: 14, overflow: 'hidden' }}>
        {loading ? <div style={{ display: 'flex', justifyContent: 'center', padding: 36 }}><Spinner /></div>
          : !pageRows.length ? <div style={{ color: T.muted, padding: 24, textAlign: 'center' }}>{empty || 'No props match.'}</div>
            : pageRows.map(r => {
              const values = hist(r)
              const l10 = hitRate(values, r.line, 10)
              const l5 = hitRate(values, r.line, 5)
              const lt = r.lean === 'OVER' ? T.green : r.lean === 'UNDER' ? T.red : T.muted2
              // THE LEAN AT A GLANCE (the app's 1.3 board rows): a stripe down
              // the row's edge and a ring round the face, in the lean's colours.
              const leanGrad = r.lean === 'OVER' ? G.over : r.lean === 'UNDER' ? G.under : null
              return (
                <div key={r.key} onClick={() => onOpen?.(r)} className="tap-press" style={{
                  position: 'relative',
                  display: 'grid', gridTemplateColumns: '40px minmax(0, 1fr) 58px 34px', alignItems: 'center', gap: 9,
                  padding: '10px 10px 10px 12px', borderBottom: '1px solid rgba(150,170,255,0.08)', cursor: 'pointer',
                }}>
                  {leanGrad ? <span aria-hidden style={{ position: 'absolute', left: 0, top: 10, bottom: 10, width: 3,
                                                         borderRadius: '0 2px 2px 0', background: grad(leanGrad, 180) }} /> : null}
                  <span style={{ borderRadius: '50%', padding: leanGrad ? 2 : 0, background: leanGrad ? lt : 'transparent',
                                 display: 'flex', width: 'fit-content' }}>
                    <PlayerPhoto name={r.player} size={leanGrad ? 36 : 40} ring={false} sport={r.sport} />
                  </span>
                  <span style={{ minWidth: 0 }}>
                    <span style={{ display: 'flex', alignItems: 'baseline', gap: 5, minWidth: 0 }}>
                      <span style={{ color: T.white, fontWeight: 700, fontSize: 14, whiteSpace: 'nowrap', overflow: 'hidden',
                                     textOverflow: 'ellipsis' }}>{r.player}</span>
                      {r.star ? <span>⭐</span> : null}
                      {r.tag ? <span style={{ color: T.muted2, fontSize: 10, whiteSpace: 'nowrap' }}>{r.tag}</span> : null}
                    </span>
                    <span style={{ display: 'block', color: T.muted, fontSize: 12.5, whiteSpace: 'nowrap', overflow: 'hidden',
                                   textOverflow: 'ellipsis' }}>
                      <b style={{ color: lt }}>{r.lean ? r.lean[0] : '·'}</b> {r.line} {r.propLabel}
                      <span style={{ color: T.muted2 }}> · {gameTime(r.start)}</span>
                    </span>
                    <FdOdds fd={fdOf(r)} block label="FanDuel" side={r.lean} />
                    <span style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
                      <Bars values={values} line={r.line} w={5} h={16} />
                      <span style={{ fontSize: 11, color: T.muted2, whiteSpace: 'nowrap' }}>
                        L10 <b style={{ color: pctTone(l10?.pct) }}>{l10 ? `${l10.pct}%` : '—'}</b>
                        <span> · L5 </span><b style={{ color: pctTone(l5?.pct) }}>{l5 ? `${l5.pct}%` : '—'}</b>
                      </span>
                    </span>
                  </span>
                  <span style={{ textAlign: 'right' }}>
                    <span style={{ display: 'block', color: T.white, fontWeight: 800, fontSize: 16, fontVariantNumeric: 'tabular-nums' }}>
                      {r.state === 'loading' ? <Spinner size={12} /> : one(r.projection)}
                    </span>
                    <span style={{ display: 'block', fontSize: 12, fontWeight: 700, fontVariantNumeric: 'tabular-nums',
                                   color: typeof r.edge !== 'number' ? T.muted2 : r.edge > 0 ? T.green : T.red }}>
                      {typeof r.edge === 'number' ? `${r.edge > 0 ? '+' : ''}${r.edge.toFixed(1)}` : '—'}
                    </span>
                    <span style={{ display: 'block', fontSize: 11, color: T.muted2 }}>
                      {typeof r.confidence === 'number'
                        ? <>conf <b style={{ color: r.confidence >= 72 ? T.green : T.white }}>{Math.round(r.confidence)}</b></>
                        : null}
                    </span>
                  </span>
                  <span onClick={e => e.stopPropagation()} style={{ justifySelf: 'end' }}>
                    {r.leg ? <SlipAdd leg={r.leg} size={24} /> : null}
                  </span>
                </div>
              )
            })}
      </div>
      <Pager page={pg} pages={pages} onPage={setPage} total={total} label="props" />
    </div>
  )
}
