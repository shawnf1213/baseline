// ── THE BOARD, IN THE CURRENT SITE'S FORMAT (operator 2026-11-23) ─────────────
// "the new website should use the board format of the current one shown to
// users, with the new information update, the blocks are not appealing,
// information is also hard to read slightly". So: the classic Screener
// (mobile/Screener.jsx) — one dense row per prop, sortable columns, a pager —
// with the books layer's information added: the best price and its book, how
// many books and their lines, the no-vig chance, and L5 / L10 / L20 / H2H /
// SZN. Desktop is the table; a phone gets the screener's two-line rows.
//
// The line shown is OUR line where the model priced the prop (its projection,
// edge and confidence were computed on it); elsewhere the books' consensus.
// A best price at a different number says its number.
//
// Sorts (FREEZE_LOG 106, logic.js): Edge / Chance / EV / the hit windows each
// rank by their own number, and where we do not price a prop the Edge and
// Chance cells say what they read instead (the last-10 average, a sportsbook's
// no-vig price or the hit rate), dimmed. A sort no row can answer is not offered.
import { useEffect, useMemo, useState } from 'react'
import { T } from '../mobile/theme'
import PlayerPhoto from '../mobile/PlayerPhoto'
import { BOOKS, bookMeta, fmtAm, fmtLine, leadSide, pct, pickId, startLabel } from './data'
import { chanceOf, edgeOf, evOf, sortMetric, sortOptions, sortScore } from './logic'
import { EmptyState, Loading, Pills } from './ui'
import { LEAN, tint, useTheme } from './sportTheme'

const PAGE = 30
const HEAD = { fontSize: 10.5, fontWeight: 700, letterSpacing: 0.8, textTransform: 'uppercase', color: T.muted2 }
const pctTone = (p) => (p == null ? T.muted2 : p >= 60 ? LEAN.over : p <= 40 ? LEAN.under : T.white)
const PHOTO = { nba: 'nba', nfl: 'nfl', tennis: 'tennis' }

// one normalised row per prop (what every column reads)
function boardRow(r) {
  const o = r.ours || null
  const lean = leadSide(r)
  const line = o?.line ?? r.line
  const bestSide = r.best?.[lean] || null
  const lines = Object.values(r.books || {}).map(e => e.line ?? e.rung?.line).filter(x => x != null)
  const lo = lines.length ? Math.min(...lines) : null
  const hi = lines.length ? Math.max(...lines) : null
  const flip = (p) => (p == null ? null : lean === 'under' ? 100 - p : p)
  const h = r.hits || {}
  const ev = evOf(r, lean)
  return {
    r, key: `${r.player_key}|${r.market}`, lean, line,
    proj: o?.projection ?? null, edge: o ? (o.projection - o.line) : null,
    // a goblin / demon (FREEZE_LOG 120): our chance of the OVER, its only side
    conf: r.over_only ? (o?.over_chance != null ? Math.round(o.over_chance * 100) : null) : (o?.confidence ?? null),
    edgeM: edgeOf(r, lean), chance: chanceOf(r, lean),
    best: bestSide, bestEv: ev?.ev ?? null, evSrc: ev?.src || null,
    nBooks: r.n_books || Object.keys(r.books || {}).length, lo, hi,
    fair: r.fair ? r.fair[lean] : r.fair_book ? r.fair_book[lean] : null, fairSoft: !r.fair && !!r.fair_book,
    l5: flip(h.l5?.pct), l10: flip(h.l10?.pct), l20: flip(h.l20?.pct), h2h: flip(h.h2h?.pct), szn: flip(h.szn?.pct),
    v10: h.v10 || null, hitsAt: h.at ?? r.line, consensus: r.line,
  }
}

// the dimmed reading where we do not price a prop
const dimTone = (v) => (v == null ? T.muted2 : v > 0 ? tint(LEAN.over, 0.72) : v < 0 ? tint(LEAN.under, 0.72) : T.muted)
const SRC_TAG = { fair: 'FAIR', book: 'NO-VIG', form: 'FORM' }

function Bars({ values, line, w = 7, h = 26 }) {
  if (!values) return <span style={{ display: 'inline-block', width: w * 10 + 18, height: 2, background: T.glassLine }} />
  if (!values.length) return <span style={{ color: T.muted2, fontSize: 11 }}>no log</span>
  const v = values.slice(0, 10).slice().reverse()
  const max = Math.max(...v, typeof line === 'number' ? line : 0, 1)
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 2, height: h }} aria-hidden="true">
      {v.map((x, i) => (
        <span key={i} style={{ width: w, height: Math.max(3, (x / max) * h), borderRadius: '2px 2px 0 0',
                               background: typeof line !== 'number' ? T.muted : x > line ? LEAN.over : x < line ? LEAN.under : T.muted2,
                               opacity: 0.9 }} />
      ))}
    </div>
  )
}

// Chance: our confidence (the classic Conf cell); where we do not price the
// prop, the no-vig price or the hit rate it falls back to, dimmed, with its source
function ChanceCell({ b }) {
  if (typeof b.conf === 'number') return <ConfCell c={b.conf} />
  const c = b.chance
  if (!c) return <span style={{ color: T.muted2 }}>—</span>
  const p = Math.round(c.p * 100)
  const m = sortMetric(b.r, 'chance', b.lean)
  return (
    <span title={m?.detail} style={{ display: 'inline-flex', alignItems: 'baseline', gap: 6 }}>
      <b style={{ color: dimTone(p - 50), fontVariantNumeric: 'tabular-nums', fontSize: 13.5 }}>{p}</b>
      <span style={{ fontSize: 9.5, color: T.muted2, letterSpacing: 0.6, fontWeight: 700 }}>{SRC_TAG[c.src]}</span>
    </span>
  )
}

function ConfCell({ c }) {
  if (typeof c !== 'number') return <span style={{ color: T.muted2 }}>—</span>
  const tone = c >= 72 ? LEAN.over : c >= 64 ? T.white : T.muted
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
      <b style={{ color: tone, fontVariantNumeric: 'tabular-nums', minWidth: 20 }}>{Math.round(c)}</b>
      <span style={{ width: 46, height: 4, borderRadius: 2, background: 'rgba(255,255,255,0.08)', overflow: 'hidden' }}>
        <span style={{ display: 'block', height: '100%', width: `${Math.max(0, Math.min(100, (c - 50) * 2))}%`, background: tone }} />
      </span>
    </span>
  )
}

function BestCell({ b, lean, line, ev }) {
  if (!b.best) return <span style={{ color: T.muted2 }}>—</span>
  const m = bookMeta(b.best.book)
  // the best price is at the books' consensus number; name it when it is not the row's
  return (
    <span style={{ display: 'block', lineHeight: 1.25 }}>
      <b style={{ color: T.white, fontVariantNumeric: 'tabular-nums' }}>{lean === 'under' ? 'U' : 'O'}{b.consensus !== line ? ` ${fmtLine(b.consensus)}` : ''} {fmtAm(b.best.price)}</b>
      <span style={{ display: 'block', fontSize: 11, color: m.color, fontWeight: 700 }}>
        {m.short}{ev != null ? <span style={{ color: ev >= 0 ? LEAN.over : T.muted2, marginLeft: 6 }}>EV {ev >= 0 ? '+' : ''}{(ev * 100).toFixed(1)}%</span> : null}
      </span>
    </span>
  )
}

// `sk`: the column sorts by logic.js's sortScore for that sort; `sort`: its own value
const COLS_ALL = [
  { key: 'player', label: 'Lines', w: 'minmax(230px, 2.4fr)', sort: b => b.r.player },
  { key: 'chart', label: 'L10', w: '100px' },
  { key: 'proj', label: 'Proj', w: '62px', sort: b => b.proj },
  { key: 'edge', label: 'Edge', w: '64px', sk: 'edge' },
  { key: 'best', label: 'Best', w: '118px', sk: 'ev' },
  { key: 'books', label: 'Books', w: '86px', sort: b => b.nBooks },
  { key: 'fair', label: 'Fair', w: '56px', sort: b => b.fair, wideOnly: true },
  { key: 'l5', label: 'L5', w: '48px', sk: 'l5' },
  { key: 'l10', label: 'L10', w: '48px', sk: 'l10' },
  { key: 'l20', label: 'L20', w: '48px', sk: 'l20', wideOnly: true },
  { key: 'h2h', label: 'H2H', w: '48px', sk: 'h2h', wideOnly: true },
  { key: 'szn', label: 'SZN', w: '48px', sk: 'szn', wideOnly: true },
  { key: 'conf', label: 'Chance', w: '104px', sk: 'chance' },
  { key: 'matchup', label: 'Matchup', w: 'minmax(120px, 1.1fr)', sk: 'time' },
  { key: 'add', label: '', w: '44px' },
]
const colSortKey = (c) => c.sk || c.key
const SORT_KEYS = new Set(['edge', 'chance', 'ev', 'l5', 'l10', 'l20', 'h2h', 'szn', 'time'])

function useMinWidth(px) {
  const q = `(min-width: ${px}px)`
  const get = () => typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia(q).matches
  const [on, setOn] = useState(get)
  useEffect(() => {
    if (!window.matchMedia) return undefined
    const mq = window.matchMedia(q)
    const f = (e) => setOn(e.matches)
    if (mq.addEventListener) mq.addEventListener('change', f); else mq.addListener(f)
    return () => { if (mq.removeEventListener) mq.removeEventListener('change', f); else mq.removeListener(f) }
  }, [q])
  return on
}

function Pager({ page, pages, onPage, total }) {
  if (pages <= 1) return null
  const btn = (label, to, dis) => (
    <button disabled={dis} onClick={() => onPage(to)} style={{
      padding: '7px 12px', borderRadius: 10, border: `1px solid ${T.glassLine}`, background: 'rgba(255,255,255,0.03)',
      color: dis ? T.muted2 : T.white, cursor: dis ? 'default' : 'pointer', fontWeight: 700, fontSize: 13 }}>{label}</button>
  )
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10, marginTop: 14 }}>
      {btn('‹ Prev', page - 1, page <= 0)}
      <span style={{ color: T.muted, fontSize: 13 }}>Page {page + 1} of {pages} · {total} props</span>
      {btn('Next ›', page + 1, page >= pages - 1)}
    </div>
  )
}

export default function BoardTable({ rows, total, loading, error, slip, onPick, onOpen, wide, extra }) {
  const th = useTheme()
  const roomy = useMinWidth(1500)
  const [sort, setSort] = useState({ key: 'edge', dir: -1 })
  const [page, setPage] = useState(0)
  const [market, setMarket] = useState('all')
  const [q, setQ] = useState('')
  const [book, setBook] = useState('all')

  const markets = useMemo(() => {
    const m = new Map()
    // a goblin / demon card's label names it (FREEZE_LOG 120); the filter keeps the market's own name
    for (const r of rows || []) m.set(r.market, { key: r.market, label: r.market_label_base || r.market_label, n: (m.get(r.market)?.n || 0) + 1 })
    return [{ key: 'all', label: 'All props' }, ...[...m.values()].sort((a, b) => b.n - a.n)]
  }, [rows])
  const bookOpts = useMemo(() => {
    const seen = new Set()
    for (const r of rows || []) Object.keys(r.books || {}).forEach(b => seen.add(b))
    return [{ key: 'all', label: 'All books' }, ...Object.keys(BOOKS).filter(b => seen.has(b)).map(b => ({ key: b, label: BOOKS[b].label }))]
  }, [rows])
  const all = useMemo(() => (rows || []).map(boardRow), [rows])
  const cols = useMemo(() => (wide ? COLS_ALL.filter(c => roomy || !c.wideOnly) : []), [wide, roomy])
  const grid = cols.map(c => c.w).join(' ')

  const filtered = useMemo(() => {
    const qq = q.trim().toLowerCase()
    return all
      .filter(b => market === 'all' || b.r.market === market)
      .filter(b => book === 'all' || b.r.books?.[book])
      .filter(b => !qq || b.r.player.toLowerCase().includes(qq) || (b.r.team || '').toLowerCase().includes(qq))
  }, [all, market, book, q])
  // the sorts these rows can answer; a chosen one they cannot falls back to the first
  const sortOpts = useMemo(() => sortOptions(filtered.map(b => b.r)), [filtered])
  const sortKey = !SORT_KEYS.has(sort.key) || sortOpts.some(o => o.key === sort.key) ? sort.key : (sortOpts[0]?.key || 'time')
  const list = useMemo(() => {
    const col = COLS_ALL.find(c => colSortKey(c) === sortKey)
    const val = (b) => (col?.sk ? sortScore(b.r, col.sk, b.lean) : col?.sort ? col.sort(b) : null)
    return filtered.map((b, i) => [val(b), i, b])
      .sort(([va, ia], [vb, ib]) => {
        if (va == null || vb == null) return (va == null) - (vb == null) || ia - ib   // unanswered last, in order
        if (typeof va === 'string') return va.localeCompare(vb) * -sort.dir || ia - ib
        return (va - vb) * sort.dir || ia - ib
      })
      .map(x => x[2])
  }, [filtered, sortKey, sort.dir])
  useEffect(() => { setPage(0) }, [market, book, q, sort])     // eslint-disable-line react-hooks/set-state-in-effect
  const pages = Math.max(1, Math.ceil(list.length / PAGE))
  const pg = Math.min(page, pages - 1)
  const pageRows = list.slice(pg * PAGE, pg * PAGE + PAGE)
  const picked = useMemo(() => new Set((slip || []).map(pickId)), [slip])

  if (loading && !rows?.length) return <Loading />
  if (error && !rows?.length) return <EmptyState title="The books did not answer" hint={String(error)} />
  if (!rows?.length) return <EmptyState title="No lines yet" hint="Nothing is posted for this sport right now. Lines appear as the books open them." />

  const filters = (
    <div style={{ marginBottom: 12 }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 10 }}>
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search players or teams"
               style={{ flex: 1, minWidth: 0, background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLine}`,
                        borderRadius: 12, padding: '10px 12px', color: T.white, fontSize: 14, outline: 'none' }} />
        <select value={book} onChange={e => setBook(e.target.value)} style={{ background: T.card, color: T.white,
                border: `1px solid ${T.glassLine}`, borderRadius: 12, padding: '10px', fontSize: 13.5 }}>
          {bookOpts.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
      </div>
      <Pills options={markets.slice(0, 16)} value={market} onChange={setMarket} size="sm" />
      {!wide ? (
        <div style={{ marginTop: 8 }}>
          <Pills size="sm" value={sortKey} options={sortOpts}
                 onChange={(k) => setSort(s => ({ key: k, dir: s.key === k ? -s.dir : -1 }))} />
        </div>
      ) : null}
      <div style={{ fontSize: 12, color: T.muted2, marginTop: 8 }}>
        {list.length} props{total && total > (rows || []).length ? ` · the top ${(rows || []).length} of ${total} tonight` : ''}
        {wide ? ' · click a column to sort' : ''}
      </div>
    </div>
  )

  // the current board's round "+" (classic SlipAdd): adds the lean side, at the
  // best price, to My Picks; a tick once it is in
  const addBtn = (b, size = 28) => {
    const on = picked.has(pickId({ ...b.r, side: b.lean }))
    return (
      <button data-add aria-label={on ? 'In My Picks' : 'Add to My Picks'} title={on ? 'In My Picks' : 'Add to My Picks'}
              onClick={(e) => { e.stopPropagation(); onPick?.(b.r, b.lean, b.best) }} style={{
        width: size, height: size, borderRadius: '50%', cursor: 'pointer', padding: 0, fontWeight: 900,
        fontSize: size * 0.55, lineHeight: 1, display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
        border: `1.5px solid ${on ? th.primary : T.glassLineHi}`, background: on ? th.primary : 'transparent',
        color: on ? th.on : T.white }}>{on ? '✓' : '+'}</button>
    )
  }

  // ── phone: the screener's two-line rows ──
  if (!wide) {
    return (
      <div>
        {filters}
        <div style={{ background: T.card, border: `1px solid ${T.glassLine}`, borderRadius: 14, overflow: 'hidden' }}>
          {pageRows.map(b => {
            const lt = b.lean === 'under' ? LEAN.under : LEAN.over
            return (
              <div key={b.key} onClick={() => onOpen?.(b.r)} style={{
                position: 'relative', display: 'grid', gridTemplateColumns: '40px minmax(0, 1fr) 58px 30px', alignItems: 'center', gap: 9,
                padding: '11px 10px 11px 12px', borderBottom: '1px solid rgba(150,170,255,0.08)', cursor: 'pointer' }}>
                {b.proj != null ? <span aria-hidden style={{ position: 'absolute', left: 0, top: 10, bottom: 10, width: 3,
                                                           borderRadius: '0 2px 2px 0', background: lt }} /> : null}
                <PlayerPhoto name={b.r.player} size={38} ring={false} sport={PHOTO[b.r.sport] || 'nba'} />
                <span style={{ minWidth: 0 }}>
                  <span style={{ display: 'block', color: T.white, fontWeight: 700, fontSize: 14, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{b.r.player}</span>
                  <span style={{ display: 'block', color: T.muted, fontSize: 12.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    <b style={{ color: lt }}>{b.lean === 'under' ? 'U' : 'O'}</b> {fmtLine(b.line)} {b.r.market_label}
                    <span style={{ color: T.muted2 }}> · {startLabel(b.r.start)}</span>
                  </span>
                  <span style={{ display: 'block', fontSize: 11.5, color: T.muted2, marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {b.best ? <>Best <b style={{ color: T.white }}>{fmtAm(b.best.price)}</b> <b style={{ color: bookMeta(b.best.book).color }}>{bookMeta(b.best.book).short}</b> · </> : null}
                    {b.nBooks} book{b.nBooks === 1 ? '' : 's'}{b.fair != null ? <> · {b.fairSoft ? `${(b.r.fair_book?.from || []).map(x => bookMeta(x).short).join('/')} no-vig` : 'fair'} {pct(b.fair)}</> : null}
                  </span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
                    <Bars values={b.v10} line={b.hitsAt} w={5} h={16} />
                    <span style={{ fontSize: 11, color: T.muted2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', minWidth: 0 }}>
                      L5 <b style={{ color: pctTone(b.l5) }}>{b.l5 == null ? '—' : `${b.l5}%`}</b>
                      {' · '}L10 <b style={{ color: pctTone(b.l10) }}>{b.l10 == null ? '—' : `${b.l10}%`}</b>
                      {' · '}L20 <b style={{ color: pctTone(b.l20) }}>{b.l20 == null ? '—' : `${b.l20}%`}</b>
                    </span>
                  </span>
                </span>
                {b.proj != null ? (
                  <span style={{ textAlign: 'right' }}>
                    <span style={{ display: 'block', color: T.white, fontWeight: 800, fontSize: 16, fontVariantNumeric: 'tabular-nums' }}>
                      {fmtLine(b.proj)}
                    </span>
                    <span style={{ display: 'block', fontSize: 12, fontWeight: 700, color: b.edge == null ? T.muted2 : b.edge > 0 ? LEAN.over : LEAN.under }}>
                      {b.edge == null ? '' : `${b.edge > 0 ? '+' : ''}${b.edge.toFixed(1)}`}
                    </span>
                    <span style={{ display: 'block', fontSize: 11, color: T.muted2 }}>
                      {b.conf != null ? <>conf <b style={{ color: b.conf >= 72 ? LEAN.over : T.white }}>{Math.round(b.conf)}</b></> : null}
                    </span>
                  </span>
                ) : (() => {
                  // not ours: the number the active sort ranks by, and what it is
                  const m = sortMetric(b.r, sortKey, b.lean)
                  return (
                    <span style={{ textAlign: 'right' }} title={m?.detail}>
                      <span style={{ display: 'block', fontWeight: 800, fontSize: 15, fontVariantNumeric: 'tabular-nums',
                                     color: !m ? T.muted2 : m.tone === 'good' ? LEAN.over : m.tone === 'bad' ? LEAN.under : T.white }}>
                        {m ? m.text : '—'}{m && /^l|^h|^s/.test(sortKey) ? '%' : ''}
                      </span>
                      <span style={{ display: 'block', fontSize: 9.5, color: T.muted2, letterSpacing: 0.6, fontWeight: 700 }}>{m?.label || ''}</span>
                    </span>
                  )
                })()}
                <span style={{ justifySelf: 'end' }}>{addBtn(b, 26)}</span>
              </div>
            )
          })}
        </div>
        <Pager page={pg} pages={pages} onPage={setPage} total={list.length} />
      </div>
    )
  }

  // ── desktop: the screener table ──
  const head = (
    <div style={{ display: 'grid', gridTemplateColumns: grid, alignItems: 'center', gap: 10, padding: '11px 16px',
                  borderBottom: `1px solid ${T.glassLine}`, position: 'sticky', top: 0, background: T.card, zIndex: 1 }}>
      {cols.map(c => {
        const k = colSortKey(c)
        const on = sortKey === k
        const can = !!(c.sort || c.sk)
        return (
          <button key={c.key} disabled={!can} onClick={() => setSort(s => ({ key: k, dir: s.key === k ? -s.dir : -1 }))}
                  style={{ ...HEAD, background: 'transparent', border: 'none', padding: 0, textAlign: 'left',
                           cursor: can ? 'pointer' : 'default', color: on ? T.white : T.muted2 }}>
            {c.label}{on ? (sort.dir < 0 ? ' ▼' : ' ▲') : ''}
          </button>
        )
      })}
    </div>
  )
  return (
    <div>
      {filters}
      <div style={{ background: T.card, border: `1px solid ${T.glassLine}`, borderRadius: 14, overflow: 'hidden' }}>
        {head}
        {pageRows.map(b => {
          const lt = b.lean === 'under' ? LEAN.under : LEAN.over
          return (
            <div key={b.key} onClick={() => onOpen?.(b.r)} style={{
              display: 'grid', gridTemplateColumns: grid, alignItems: 'center', gap: 10, cursor: 'pointer',
              padding: '10px 16px', borderBottom: '1px solid rgba(255,255,255,0.05)' }}
              onMouseEnter={e => { e.currentTarget.style.background = 'rgba(255,255,255,0.03)' }}
              onMouseLeave={e => { e.currentTarget.style.background = 'transparent' }}>
              {cols.map(c => {
                switch (c.key) {
                  case 'player': return (
                    <span key={c.key} style={{ display: 'flex', alignItems: 'center', gap: 11, minWidth: 0 }}>
                      <PlayerPhoto name={b.r.player} size={38} ring={false} sport={PHOTO[b.r.sport] || 'nba'} />
                      <span style={{ minWidth: 0 }}>
                        <span style={{ display: 'flex', alignItems: 'baseline', gap: 6, minWidth: 0 }}>
                          <span style={{ color: T.white, fontWeight: 700, fontSize: 14.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{b.r.player}</span>
                          {b.r.team ? <span style={{ color: T.muted2, fontSize: 11, whiteSpace: 'nowrap' }}>{b.r.team}</span> : null}
                        </span>
                        <span style={{ display: 'block', fontSize: 13, color: T.muted, marginTop: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          <b style={{ color: lt }}>{b.lean === 'under' ? 'U' : 'O'}</b> {fmtLine(b.line)} {b.r.market_label}
                        </span>
                      </span>
                    </span>
                  )
                  case 'chart': return <span key={c.key}><Bars values={b.v10} line={b.hitsAt} /></span>
                  case 'proj': return (
                    <span key={c.key} style={{ color: T.white, fontWeight: 700, fontSize: 14.5, fontVariantNumeric: 'tabular-nums' }}>
                      {b.proj == null ? <span style={{ color: T.muted2 }}>—</span> : fmtLine(b.proj)}
                      {b.proj != null ? <span style={{ color: lt, fontSize: 10, marginLeft: 3 }}>{b.lean === 'under' ? '▼' : '▲'}</span> : null}
                    </span>
                  )
                  case 'edge': {
                    if (b.edge != null) return (
                      <span key={c.key} style={{ color: b.edge > 0 ? LEAN.over : LEAN.under, fontWeight: 700, fontSize: 14, fontVariantNumeric: 'tabular-nums' }}>
                        {`${b.edge > 0 ? '+' : ''}${b.edge.toFixed(1)}`}
                      </span>
                    )
                    // not ours: the last-10 average against the line, dimmed
                    const e = b.edgeM
                    const d = e ? e.ref - e.at : null
                    return (
                      <span key={c.key} title={e ? `Last-10 average ${fmtLine(e.ref)} vs ${fmtLine(e.at)} (not a Baseline projection)` : undefined}
                            style={{ display: 'block', lineHeight: 1.2, color: dimTone(d), fontWeight: 600, fontSize: 13, fontVariantNumeric: 'tabular-nums' }}>
                        {d == null ? '—' : `${d > 0 ? '+' : ''}${d.toFixed(1)}`}
                        {d != null ? <span style={{ display: 'block', fontSize: 9, color: T.muted2, letterSpacing: 0.6, fontWeight: 700 }}>L10 AVG</span> : null}
                      </span>
                    )
                  }
                  case 'best': return (
                    <span key={c.key} title={b.evSrc === 'book' ? `EV against ${(b.r.fair_book?.from || []).map(x => bookMeta(x).label).join(', ')}'s no-vig price (no sharp book prices this line)` : undefined}>
                      <BestCell b={b} lean={b.lean} line={b.line} ev={b.bestEv} />
                    </span>
                  )
                  case 'books': return (
                    <span key={c.key} style={{ display: 'block', lineHeight: 1.25 }}>
                      <b style={{ color: T.white }}>{b.nBooks}</b>
                      <span style={{ display: 'block', fontSize: 11, color: T.muted2, fontVariantNumeric: 'tabular-nums' }}>
                        {b.lo == null ? '' : b.lo === b.hi ? fmtLine(b.lo) : `${fmtLine(b.lo)}–${fmtLine(b.hi)}`}
                      </span>
                    </span>
                  )
                  case 'fair': return (
                    <b key={c.key} title={b.fairSoft ? `${(b.r.fair_book?.from || []).map(x => bookMeta(x).label).join(', ')} no-vig (no sharp book prices this line)` : undefined}
                       style={{ color: b.fair == null ? T.muted2 : b.fairSoft ? T.muted : T.white, fontSize: 13.5 }}>
                      {b.fair == null ? '—' : pct(b.fair)}
                    </b>
                  )
                  case 'l5': case 'l10': case 'l20': case 'h2h': case 'szn': {
                    const v = b[c.key]
                    return <b key={c.key} style={{ color: pctTone(v), fontSize: 13.5 }}>{v == null ? '—' : `${v}%`}</b>
                  }
                  case 'conf': return <span key={c.key}><ChanceCell b={b} /></span>
                  case 'matchup': return (
                    <span key={c.key} style={{ minWidth: 0, lineHeight: 1.25 }}>
                      <span style={{ display: 'block', color: T.white, fontSize: 12.5, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {b.r.away && b.r.home ? `${b.r.away} @ ${b.r.home}` : b.r.opponent ? `vs ${b.r.opponent}` : '—'}
                      </span>
                      <span style={{ display: 'block', color: T.muted2, fontSize: 11 }}>{startLabel(b.r.start)}</span>
                      {extra ? extra(b.r) : null}
                    </span>
                  )
                  case 'add': return <span key={c.key} style={{ justifySelf: 'end' }}>{addBtn(b)}</span>
                  default: return null
                }
              })}
            </div>
          )
        })}
      </div>
      <Pager page={pg} pages={pages} onPage={setPage} total={list.length} />
    </div>
  )
}
