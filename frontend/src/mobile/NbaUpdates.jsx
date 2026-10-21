import { useEffect, useState } from 'react'
import { T, useIsWide, FLAT_PANEL } from './theme'
import { Spinner } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { fetchNbaUpdates } from '../utils/api'

// ── NBA STATUS UPDATES (operator, 2026-10-21) ────────────────────────────────
// "there should also be something within the website that shares the same
// messages, but something of a subtab that is attached to NBA". The NBA
// tracker reads the injury report through the game day; when a change touches
// a play Baseline posted, it re-runs that play and alerts. This is that feed,
// in the same words as the admin card (nba.post.tracker_play_lines): the
// play, each status change, and what the re-run did. Opened from the NBA
// prop tabs (teamdata.NBA_UPDATES_KEY).
const STATUS_WORD = { out: 'Out', doubtful: 'Doubtful', questionable: 'Questionable',
                      probable: 'Probable', available: 'Available' }
const BOOK = { prizepicks: 'PP', underdog: 'UD' }
const statusTone = (s) => (['out', 'doubtful'].includes(s) ? T.red : s === 'questionable' ? T.amber : T.green)
const one = (x) => (typeof x === 'number' ? x.toFixed(1) : '—')
const HEAD = { fontFamily: T.cond, fontWeight: 700, fontSize: 11, letterSpacing: 1.2,
               textTransform: 'uppercase', color: T.muted2 }

function etClock(iso) {
  const t = Date.parse(iso || '')
  if (!Number.isFinite(t)) return ''
  return new Date(t).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit',
                                                   timeZone: 'America/New_York' }) + ' ET'
}

function dayLabel(slate) {
  const et = (d) => d.toLocaleDateString('en-CA', { timeZone: 'America/New_York' })
  const now = new Date()
  if (slate === et(now)) return 'Today'
  if (slate === et(new Date(now.getTime() - 86400000))) return 'Yesterday'
  const [y, m, d] = String(slate || '').split('-').map(Number)
  if (!y) return slate || ''
  return new Date(Date.UTC(y, m - 1, d, 12)).toLocaleDateString('en-US',
    { weekday: 'short', month: 'numeric', day: 'numeric', timeZone: 'UTC' })
}

function Status({ s }) {
  return <b style={{ color: statusTone(s) }}>{STATUS_WORD[s] || s}</b>
}

function PlayBlock({ pl, onOpen }) {
  const lt = pl.lean === 'OVER' ? T.green : pl.lean === 'UNDER' ? T.red : T.muted2
  const rr = pl.rerun
  return (
    <div onClick={onOpen} className="tap-press" style={{
      display: 'grid', gridTemplateColumns: '38px minmax(0, 1fr)', gap: 10, padding: '10px 0',
      borderTop: `1px solid ${T.glassLine}`, cursor: onOpen ? 'pointer' : 'default',
    }}>
      <PlayerPhoto name={pl.player} size={38} ring={false} sport="nba" />
      <div style={{ minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
          <b style={{ color: T.white, fontSize: 14 }}>{pl.player}</b>
          <span style={{ fontSize: 12.5, color: T.muted }}>
            <b style={{ color: lt }}>{pl.lean}</b> {pl.line} {pl.label}
          </span>
          {(pl.books || []).map(b => (
            <span key={b} style={{ fontSize: 10, fontWeight: 800, color: T.muted, padding: '1px 6px',
                                   borderRadius: 999, border: `1px solid ${T.glassLine}` }}>{BOOK[b] || b}</span>
          ))}
        </div>
        {(pl.changes || []).map((c, i) => (
          <div key={i} style={{ fontSize: 12.5, color: T.muted, marginTop: 3 }}>
            {c.why === 'own' ? <b style={{ color: T.white }}>Own status</b>
              : <><b style={{ color: T.white }}>{c.name}</b> <span style={{ color: T.muted2 }}>teammate</span></>}
            {' · '}<Status s={c.old} /> → <Status s={c.new} />
            {c.detail ? <span style={{ color: T.muted2 }}> · {String(c.detail).toLowerCase()}</span> : null}
          </div>
        ))}
        {pl.lineup ? (
          <div style={{ fontSize: 12.5, color: T.amber, marginTop: 3 }}>
            {pl.lineup === 'not_starting' ? 'Not in the confirmed starters' : 'Missing from the published lineup'}
          </div>
        ) : null}
        {rr?.skipped ? (
          <div style={{ fontSize: 12.5, color: T.red, marginTop: 3, fontWeight: 700 }}>
            Off the board — {String(rr.reason || 'not priced').split(' — ')[0].toLowerCase()}
          </div>
        ) : rr ? (
          <div style={{ fontSize: 12.5, color: T.muted, marginTop: 3, fontVariantNumeric: 'tabular-nums' }}>
            Proj {one(rr.projection_old)} → <b style={{ color: T.white }}>{one(rr.projection)}</b>
            {' · '}{rr.flipped
              ? <b style={{ color: T.amber }}>lean flipped {rr.lean_old} → {rr.lean}</b>
              : <>lean holds ({rr.lean || '—'})</>}
            {typeof rr.confidence === 'number' ? ` · conf ${Math.round(rr.confidence)}%` : ''}
          </div>
        ) : null}
      </div>
    </div>
  )
}

export default function NbaUpdates({ onOpenPlayer }) {
  const wide = useIsWide()
  const [data, setData] = useState(null)
  const [err, setErr] = useState(false)
  useEffect(() => {
    const ac = new AbortController()
    const load = () => fetchNbaUpdates(3, ac.signal)
      .then(d => { setData(d?.updates || []); setErr(false) })
      .catch(e => { if (e?.name !== 'CanceledError') setErr(true) })
    load()
    // The tracker reads every 10-30 minutes on a game day; two minutes is
    // fresh enough without anyone pressing anything.
    const t = setInterval(load, 120000)
    return () => { ac.abort(); clearInterval(t) }
  }, [])

  const days = []
  for (const u of data || []) {
    const last = days[days.length - 1]
    if (last && last.slate === u.slate) last.items.push(u)
    else days.push({ slate: u.slate, items: [u] })
  }

  return (
    <div>
      <h1 style={{ margin: 0, fontFamily: T.font, fontWeight: 800, fontSize: wide ? 26 : 22,
                   color: T.white, letterSpacing: -0.3 }}>NBA Status Updates</h1>
      <div style={{ color: T.muted, fontSize: 13, margin: '4px 0 14px' }}>
        Injury-report changes that touch a play Baseline posted, and what the re-run did.
      </div>
      {data == null && !err ? <div style={{ display: 'flex', justifyContent: 'center', padding: 36 }}><Spinner /></div>
        : err && !data ? <div style={{ ...FLAT_PANEL, color: T.muted }}>Updates are unavailable right now.</div>
        : !days.length ? (
          <div style={{ ...FLAT_PANEL, color: T.muted, textAlign: 'center', padding: 24 }}>
            No status change has touched a posted play in the last three days.
          </div>
        ) : days.map(d => (
          <section key={d.slate} style={{ marginBottom: 6 }}>
            <div style={{ ...HEAD, margin: '6px 0 8px' }}>{dayLabel(d.slate)}</div>
            {d.items.map(u => (
              <div key={u.id || u.seen_at} style={{ ...FLAT_PANEL, padding: '10px 14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ ...HEAD, color: u.kind === 'lineup' ? T.amber : T.muted2 }}>
                    {u.kind === 'lineup' ? 'Lineup check' : 'Status update'}</span>
                  <span style={{ flex: 1 }} />
                  <span style={{ color: T.muted2, fontSize: 12 }}>{etClock(u.seen_at)}</span>
                </div>
                {(u.plays || []).map((pl, i) => (
                  <PlayBlock key={`${pl.player}-${pl.prop}-${pl.line}-${i}`} pl={pl}
                             onOpen={onOpenPlayer ? () => onOpenPlayer({ sport: 'nba', name: pl.player,
                                                                         team: pl.team, prop: pl.prop,
                                                                         line: pl.line }) : undefined} />
                ))}
              </div>
            ))}
          </section>
        ))}
    </div>
  )
}
