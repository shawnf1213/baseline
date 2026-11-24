// Games (FREEZE_LOG 104): moneyline, spread and total for every game across
// the books — the consensus number, the best price per side, the no-vig price.
import { useEffect, useState } from 'react'
import { T } from '../mobile/theme'
import { bookMeta, fetchGames, fmtAm, fmtLine, startLabel } from './data'
import { BookDot, EmptyState, Glass, Loading } from './ui'
import { useTheme } from './sportTheme'

const MK = [['moneyline', 'Moneyline'], ['spread', 'Spread'], ['total', 'Total']]
const US = new Set(['nba', 'nfl', 'nhl', 'mlb', 'wnba'])

// "Memphis Grizzlies" -> "Grizzlies" for the US leagues; esports keep the name.
const shortTeam = (name, sport) => {
  if (!name) return ''
  if (!US.has(sport)) return name
  const parts = String(name).trim().split(/\s+/)
  return parts.length > 1 ? parts[parts.length - 1] : name
}
const signed = (x) => (x == null ? '' : x > 0 ? `+${fmtLine(x)}` : fmtLine(x))

function Cell({ mkt, m, side }) {
  if (!m) return <div style={{ color: T.muted2, fontSize: 13, textAlign: 'center' }}>—</div>
  const b = m.best?.[side]
  const top = mkt === 'total' ? `${side === 'over' ? 'O' : 'U'} ${fmtLine(m.line)}`
    : mkt === 'spread' ? signed(side === 'home' ? m.line : (m.line == null ? null : -m.line))
      : (b ? fmtAm(b.price) : '—')
  const fair = m.fair?.[side]
  return (
    <div style={{ background: 'rgba(255,255,255,0.03)', border: `1px solid ${T.glassLine}`, borderRadius: 11,
                  padding: '7px 7px', minWidth: 0 }}>
      <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 15, whiteSpace: 'nowrap', overflow: 'hidden',
                    textOverflow: 'ellipsis' }}>
        {top}{mkt !== 'moneyline' && b ? <span style={{ fontWeight: 700, fontSize: 12.5, color: T.muted, marginLeft: 5 }}>{fmtAm(b.price)}</span> : null}
      </div>
      <div style={{ fontSize: 10.5, color: T.muted, marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
        <span style={{ color: b ? bookMeta(b.book).color : T.muted2, fontWeight: 800 }}>{b ? bookMeta(b.book).short : ''}</span>
        {fair != null ? <> · {Math.round(fair * 100)}%</> : null}
      </div>
    </div>
  )
}

function GameCard({ g }) {
  const th = useTheme()
  const [open, setOpen] = useState(false)
  const cols = 'minmax(64px, 0.9fr) repeat(3, minmax(0, 1fr))'
  return (
    <Glass style={{ padding: 12, minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ fontSize: 12, color: T.muted, fontWeight: 700 }}>{startLabel(g.start)}</div>
        <button onClick={() => setOpen(!open)} style={{ background: 'none', border: 'none', color: th.primary, fontWeight: 800,
                                                        fontSize: 12, cursor: 'pointer', padding: 0 }}>{open ? 'Hide books' : 'Every book'}</button>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: cols, gap: 6, alignItems: 'center', marginTop: 8 }}>
        <div />
        {MK.map(([k, l]) => <div key={k} style={{ fontSize: 9.5, color: T.muted, letterSpacing: 0.8, fontWeight: 800, textAlign: 'center' }}>{l.toUpperCase()}</div>)}
        {[['away', g.away, 'over'], ['home', g.home, 'under']].map(([side, name, tside]) => (
          <div key={side} style={{ display: 'contents' }}>
            <div style={{ fontWeight: 800, fontSize: 14, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}
                 title={name}>
              {side === 'home' ? <span style={{ color: T.muted2, fontSize: 11, marginRight: 3 }}>@</span> : null}{shortTeam(name, g.sport)}
            </div>
            <Cell mkt="moneyline" m={g.markets.moneyline} side={side} />
            <Cell mkt="spread" m={g.markets.spread} side={side} />
            <Cell mkt="total" m={g.markets.total} side={tside} />
          </div>
        ))}
      </div>
      {open ? (
        <div style={{ marginTop: 12, borderTop: `1px solid ${T.glassLine}`, paddingTop: 10, display: 'grid', gap: 7 }}>
          {[...new Set(MK.flatMap(([k]) => Object.keys(g.markets[k]?.books || {})))].map(b => {
            const ml = g.markets.moneyline?.books?.[b], sp = g.markets.spread?.books?.[b], to = g.markets.total?.books?.[b]
            return (
              <div key={b} style={{ display: 'grid', gridTemplateColumns: cols, gap: 6, fontSize: 11.5, alignItems: 'center' }}>
                <span style={{ display: 'flex', gap: 5, alignItems: 'center', minWidth: 0 }}><BookDot book={b} size={16} />{bookMeta(b).short}</span>
                <span style={{ textAlign: 'center' }}>{ml ? `${fmtAm(ml.away)} / ${fmtAm(ml.home)}` : '—'}</span>
                <span style={{ textAlign: 'center' }}>{sp ? `${signed(-sp.line)} ${fmtAm(sp.away)} / ${fmtAm(sp.home)}` : '—'}</span>
                <span style={{ textAlign: 'center' }}>{to ? `${fmtLine(to.line)} ${fmtAm(to.over)} / ${fmtAm(to.under)}` : '—'}</span>
              </div>
            )
          })}
        </div>
      ) : null}
    </Glass>
  )
}

export default function Games({ sport, wide }) {
  const [res, setRes] = useState({ key: null, data: null, err: null })
  const data = res.key === sport ? res.data : null
  const err = res.key === sport ? res.err : null
  useEffect(() => {
    const ac = new AbortController()
    fetchGames(sport, ac.signal).then(d => setRes({ key: sport, data: d, err: null }))
      .catch(e => { if (!ac.signal.aborted) setRes({ key: sport, data: null, err: e?.message || 'failed' }) })
    return () => ac.abort()
  }, [sport])
  if (!data && !err) return <Loading label="Reading every book's game lines…" />
  if (err) return <EmptyState title="Unavailable" hint={err} />
  const games = data.games || []
  if (!games.length) return <EmptyState title="No games posted" hint="Game lines appear here as the books open them." />
  return (
    <div>
      <div style={{ fontSize: 12.5, color: T.muted, margin: '2px 2px 12px' }}>
        Best price at the consensus number, with the sharp books' <b style={{ color: T.white }}>no-vig</b> chance.
      </div>
      <div style={{ display: 'grid', gap: 12, gridTemplateColumns: wide ? 'repeat(auto-fill, minmax(520px, 1fr))' : 'minmax(0, 1fr)' }}>
        {games.map((g, i) => <GameCard key={i} g={g} />)}
      </div>
    </div>
  )
}
