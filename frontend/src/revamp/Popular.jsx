// Popular (FREEZE_LOG 104): the props the pick'em crowd is playing — PrizePicks
// entries and Sleeper's pick split — each with every book's price.
import { useEffect, useState } from 'react'
import { T } from '../mobile/theme'
import { fetchPopular, pickId, leadSide } from './data'
import PropCard from './PropCard'
import { EmptyState, Glass, Loading } from './ui'
import { LEAN } from './sportTheme'

function CrowdBar({ pop }) {
  const c = pop?.crowd
  const pp = pop?.prizepicks
  return (
    <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '6px 10px', fontSize: 12.5, color: T.muted, margin: '0 4px 8px', minWidth: 0 }}>
      {pp ? <span><b style={{ color: T.white }}>{pp.count.toLocaleString()}</b> PrizePicks entries</span> : null}
      {c ? (
        <span style={{ flex: '1 1 220px', minWidth: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ whiteSpace: 'nowrap' }}>Sleeper crowd</span>
          <span style={{ flex: 1, height: 6, borderRadius: 4, overflow: 'hidden', display: 'flex', background: 'rgba(255,255,255,0.06)' }}>
            <span style={{ width: `${c.over * 100}%`, background: LEAN.over }} />
            <span style={{ width: `${c.under * 100}%`, background: LEAN.under }} />
          </span>
          <span style={{ whiteSpace: 'nowrap' }}><b style={{ color: LEAN.over }}>{Math.round(c.over * 100)}%</b> O · <b style={{ color: LEAN.under }}>{Math.round(c.under * 100)}%</b> U</span>
        </span>
      ) : null}
    </div>
  )
}

export default function Popular({ sport, slip, onPick, onOpen, prefBooks, wide }) {
  const [res, setRes] = useState({ key: null, data: null, err: null })
  const data = res.key === sport ? res.data : null
  const err = res.key === sport ? res.err : null
  useEffect(() => {
    const ac = new AbortController()
    fetchPopular(sport, ac.signal).then(d => setRes({ key: sport, data: d, err: null }))
      .catch(e => { if (!ac.signal.aborted) setRes({ key: sport, data: null, err: e?.message || 'failed' }) })
    return () => ac.abort()
  }, [sport])
  if (!data && !err) return <Loading label="Reading what the crowd is playing…" />
  if (err) return <EmptyState title="Unavailable" hint={err} />
  const rows = data.rows || []
  if (!rows.length) return <EmptyState title="Nothing trending" hint="PrizePicks and Sleeper show what's being played as their boards fill." />
  const picked = new Set((slip || []).map(pickId))
  return (
    <div style={{ display: 'grid', gap: 14, gridTemplateColumns: wide ? 'repeat(auto-fill, minmax(540px, 1fr))' : 'minmax(0, 1fr)' }}>
      {rows.map(r => (
        <Glass key={`${r.player_key}|${r.market}`} style={{ padding: '10px 0 6px', minWidth: 0, background: 'transparent', border: 'none', boxShadow: 'none' }}>
          <CrowdBar pop={r.popular} />
          <PropCard row={r} prefBooks={prefBooks} onPick={onPick} onOpen={onOpen} wide={wide}
                    picked={picked.has(pickId({ ...r, side: leadSide(r) }))} />
        </Glass>
      ))}
    </div>
  )
}
