// One prop, every book (FREEZE_LOG 104): who and when, our number against the
// line where the model priced it, each book's line and price for the side we
// lead with, the best price, and L5 / L10 / L20 / H2H / SZN. In the sport's
// own colours (sportTheme.js); OVER / UNDER in their plain lean colours.
import { memo, useState } from 'react'
import { T } from '../mobile/theme'
import PlayerPhoto from '../mobile/PlayerPhoto'
import { fmtAm, fmtLine, leadSide, pct, startLabel, bookMeta } from './data'
import { BookChip, Glass, HitBars, Ring, SideSwitch, SideTag } from './ui'
import { orderedBooks } from './logic'
import { LEAN, tint, useTheme } from './sportTheme'

const PHOTO_SPORTS = { nba: 'nba', nfl: 'nfl', tennis: 'tennis' }

function PropCard({ row, onOpen, onPick, picked, prefBooks, wide }) {
  const th = useTheme()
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
  // A PrizePicks goblin / demon (FREEZE_LOG 120): our chance of the OVER, the only side
  const overOnly = !!row.over_only
  const conf = overOnly ? (o?.over_chance ?? l10Side)
    : o?.confidence != null ? o.confidence / 100 : (fairP ?? l10Side)
  const ringLabel = overOnly ? (o?.over_chance != null ? 'OVER' : 'L10')
    : o?.confidence != null ? 'CONF' : fairP != null ? 'FAIR' : 'L10'

  return (
    <Glass style={{ padding: wide ? '20px 22px' : 14, position: 'relative', overflow: 'hidden',
                    // the browser skips laying out and painting cards that are off screen
                    contentVisibility: 'auto', containIntrinsicSize: wide ? '0 360px' : '0 330px' }} glow={th.primary}>
      {/* the sport's stripe down the left edge, its second colour at the foot */}
      <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: th.primary }} />
      <div style={{ position: 'absolute', left: 0, bottom: 0, height: 28, width: 3, background: th.secondary }} />

      {/* who, what, when */}
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', cursor: 'pointer' }} onClick={() => onOpen?.(row)}>
        <PlayerPhoto name={row.player} size={wide ? 52 : 44} sport={PHOTO_SPORTS[row.sport] || 'nba'} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontWeight: 800, fontSize: wide ? 19 : 16.5, whiteSpace: 'nowrap', overflow: 'hidden',
                           textOverflow: 'ellipsis' }}>{row.player}</span>
            {row.team ? <span style={{ fontSize: 11, color: T.muted, fontWeight: 700 }}>{row.team}</span> : null}
          </div>
          <div style={{ fontSize: wide ? 14 : 12.5, color: T.muted, marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden',
                        textOverflow: 'ellipsis' }}>
            <span style={{ color: th.primary, fontWeight: 800 }}>{row.market_label}</span>
            {matchup ? <> · {matchup}</> : null}
            {row.start ? <> · {startLabel(row.start)}</> : null}
          </div>
        </div>
        {conf != null ? (
          <Ring value={conf} size={52}>
            <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 15, lineHeight: 1 }}>{Math.round(conf * 100)}</span>
            <span style={{ fontSize: 8.5, color: T.muted, letterSpacing: 0.6 }}>{ringLabel}</span>
          </Ring>
        ) : null}
      </div>

      {/* the line, our number, the side */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 12, flexWrap: 'wrap' }}>
        <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: wide ? 32 : 26, letterSpacing: 0.3 }}>
          {fmtLine(row.line)}
        </div>
        {overOnly ? (
          <span title="PrizePicks takes goblins and demons on the More only" style={{
            padding: '4px 10px', borderRadius: 999, fontSize: 11, fontWeight: 800, letterSpacing: 0.6,
            border: `1px solid ${T.glassLineHi}`, color: T.muted }}>OVER ONLY</span>
        ) : <SideSwitch side={side} onChange={setSideOverride} />}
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
      <div style={{ display: 'flex', gap: wide ? 10 : 8, marginTop: wide ? 16 : 12, paddingBottom: 2, scrollbarWidth: 'none',
                    overflowX: wide ? 'visible' : 'auto', flexWrap: wide ? 'wrap' : 'nowrap' }}>
        {books.map(b => (
          <BookChip key={b} book={b} entry={row.books[b]} side={side}
                    best={best?.book === b} better={better.includes(b)} />
        ))}
      </div>

      {/* hit rates */}
      {row.hits ? (
        <div style={{ marginTop: wide ? 18 : 14 }}><HitBars hits={row.hits} side={side} compact={!wide} /></div>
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
                               color: evBest >= 0 ? LEAN.onOver : T.muted,
                               background: evBest >= 0 ? LEAN.over : 'rgba(255,255,255,0.05)' }}>
                  EV {evBest >= 0 ? '+' : ''}{(evBest * 100).toFixed(1)}%
                </span>
              ) : null}
            </>
          ) : <>{row.n_books} book{row.n_books === 1 ? '' : 's'}</>}
        </div>
        <button onClick={() => onPick?.(row, side, best)} style={{
          padding: '8px 12px', borderRadius: 12, cursor: 'pointer', fontWeight: 800, fontSize: 12.5,
          border: `1px solid ${picked ? th.primary : T.glassLineHi}`,
          background: picked ? tint(th.primary, 0.18) : 'rgba(255,255,255,0.03)', color: T.white,
        }}>{picked ? '✓ In My Picks' : 'My Picks +'}</button>
        <button onClick={() => onOpen?.(row)} style={{
          padding: '8px 12px', borderRadius: 12, cursor: 'pointer', fontWeight: 900, fontSize: 12.5,
          border: 'none', background: th.primary, color: th.on,
        }}>Open</button>
      </div>
    </Glass>
  )
}

// Re-renders only when its own row, pick state or books change — typing in the
// search box or picking another prop leaves the other cards alone.
export default memo(PropCard)
