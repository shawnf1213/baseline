// Popular (FREEZE_LOG 104): the props the pick'em crowd is playing — PrizePicks
// entries and Sleeper's pick split — each with every book's price.
import { useEffect, useState } from 'react'
import { T } from '../mobile/theme'
import { fetchPopular } from './data'
import BoardTable from './BoardTable'
import { EmptyState, Loading } from './ui'
import { LEAN } from './sportTheme'

// what the crowd is playing, compact enough for a board cell
function CrowdBar({ pop }) {
  const c = pop?.crowd
  const pp = pop?.prizepicks
  return (
    <span style={{ display: 'block', fontSize: 11, color: T.muted2, marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
      {pp ? <><b style={{ color: T.white }}>{pp.count.toLocaleString()}</b> PP</> : null}
      {pp && c ? ' · ' : null}
      {c ? <>crowd <b style={{ color: c.over >= 0.5 ? LEAN.over : LEAN.under }}>{Math.round(Math.max(c.over, c.under) * 100)}% {c.over >= 0.5 ? 'O' : 'U'}</b></> : null}
    </span>
  )
}

export default function Popular({ sport, slip, onPick, onOpen, wide }) {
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
  // the board's rows, each with what the crowd is playing under its matchup
  return (
    <BoardTable rows={rows} total={rows.length} slip={slip} onPick={onPick} onOpen={onOpen} wide={wide}
                extra={(r) => <CrowdBar pop={r.popular} />} />
  )
}
