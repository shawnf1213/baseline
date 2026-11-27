// The prop page (FREEZE_LOG 104): the chart against the line, every book's
// price, the alternates, the line's movement per book, the hit windows, what
// stands out, and the game log.
import { useEffect, useMemo, useState } from 'react'
import { T } from '../mobile/theme'
import PlayerPhoto from '../mobile/PlayerPhoto'
import HitChart from '../mobile/HitChart'
import { bookMeta, fetchBooksProp, fmtAm, fmtLine, implied, leadSide, pct, startLabel } from './data'
import { BookDot, Glass, HitBars, Pills, Ring, Section, SideSwitch, SideTag } from './ui'
import { chanceOf, insightsFor, orderedBooks, toPrefill } from './logic'
import { LEAN, tint, useTheme } from './sportTheme'

const PHOTO_SPORTS = { nba: 'nba', nfl: 'nfl', tennis: 'tennis' }

function Movement({ history, now }) {
  const books = Object.keys(history || {}).filter(b => (history[b] || []).length)
  if (!books.length) {
    return <div style={{ color: T.muted, fontSize: 13 }}>No moves recorded yet: each change in a book's line or price is kept from the moment we first read it.</div>
  }
  const all = books.flatMap(b => history[b])
  const t0 = Math.min(...all.map(r => r.ts)), t1 = Math.max(now || 0, ...all.map(r => r.ts))
  const lo = Math.min(...all.map(r => r.line)), hi = Math.max(...all.map(r => r.line))
  const W = 640, H = 150, P = 24
  const x = (t) => P + ((t - t0) / Math.max(1, t1 - t0)) * (W - 2 * P)
  const y = (v) => (hi === lo ? H / 2 : H - P - ((v - lo) / (hi - lo)) * (H - 2 * P))
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }}>
        {[lo, hi].filter((v, i, a) => a.indexOf(v) === i).map(v => (
          <g key={v}>
            <line x1={P} x2={W - P} y1={y(v)} y2={y(v)} stroke="rgba(255,255,255,0.06)" />
            <text x={4} y={y(v) + 4} fill={T.muted2} fontSize="11">{fmtLine(v)}</text>
          </g>
        ))}
        {books.map(b => {
          const pts = history[b]
          let d = `M ${x(pts[0].ts)} ${y(pts[0].line)}`
          for (let i = 1; i < pts.length; i++) d += ` H ${x(pts[i].ts)} V ${y(pts[i].line)}`
          d += ` H ${x(t1)}`
          return <path key={b} d={d} fill="none" stroke={bookMeta(b).color} strokeWidth="2.2" opacity="0.9" />
        })}
      </svg>
      <div style={{ display: 'grid', gap: 6, marginTop: 6 }}>
        {books.map(b => {
          const pts = history[b], a = pts[0], z = pts[pts.length - 1]
          return (
            <div key={b} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
              <BookDot book={b} size={18} />
              <span style={{ color: T.muted, width: 86 }}>{bookMeta(b).label}</span>
              <span>opened {fmtLine(a.line)} <span style={{ color: T.muted2 }}>({fmtAm(a.over)}/{fmtAm(a.under)})</span></span>
              <span style={{ color: T.muted2 }}>→</span>
              <span style={{ fontWeight: 800 }}>{fmtLine(z.line)} <span style={{ color: T.muted, fontWeight: 600 }}>({fmtAm(z.over)}/{fmtAm(z.under)})</span></span>
              <span style={{ marginLeft: 'auto', color: T.muted2 }}>{pts.length - 1} move{pts.length === 2 ? '' : 's'}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default function PropDetail({ row: feedRow, siblings = [], onBack, onSwitch, onPick, picked, prefBooks, onProject,
                                     modelMarkets }) {
  // Per-prop state is keyed on the prop, so switching props resets it without
  // an effect: a stale key reads as "not chosen / not loaded yet".
  const th = useTheme()
  const propKey = `${feedRow.sport}|${feedRow.player_key}|${feedRow.market}`
  // The feed row draws the page at once; the prop's own read (/api/books/prop)
  // then adds the alternates, the last 20 games and the line's movement.
  const [histState, setHistState] = useState({ key: null, data: null, row: null, at: 0 })
  const hist = histState.key === propKey ? histState.data : null
  const row = (histState.key === propKey && histState.row) ? { ...feedRow, ...histState.row } : feedRow
  const [sidePick, setSidePick] = useState({ key: propKey, side: null })
  const side = (sidePick.key === propKey && sidePick.side) || leadSide(row)
  const setSide = (s) => setSidePick({ key: propKey, side: s })
  const [win, setWin] = useState('l20')
  useEffect(() => {
    const ac = new AbortController()
    fetchBooksProp(feedRow.sport, feedRow.player, feedRow.market, ac.signal)
      .then(d => setHistState({ key: propKey, data: d?.history || {}, row: d?.row || null, at: Date.now() / 1000 }))
      .catch(() => { if (!ac.signal.aborted) setHistState({ key: propKey, data: {}, row: null, at: Date.now() / 1000 }) })
    return () => ac.abort()
  }, [feedRow.sport, feedRow.player, feedRow.market, propKey])

  const o = row.ours
  const books = orderedBooks(row, prefBooks)
  const games = useMemo(() => {
    const g = row.hits?.games || []
    const n = win === 'l5' ? 5 : win === 'l10' ? 10 : 20
    return g.slice(0, n).reverse()
  }, [row.hits, win])
  const alts = useMemo(() => {
    const m = new Map()
    for (const [b, e] of Object.entries(row.books || {})) {
      const rows = [...(e.alts || []), ...(e.line != null ? [{ line: e.line, over: e.over, under: e.under, kind: e.kind }] : [])]
      for (const a of rows) {
        const cur = m.get(a.line) || { line: a.line, over: null, under: null }
        if (a.over != null && (!cur.over || a.over > cur.over.price)) cur.over = { book: b, price: a.over }
        if (a.under != null && (!cur.under || a.under > cur.under.price)) cur.under = { book: b, price: a.under }
        m.set(a.line, cur)
      }
    }
    return [...m.values()].sort((a, b) => a.line - b.line)
  }, [row.books])
  const ins = insightsFor(row, side)
  const chance = chanceOf(row, side)
  const conf = chance?.p ?? null
  const confLabel = { conf: 'CONF', fair: 'FAIR %', book: 'NO-VIG %', form: 'FORM %' }[chance?.src] || 'FAIR %'
  const matchup = row.away && row.home ? `${row.away} @ ${row.home}` : row.opponent ? `vs ${row.opponent}` : ''

  return (
    <div>
      <button onClick={onBack} style={{ background: 'none', border: 'none', color: T.muted, fontWeight: 700,
                                        fontSize: 14, cursor: 'pointer', padding: '4px 0', marginBottom: 8 }}>‹ Back</button>

      <Glass style={{ padding: 16, overflow: 'hidden', position: 'relative' }} glow={th.primary}>
        <div style={{ position: 'absolute', inset: 0, background: `radial-gradient(120% 80% at 100% 0%, ${tint(th.primary, 0.16)}, transparent 60%)`, pointerEvents: 'none' }} />
        <div style={{ display: 'flex', gap: 14, alignItems: 'center', position: 'relative' }}>
          <PlayerPhoto name={row.player} size={62} sport={PHOTO_SPORTS[row.sport] || 'nba'} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 900, fontSize: 21 }}>{row.player}</div>
            <div style={{ color: T.muted, fontSize: 13, marginTop: 3 }}>
              {[row.team, matchup, startLabel(row.start)].filter(Boolean).join(' · ')}
            </div>
          </div>
          <Ring value={conf} size={70} stroke={6}>
            <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 21, lineHeight: 1 }}>{conf == null ? '—' : Math.round(conf * 100)}</span>
            <span style={{ fontSize: 9, color: T.muted, letterSpacing: 0.8 }}>{confLabel}</span>
          </Ring>
        </div>
        {siblings.length > 1 ? (
          <div style={{ marginTop: 14, position: 'relative' }}>
            <Pills size="sm" value={row.market} onChange={(k) => onSwitch?.(siblings.find(s => s.market === k))}
                   options={siblings.map(s => ({ key: s.market, label: s.market_label }))} />
          </div>
        ) : null}
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 16, marginTop: 16, flexWrap: 'wrap', position: 'relative' }}>
          <div>
            <div style={{ fontSize: 10.5, color: T.muted, letterSpacing: 1.2, fontWeight: 700 }}>{row.market_label.toUpperCase()}</div>
            <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 40, lineHeight: 1 }}>{fmtLine(row.line)}</div>
          </div>
          {o?.projection != null ? (
            <div>
              <div style={{ fontSize: 10.5, color: T.muted, letterSpacing: 1.2, fontWeight: 700 }}>BASELINE</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 30, lineHeight: 1,
                               color: o.lean === 'UNDER' ? LEAN.under : LEAN.over }}>{fmtLine(o.projection)}</span>
                {o.lean ? <SideTag side={o.lean.toLowerCase()} /> : null}
              </div>
            </div>
          ) : null}
          <div style={{ marginLeft: 'auto' }}>
            {row.over_only ? (
              <span title="PrizePicks takes goblins and demons on the More only" style={{
                padding: '6px 12px', borderRadius: 999, fontSize: 12, fontWeight: 800, letterSpacing: 0.6,
                border: `1px solid ${T.glassLineHi}`, color: T.muted }}>OVER ONLY</span>
            ) : <SideSwitch side={side} onChange={setSide} size="lg" />}
          </div>
        </div>
        <div style={{ display: 'flex', gap: 10, marginTop: 16, position: 'relative', flexWrap: 'wrap' }}>
          <button onClick={() => onPick?.(row, side, row.best?.[side])} style={{
            flex: '1 1 200px', padding: 12, borderRadius: 14, border: 'none', cursor: 'pointer', fontWeight: 900, fontSize: 14,
            background: picked ? 'rgba(255,255,255,0.06)' : th.primary, color: picked ? T.white : th.on }}>
            {picked ? '✓ In My Picks' : `Add ${side.toUpperCase()} ${fmtLine(row.line)} to My Picks`}
          </button>
          {onProject && (toPrefill(row) || modelMarkets?.includes(row.market)) ? (
            <button onClick={() => onProject(toPrefill(row) || {
              // a new sport's model (FREEZE_LOG 107): this player, market, line and opponent
              sport: row.sport, player: row.player, market: row.market, line: row.ours?.line ?? row.line,
              opponent: row.ours?.opponent || row.opponent || '', team: row.team || '' })} style={{
              flex: '1 1 160px', padding: 12, borderRadius: 14, cursor: 'pointer', fontWeight: 900, fontSize: 14,
              border: `1px solid ${th.primary}`, background: 'transparent', color: T.white }}>
              Full projection →
            </button>
          ) : null}
        </div>
      </Glass>

      {row.hits ? (
        <Section title="Performance" right={<Pills size="sm" value={win} onChange={setWin}
                 options={[{ key: 'l5', label: 'L5' }, { key: 'l10', label: 'L10' }, { key: 'l20', label: 'L20' }]} />}>
          <Glass style={{ padding: 12 }}>
            <HitChart games={games} line={row.line} proj={o?.projection ?? null}
                      projTone={side === 'under' ? LEAN.under : LEAN.over} bookName="Line" />
            <div style={{ display: 'flex', gap: 18, fontSize: 12.5, color: T.muted, margin: '6px 4px 14px' }}>
              <span>Avg L10 <b style={{ color: T.white }}>{fmtLine(row.hits.avg10)}</b></span>
              <span>Median L10 <b style={{ color: T.white }}>{fmtLine(row.hits.median10)}</b></span>
              <span>Season <b style={{ color: T.white }}>{fmtLine(row.hits.season_avg)}</b></span>
            </div>
            <HitBars hits={row.hits} side={side} />
          </Glass>
        </Section>
      ) : null}

      <Section title={`Every book · ${side}`}>
        <Glass style={{ padding: 6 }}>
          {books.map(b => {
            const e = row.books[b]
            const ev = row.ev?.[b]?.[side]?.ev ?? row.ev_book?.[b]?.[side]?.ev
            const isBest = row.best?.[side]?.book === b
            return (
              <div key={b} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 10px',
                                    borderBottom: `1px solid ${T.glassLine}` }}>
                <BookDot book={b} size={26} />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 800, fontSize: 14 }}>{bookMeta(b).label}</div>
                  <div style={{ fontSize: 11.5, color: T.muted }}>
                    {e.kind === 'standard' || e.kind === 'goblin' || e.kind === 'demon' ? `pick'em · ${e.kind}` : e.kind === 'main' ? 'main line'
                      : e.line == null && (row.specials || []).some(x => x.book === b) ? "pick'em · goblins & demons only" : e.kind || 'ladder'}
                    {(e.n_alts ?? (e.alts || []).length) ? ` · ${e.n_alts ?? (e.alts || []).length} alt` : ''}
                  </div>
                </div>
                <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 18, width: 52, textAlign: 'right' }}>{fmtLine(e.line)}</div>
                <div style={{ width: 64, textAlign: 'right' }}>
                  <div style={{ fontWeight: 800, fontSize: 14, color: isBest ? th.primary : T.white }}>{fmtAm(e[side])}</div>
                  <div style={{ fontSize: 11, color: T.muted }}>{e[side] == null ? '' : pct(implied(e[side]))}</div>
                </div>
                <div style={{ width: 62, textAlign: 'right', fontSize: 12, fontWeight: 800,
                              color: ev == null ? T.muted2 : ev >= 0 ? LEAN.over : T.muted }}>
                  {ev == null ? '' : `${ev >= 0 ? '+' : ''}${(ev * 100).toFixed(1)}%`}
                </div>
              </div>
            )
          })}
          <div style={{ fontSize: 11.5, color: T.muted2, padding: '10px 10px 6px' }}>
            {row.fair || !row.fair_book
              ? <>EV is against the sharp books' no-vig price at the main line{row.fair ? ` (${row.fair.from.map(b => bookMeta(b).label).join(', ')})` : ' — no sharp price yet'}.</>
              : <>No sharp book prices this line: EV is against {row.fair_book.from.map(b => bookMeta(b).label).join(', ')}&apos;s no-vig price at the main line.</>}
          </div>
        </Glass>
      </Section>

      {(row.specials || []).length ? (
        // FREEZE_LOG 120: every PrizePicks goblin / demon line of this prop with
        // our price at its own line. Both are played More only.
        <Section title="Goblins & demons · PrizePicks">
          <Glass style={{ padding: 6 }}>
            {row.specials.map(x => {
              const so = x.ours
              const oc = so?.over_chance
              const lean = so?.model_lean
              return (
                <div key={`${x.kind}${x.line}`} style={{ display: 'grid', gridTemplateColumns: '92px 54px 1fr 1fr', gap: 8,
                                                          padding: '9px 10px', borderBottom: `1px solid ${T.glassLine}`, alignItems: 'center',
                                                          background: x.line === row.line ? tint(th.primary, 0.12) : 'transparent' }}>
                  <span style={{ fontSize: 12.5, fontWeight: 800, color: x.kind === 'goblin' ? LEAN.over : LEAN.under }}>{x.label}</span>
                  <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 17 }}>O {fmtLine(x.line)}</span>
                  <span style={{ fontSize: 12.5, color: T.muted }}>
                    {so ? <>Baseline <b style={{ color: T.white }}>{fmtLine(so.projection)}</b>{lean ? <span style={{ color: lean === 'OVER' ? LEAN.over : LEAN.under, fontWeight: 800 }}> {lean === 'OVER' ? 'over' : 'under'}</span> : null}</>
                      : <span style={{ color: T.muted2 }}>not priced yet</span>}
                  </span>
                  <span style={{ fontSize: 12.5, color: T.muted, textAlign: 'right' }}>
                    {oc != null ? <>Over <b style={{ color: oc >= 0.5 ? LEAN.over : T.white }}>{pct(oc)}</b></> : null}
                  </span>
                </div>
              )
            })}
            <div style={{ fontSize: 11.5, color: T.muted2, padding: '10px 10px 6px' }}>
              A goblin pays less and a demon pays more than a standard line; PrizePicks takes both on the More only. Over is our chance the more hits at that line.
            </div>
          </Glass>
        </Section>
      ) : null}

      {alts.length > 1 ? (
        <Section title="Alt lines · best price">
          <Glass style={{ padding: 6 }}>
            {alts.map(a => (
              <div key={a.line} style={{ display: 'grid', gridTemplateColumns: '60px 1fr 1fr', gap: 8, padding: '8px 10px',
                                         borderBottom: `1px solid ${T.glassLine}`, alignItems: 'center',
                                         background: a.line === row.line ? tint(th.primary, 0.12) : 'transparent' }}>
                <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 17 }}>{fmtLine(a.line)}</span>
                <span style={{ fontSize: 13 }}>{a.over ? <>O <b>{fmtAm(a.over.price)}</b> <span style={{ color: bookMeta(a.over.book).color, fontSize: 11.5 }}>{bookMeta(a.over.book).short}</span></> : <span style={{ color: T.muted2 }}>—</span>}</span>
                <span style={{ fontSize: 13 }}>{a.under ? <>U <b>{fmtAm(a.under.price)}</b> <span style={{ color: bookMeta(a.under.book).color, fontSize: 11.5 }}>{bookMeta(a.under.book).short}</span></> : <span style={{ color: T.muted2 }}>—</span>}</span>
              </div>
            ))}
          </Glass>
        </Section>
      ) : null}

      <Section title="Line movement">
        <Glass style={{ padding: 14 }}>
          {hist == null ? <div style={{ color: T.muted, fontSize: 13 }}>Loading moves…</div> : <Movement history={hist} now={histState.at} />}
        </Glass>
      </Section>

      {ins.length ? (
        <Section title="What stands out">
          <Glass style={{ padding: 14, display: 'grid', gap: 10 }}>
            {ins.map((x, i) => (
              <div key={i} style={{ display: 'flex', gap: 10, alignItems: 'flex-start', fontSize: 14, lineHeight: 1.45 }}>
                <span style={{ width: 8, height: 8, borderRadius: 4, marginTop: 6, flex: '0 0 8px',
                               background: x.tone === 'good' ? LEAN.over : x.tone === 'bad' ? LEAN.under : x.tone === 'brand' ? th.primary : T.muted2 }} />
                <span>{x.text}</span>
              </div>
            ))}
          </Glass>
        </Section>
      ) : null}

      {row.hits?.games?.length ? (
        <Section title="Game log">
          <Glass style={{ padding: 6 }}>
            {row.hits.games.map((g, i) => {
              const hit = g.value > row.line ? 'over' : g.value < row.line ? 'under' : 'push'
              return (
                <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 10px',
                                      borderBottom: `1px solid ${T.glassLine}`, fontSize: 13.5 }}>
                  <span style={{ width: 54, color: T.muted }}>{g.label}</span>
                  <span style={{ flex: 1 }}>{g.home === false ? '@ ' : 'vs '}{g.opponent}</span>
                  <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 16 }}>{fmtLine(g.value)}</span>
                  <span style={{ width: 54, textAlign: 'right', fontSize: 11.5, fontWeight: 800,
                                 color: hit === 'push' ? T.muted : hit === side ? LEAN.over : LEAN.under }}>
                    {hit === 'push' ? 'PUSH' : hit === side ? 'HIT' : 'MISS'}
                  </span>
                </div>
              )
            })}
          </Glass>
        </Section>
      ) : null}
      <div style={{ height: 30 }} />
    </div>
  )
}
