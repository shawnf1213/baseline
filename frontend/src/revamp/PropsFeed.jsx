// The props feed (FREEZE_LOG 104): every prop for the sport with every book,
// sorted the way the reader asks — our edge, the chance, EV, or a hit window.
import { useMemo, useState } from 'react'
import { T } from '../mobile/theme'
import { BOOKS, leadSide, pickId } from './data'
import PropCard from './PropCard'
import { EmptyState, Loading, Pills } from './ui'

const SORTS = [
  { key: 'edge', label: 'Edge' }, { key: 'chance', label: 'Chance' }, { key: 'ev', label: 'EV' },
  { key: 'l5', label: 'L5' }, { key: 'l10', label: 'L10' }, { key: 'l20', label: 'L20' },
  { key: 'h2h', label: 'H2H' }, { key: 'szn', label: 'SZN' }, { key: 'time', label: 'Time' },
]
const PAGE = 30

function sideRate(row, k) {
  const p = row.hits?.[k]?.pct
  if (p == null) return null
  return leadSide(row) === 'under' ? 100 - p : p
}

function score(row, sort) {
  const side = leadSide(row)
  switch (sort) {
    case 'edge': {
      // ours where the model priced it; elsewhere the best price's value
      // against the sharp no-vig line (never mere lopsidedness)
      const o = row.ours
      if (o?.edge != null && row.line) return 100 + Math.abs(o.edge) / Math.max(1, row.line) * 100 + (o.confidence || 0) / 10
      const evs = ['over', 'under'].map(sd => {
        const b = row.best?.[sd]
        return b ? row.ev?.[b.book]?.[sd]?.ev : null
      }).filter(v => v != null)
      return evs.length ? Math.max(...evs) * 100 : -50
    }
    case 'chance': return row.ours?.confidence ?? (row.fair ? row.fair[side] * 100 : sideRate(row, 'l10') ?? -1)
    case 'ev': {
      const b = row.best?.[side]
      return b ? (row.ev?.[b.book]?.[side]?.ev ?? -1) : -1
    }
    case 'time': return row.start ? -new Date(row.start).getTime() : -9e15
    default: return sideRate(row, sort) ?? -1
  }
}

export default function PropsFeed({ rows, total, loading, error, prefBooks, slip, onPick, onOpen, wide }) {
  const [sort, setSort] = useState('edge')
  const [market, setMarket] = useState('all')
  const [q, setQ] = useState('')
  const [book, setBook] = useState('all')
  const [shown, setShown] = useState(PAGE)

  const markets = useMemo(() => {
    const m = new Map()
    // a goblin / demon card's label names it (FREEZE_LOG 120); the filter keeps the market's own name
    for (const r of rows || []) m.set(r.market, { key: r.market, label: r.market_label_base || r.market_label, n: (m.get(r.market)?.n || 0) + 1 })
    return [{ key: 'all', label: 'All props' }, ...[...m.values()].sort((a, b) => b.n - a.n)]
  }, [rows])
  const bookOpts = useMemo(() => {
    const seen = new Set()
    for (const r of rows || []) Object.keys(r.books || {}).forEach(b => seen.add(b))
    return [{ key: 'all', label: 'All books' }, ...Object.keys(BOOKS).filter(b => seen.has(b))
      .map(b => ({ key: b, label: BOOKS[b].label }))]
  }, [rows])

  const list = useMemo(() => {
    const qq = q.trim().toLowerCase()
    return (rows || [])
      .filter(r => market === 'all' || r.market === market)
      .filter(r => book === 'all' || r.books?.[book])
      .filter(r => !qq || r.player.toLowerCase().includes(qq) || (r.team || '').toLowerCase().includes(qq))
      .map(r => [score(r, sort), r]).sort((a, b) => b[0] - a[0]).map(x => x[1])
  }, [rows, market, book, q, sort])

  if (loading && !rows?.length) return <Loading />
  if (error && !rows?.length) return <EmptyState title="The books did not answer" hint={String(error)} />
  if (!rows?.length) return <EmptyState title="No lines yet" hint="Nothing is posted for this sport right now. Lines appear as the books open them." />

  const picked = new Set((slip || []).map(pickId))
  return (
    <div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 10 }}>
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search players or teams"
               style={{ flex: 1, minWidth: 0, background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLine}`,
                        borderRadius: 12, padding: '10px 12px', color: T.white, fontSize: 14, outline: 'none' }} />
        <select value={book} onChange={e => setBook(e.target.value)} style={{
          background: T.card, color: T.white, border: `1px solid ${T.glassLine}`, borderRadius: 12,
          padding: '10px 10px', fontSize: 13.5 }}>
          {bookOpts.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
      </div>
      <Pills options={markets.slice(0, 14)} value={market} onChange={(k) => { setMarket(k); setShown(PAGE) }} size="sm" />
      <div style={{ marginTop: 8 }}>
        <Pills options={SORTS} value={sort} onChange={setSort} size="sm" />
      </div>
      <div style={{ fontSize: 12, color: T.muted2, margin: '10px 2px' }}>
        {list.length} prop{list.length === 1 ? '' : 's'}
        {total && total > (rows || []).length ? ` · the top ${(rows || []).length} of ${total} tonight (ours first, then the best value)` : ''}
      </div>
      <div style={{ display: 'grid', gap: wide ? 20 : 12,
                    gridTemplateColumns: wide ? 'repeat(auto-fill, minmax(540px, 1fr))' : 'minmax(0, 1fr)' }}>
        {list.slice(0, shown).map((r) => (
          <PropCard key={`${r.player_key}|${r.market}`} row={r} prefBooks={prefBooks} wide={wide}
                    picked={picked.has(pickId({ ...r, side: leadSide(r) }))}
                    onPick={onPick} onOpen={onOpen} />
        ))}
      </div>
      {shown < list.length ? (
        <button onClick={() => setShown(s => s + PAGE)} style={{
          width: '100%', marginTop: 14, padding: 13, borderRadius: 14, border: `1px solid ${T.glassLine}`,
          background: 'rgba(255,255,255,0.03)', color: T.white, fontWeight: 800, cursor: 'pointer' }}>
          Show more ({list.length - shown})
        </button>
      ) : null}
    </div>
  )
}
