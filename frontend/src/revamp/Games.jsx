// Games (FREEZE_LOG 104): moneyline, spread and total for every game across
// the books — the consensus number, the best price per side, the no-vig price.
import { useEffect, useState } from 'react'
import { T, G, grad } from '../mobile/theme'
import { bookMeta, fetchGames, fmtAm, fmtLine, implied, pct, startLabel } from './data'
import { BookDot, EmptyState, Glass, Loading } from './ui'

const MK = [['moneyline', 'Moneyline'], ['spread', 'Spread'], ['total', 'Total']]

function Cell({ mkt, m, side }) {
  if (!m) return <div style={{ color: T.muted2, fontSize: 13 }}>—</div>
  const b = m.best?.[side]
  const num = mkt === 'total' ? `${side === 'over' ? 'O' : 'U'} ${fmtLine(m.line)}`
    : mkt === 'spread' ? (m.line == null ? '' : side === 'home' ? (m.line > 0 ? `+${fmtLine(m.line)}` : fmtLine(m.line))
      : (-m.line > 0 ? `+${fmtLine(-m.line)}` : fmtLine(-m.line))) : ''
  const fair = m.fair?.[side]
  return (
    <div style={{ background: 'rgba(255,255,255,0.03)', border: `1px solid ${T.glassLine}`, borderRadius: 12, padding: '8px 9px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 15 }}>{num || (b ? fmtAm(b.price) : '—')}</span>
        {num && b ? <span style={{ fontWeight: 800, fontSize: 13 }}>{fmtAm(b.price)}</span> : null}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: T.muted, marginTop: 3 }}>
        <span style={{ color: b ? bookMeta(b.book).color : T.muted2 }}>{b ? bookMeta(b.book).short : ''}</span>
        <span>{fair != null ? `fair ${pct(fair)}` : b ? pct(implied(b.price)) : ''}</span>
      </div>
    </div>
  )
}

function GameCard({ g }) {
  const [open, setOpen] = useState(false)
  return (
    <Glass style={{ padding: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ fontSize: 12, color: T.muted, fontWeight: 700 }}>{startLabel(g.start)}</div>
        <button onClick={() => setOpen(!open)} style={{ background: 'none', border: 'none', color: T.cyan, fontWeight: 800,
                                                        fontSize: 12, cursor: 'pointer' }}>{open ? 'Hide books' : 'All books'}</button>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(90px, 1.2fr) 1fr 1fr 1fr', gap: 8, alignItems: 'center', marginTop: 8 }}>
        <div />
        {MK.map(([k, l]) => <div key={k} style={{ fontSize: 10.5, color: T.muted, letterSpacing: 1, fontWeight: 800, textAlign: 'center' }}>{l.toUpperCase()}</div>)}
        {[['away', g.away, 'over'], ['home', g.home, 'under']].map(([side, name, tside]) => (
          <div key={side} style={{ display: 'contents' }}>
            <div style={{ fontWeight: 800, fontSize: 14.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {side === 'home' ? <span style={{ color: T.muted2, fontSize: 11, marginRight: 4 }}>@</span> : null}{name}
            </div>
            <Cell mkt="moneyline" m={g.markets.moneyline} side={side} />
            <Cell mkt="spread" m={g.markets.spread} side={side} />
            <Cell mkt="total" m={g.markets.total} side={tside} />
          </div>
        ))}
      </div>
      {open ? (
        <div style={{ marginTop: 12, borderTop: `1px solid ${T.glassLine}`, paddingTop: 10, display: 'grid', gap: 6 }}>
          {[...new Set(MK.flatMap(([k]) => Object.keys(g.markets[k]?.books || {})))].map(b => {
            const ml = g.markets.moneyline?.books?.[b], sp = g.markets.spread?.books?.[b], to = g.markets.total?.books?.[b]
            return (
              <div key={b} style={{ display: 'grid', gridTemplateColumns: '90px 1fr 1fr 1fr', gap: 8, fontSize: 12.5, alignItems: 'center' }}>
                <span style={{ display: 'flex', gap: 6, alignItems: 'center' }}><BookDot book={b} size={18} />{bookMeta(b).short}</span>
                <span>{ml ? `${fmtAm(ml.away)} / ${fmtAm(ml.home)}` : '—'}</span>
                <span>{sp ? `${fmtLine(sp.line)} · ${fmtAm(sp.away)}/${fmtAm(sp.home)}` : '—'}</span>
                <span>{to ? `${fmtLine(to.line)} · ${fmtAm(to.over)}/${fmtAm(to.under)}` : '—'}</span>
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
        Best price at the consensus number; <span style={{ background: grad(G.cta, 90), WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent', fontWeight: 800 }}>fair</span> is the sharp books' no-vig price.
      </div>
      <div style={{ display: 'grid', gap: 12, gridTemplateColumns: wide ? 'repeat(auto-fill, minmax(520px, 1fr))' : '1fr' }}>
        {games.map((g, i) => <GameCard key={i} g={g} />)}
      </div>
    </div>
  )
}
