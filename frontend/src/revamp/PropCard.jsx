// One prop, every book (FREEZE_LOG 104): who and when, our number against the
// line where the model priced it, each book's line and price for the side we
// lead with, the best price, and L5 / L10 / L20 / H2H / SZN.
import { useState } from 'react'
import { T, G, grad } from '../mobile/theme'
import PlayerPhoto from '../mobile/PlayerPhoto'
import { fmtAm, fmtLine, leadSide, pct, startLabel, bookMeta } from './data'
import { BookChip, Glass, HitBars, Ring, SideTag } from './ui'
import { orderedBooks, SIDE_G } from './logic'

const PHOTO_SPORTS = { nba: 'nba', nfl: 'nfl', tennis: 'tennis' }

export default function PropCard({ row, onOpen, onPick, picked, prefBooks }) {
  const [sideOverride, setSideOverride] = useState(null)
  const side = sideOverride || leadSide(row)
  const o = row.ours
  const best = row.best?.[side]
  const fairP = row.fair?.[side]
  const books = orderedBooks(row, prefBooks)
  const better = row.better?.[side] || []
  const evBest = best && row.ev?.[best.book]?.[side]?.ev
  const matchup = row.away && row.home ? `${row.away} @ ${row.home}`
    : row.team && row.opponent ? `${row.team} vs ${row.opponent}` : (row.opponent ? `vs ${row.opponent}` : '')
  const l10 = row.hits?.l10?.pct
  const l10Side = l10 == null ? null : (side === 'under' ? 100 - l10 : l10) / 100
  const conf = o?.confidence != null ? o.confidence / 100 : (fairP ?? l10Side)
  const ringLabel = o?.confidence != null ? 'CONF' : fairP != null ? 'FAIR' : 'L10'
  const ringColors = SIDE_G[side] || G.over

  return (
    <Glass style={{ padding: 14, position: 'relative', overflow: 'hidden' }}
           glow={o?.lean ? (side === 'under' ? T.red : T.green) : null}>
      {/* the lean's stripe down the left edge */}
      <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3,
                    background: grad(ringColors, 180), opacity: o?.lean ? 0.95 : 0.35 }} />

      {/* who, what, when */}
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', cursor: 'pointer' }} onClick={() => onOpen?.(row)}>
        <PlayerPhoto name={row.player} size={44} sport={PHOTO_SPORTS[row.sport] || 'nba'} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontWeight: 800, fontSize: 16.5, whiteSpace: 'nowrap', overflow: 'hidden',
                           textOverflow: 'ellipsis' }}>{row.player}</span>
            {row.team ? <span style={{ fontSize: 11, color: T.muted, fontWeight: 700 }}>{row.team}</span> : null}
          </div>
          <div style={{ fontSize: 12.5, color: T.muted, marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden',
                        textOverflow: 'ellipsis' }}>
            <span style={{ color: T.violetHi, fontWeight: 700 }}>{row.market_label}</span>
            {matchup ? <> · {matchup}</> : null}
            {row.start ? <> · {startLabel(row.start)}</> : null}
          </div>
        </div>
        {conf != null ? (
          <Ring value={conf} colors={ringColors} size={52}>
            <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 15, lineHeight: 1 }}>{Math.round(conf * 100)}</span>
            <span style={{ fontSize: 8.5, color: T.muted, letterSpacing: 0.6 }}>{ringLabel}</span>
          </Ring>
        ) : null}
      </div>

      {/* the line, our number, the side */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 12, flexWrap: 'wrap' }}>
        <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 26, letterSpacing: 0.3 }}>
          {fmtLine(row.line)}
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          {['over', 'under'].map(s => (
            <button key={s} onClick={() => setSideOverride(s)} style={{
              padding: '4px 10px', borderRadius: 999, cursor: 'pointer', fontFamily: T.cond, fontWeight: 800,
              fontSize: 12.5, letterSpacing: 0.6,
              border: `1px solid ${s === side ? 'transparent' : T.glassLine}`,
              background: s === side ? grad(SIDE_G[s], 100) : 'transparent',
              color: s === side ? '#04110A' : T.muted,
            }}>{s === 'over' ? 'OVER' : 'UNDER'}</button>
          ))}
        </div>
        {o?.projection != null ? (
          <div style={{ marginLeft: 'auto', textAlign: 'right' }}>
            <div style={{ fontSize: 10, color: T.muted, letterSpacing: 1, fontWeight: 700 }}>BASELINE</div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, justifyContent: 'flex-end' }}>
              <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 20 }}>{fmtLine(o.projection)}</span>
              {o.lean ? <SideTag side={o.lean.toLowerCase()} /> : null}
            </div>
          </div>
        ) : row.fair ? (
          <div style={{ marginLeft: 'auto', textAlign: 'right' }}>
            <div style={{ fontSize: 10, color: T.muted, letterSpacing: 1, fontWeight: 700 }}>NO-VIG FAIR</div>
            <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 18 }}>{pct(fairP, 1)}</div>
          </div>
        ) : null}
      </div>

      {/* every book */}
      <div style={{ display: 'flex', gap: 8, overflowX: 'auto', marginTop: 12, paddingBottom: 2, scrollbarWidth: 'none' }}>
        {books.map(b => (
          <BookChip key={b} book={b} entry={row.books[b]} side={side}
                    best={best?.book === b} better={better.includes(b)} />
        ))}
      </div>

      {/* hit rates */}
      {row.hits ? (
        <div style={{ marginTop: 14 }}><HitBars hits={row.hits} side={side} compact /></div>
      ) : null}

      {/* best price + actions */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 14 }}>
        <div style={{ flex: 1, minWidth: 0, fontSize: 12.5, color: T.muted, lineHeight: 1.5 }}>
          {best ? (
            <>
              <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                Best <b style={{ color: T.white }}>{side === 'under' ? 'U' : 'O'} {fmtAm(best.price)}</b>{' '}
                <b style={{ color: bookMeta(best.book).color }}>{bookMeta(best.book).label}</b>
              </div>
              {evBest != null ? (
                <span style={{ padding: '1px 7px', borderRadius: 999, fontWeight: 800, fontSize: 11,
                               color: evBest >= 0 ? '#04110A' : T.muted,
                               background: evBest >= 0 ? grad(G.cta, 100) : 'rgba(255,255,255,0.05)' }}>
                  EV {evBest >= 0 ? '+' : ''}{(evBest * 100).toFixed(1)}%
                </span>
              ) : null}
            </>
          ) : <>{row.n_books} book{row.n_books === 1 ? '' : 's'}</>}
        </div>
        <button onClick={() => onPick?.(row, side, best)} style={{
          padding: '8px 12px', borderRadius: 12, cursor: 'pointer', fontWeight: 800, fontSize: 12.5,
          border: `1px solid ${picked ? 'transparent' : T.glassLineHi}`,
          background: picked ? grad(G.cta, 110) : 'rgba(255,255,255,0.04)', color: picked ? '#04110A' : T.white,
        }}>{picked ? '✓ In My Picks' : 'My Picks +'}</button>
        <button onClick={() => onOpen?.(row)} style={{
          padding: '8px 12px', borderRadius: 12, cursor: 'pointer', fontWeight: 800, fontSize: 12.5,
          border: 'none', background: grad(G.violet, 110), color: T.white,
        }}>Open</button>
      </div>
    </Glass>
  )
}
