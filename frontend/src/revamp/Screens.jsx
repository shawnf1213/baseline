// The revamp's other screens (FREEZE_LOG 104): Pro (EV+, arbitrage, middles),
// Sheets, Insights, Players, My Picks, and the tabs still to come.
import { useEffect, useMemo, useState } from 'react'
import { T } from '../mobile/theme'
import PlayerPhoto from '../mobile/PlayerPhoto'
import { bookMeta, decimal, fetchProFeed, fmtAm, fmtLine, implied, leadSide, pct, startLabel } from './data'
import { BookDot, EmptyState, Glass, Loading, Pills, Section, SideTag } from './ui'
import { insightsFor } from './logic'
import { LEAN, tint, useTheme } from './sportTheme'

const PHOTO = { nba: 'nba', nfl: 'nfl', tennis: 'tennis' }

function MiniRow({ row, right, sub, onOpen }) {
  return (
    <div onClick={onOpen} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '11px 12px',
                                   borderBottom: `1px solid ${T.glassLine}`, cursor: onOpen ? 'pointer' : 'default' }}>
      <PlayerPhoto name={row.player} size={34} sport={PHOTO[row.sport] || 'nba'} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontWeight: 800, fontSize: 14.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{row.player}</div>
        <div style={{ fontSize: 12, color: T.muted, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{sub}</div>
      </div>
      {right}
    </div>
  )
}

// ── PRO ──────────────────────────────────────────────────────────────────────
export function ProScreen({ sport, rows, onOpen }) {
  const th = useTheme()
  const [kind, setKind] = useState('ev')
  const key = `${sport}|${kind}`
  const [res, setRes] = useState({ key: null, data: null, err: null })
  const data = res.key === key ? res.data : null
  const err = res.key === key ? res.err : null
  useEffect(() => {
    const ac = new AbortController()
    fetchProFeed(sport, kind, ac.signal).then(d => setRes({ key, data: d, err: null }))
      .catch(e => { if (!ac.signal.aborted) setRes({ key, data: null, err: e?.message || 'failed' }) })
    return () => ac.abort()
  }, [sport, kind, key])
  const [who, setWho] = useState('sportsbook')
  const byKey = useMemo(() => new Map((rows || []).map(r => [`${r.player_key}|${r.market}`, r])), [rows])
  const open = (p) => { const r = byKey.get(`${p.player_key}|${p.market}`); if (r) onOpen(r) }
  const list = (data?.rows || []).filter(r => kind !== 'ev' || who === 'all' || (r.kind || 'sportsbook') === who)
  return (
    <div>
      <Pills value={kind} onChange={setKind} options={[
        { key: 'ev', label: '+EV' }, { key: 'arb', label: 'Arbitrage' }, { key: 'middle', label: 'Middles' }]} />
      {kind === 'ev' ? (
        <div style={{ marginTop: 10 }}>
          <Pills size="sm" value={who} onChange={setWho} options={[
            { key: 'sportsbook', label: 'Sportsbooks' }, { key: 'dfs', label: 'Pick\u2019em legs' },
            { key: 'exchange', label: 'Exchanges' }, { key: 'all', label: 'All' }]} />
        </div>
      ) : null}
      <div style={{ color: T.muted, fontSize: 12.5, margin: '10px 2px 12px', lineHeight: 1.5 }}>
        {kind === 'ev' ? 'Prices better than the sharp books’ no-vig line at the same number. Pick’em legs are marked: they can’t be bet alone.'
          : kind === 'arb' ? 'The best OVER and the best UNDER at one line on two sportsbooks, together under 100% implied.'
            : 'An OVER on one sportsbook and a higher UNDER on another: both win when it lands between.'}
      </div>
      {data == null && !err ? <Loading label="Scanning every book…" /> : err ? <EmptyState title="Unavailable" hint={err} />
        : !list.length ? <EmptyState title="Nothing right now" hint="The books are in line with each other. This refreshes every few minutes." /> : (
          <Glass style={{ padding: 4 }}>
            {list.map((r, i) => {
              const p = r.prop
              if (kind === 'ev') {
                return <MiniRow key={i} row={p} onOpen={() => open(p)}
                  sub={<>{p.market_label} · {r.side.toUpperCase()} {fmtLine(r.line)} · <span style={{ color: bookMeta(r.book).color }}>{bookMeta(r.book).label}</span> {fmtAm(r.price)}
                    {r.kind === 'dfs' ? <span style={{ marginLeft: 6, fontSize: 10, fontWeight: 800, color: th.secondary }}>PICK'EM LEG</span>
                      : r.kind === 'exchange' ? <span style={{ marginLeft: 6, fontSize: 10, fontWeight: 800, color: T.amber }}>BEFORE FEES</span> : null}</>}
                  right={<span style={{ padding: '5px 9px', borderRadius: 999, background: LEAN.over, color: LEAN.onOver, fontWeight: 900, fontSize: 13 }}>+{(r.ev * 100).toFixed(1)}%</span>} />
              }
              if (kind === 'arb') {
                return <MiniRow key={i} row={p} onOpen={() => open(p)}
                  sub={<>{p.market_label} {fmtLine(p.line)} · O {fmtAm(r.over.price)} {bookMeta(r.over.book).short} / U {fmtAm(r.under.price)} {bookMeta(r.under.book).short}</>}
                  right={<span style={{ padding: '5px 9px', borderRadius: 999, background: th.primary, color: th.on, fontWeight: 900, fontSize: 13 }}>{(r.margin * 100).toFixed(1)}%</span>} />
              }
              return <MiniRow key={i} row={p} onOpen={() => open(p)}
                sub={<>{p.market_label} · O {fmtLine(r.over.line)} {bookMeta(r.over.book).short} {fmtAm(r.over.price)} / U {fmtLine(r.under.line)} {bookMeta(r.under.book).short} {fmtAm(r.under.price)}</>}
                right={<span style={{ padding: '5px 9px', borderRadius: 999, background: tint(th.primary, 0.18), border: `1px solid ${th.primary}`, color: T.white, fontWeight: 900, fontSize: 13 }}>{r.gap.toFixed(1)} gap</span>} />
            })}
          </Glass>
        )}
    </div>
  )
}

// ── SHEETS ───────────────────────────────────────────────────────────────────
const SHEETS = [
  { key: 'gaps', label: 'Line gaps', hint: 'Baseline’s projection against the consensus line — the widest first.' },
  { key: 'streaks', label: 'Streaks', hint: 'Hit 80%+ (or 20% or less) of the last 10 at tonight’s line.' },
  { key: 'shop', label: 'Line shopping', hint: 'The same prop at different numbers across books.' },
  { key: 'value', label: 'Best prices', hint: 'The best price on each side against the no-vig line.' },
]

export function SheetsScreen({ rows, onOpen }) {
  const th = useTheme()
  const [sheet, setSheet] = useState('gaps')
  const list = useMemo(() => {
    const rs = rows || []
    if (sheet === 'gaps') {
      return rs.filter(r => r.ours?.edge != null && r.line).map(r => ({ r, v: r.ours.edge / r.line }))
        .sort((a, b) => Math.abs(b.v) - Math.abs(a.v)).slice(0, 60)
    }
    if (sheet === 'streaks') {
      return rs.filter(r => r.hits?.l10?.n >= 8 && (r.hits.l10.pct >= 80 || r.hits.l10.pct <= 20))
        .map(r => ({ r, v: Math.abs(r.hits.l10.pct - 50) })).sort((a, b) => b.v - a.v).slice(0, 60)
    }
    if (sheet === 'shop') {
      return rs.map(r => {
        const ls = Object.values(r.books || {}).map(e => e.line).filter(x => x != null)
        return { r, v: ls.length >= 2 ? Math.max(...ls) - Math.min(...ls) : 0 }
      }).filter(x => x.v >= 1).sort((a, b) => b.v - a.v).slice(0, 60)
    }
    return rs.flatMap(r => ['over', 'under'].map(s => {
      const b = r.best?.[s]
      const ev = b ? r.ev?.[b.book]?.[s]?.ev : null
      return ev != null ? { r, v: ev, side: s, b } : null
    })).filter(Boolean).sort((a, b) => b.v - a.v).slice(0, 60)
  }, [rows, sheet])
  const meta = SHEETS.find(s => s.key === sheet)
  return (
    <div>
      <Pills value={sheet} onChange={setSheet} options={SHEETS} size="sm" />
      <div style={{ color: T.muted, fontSize: 12.5, margin: '10px 2px 12px' }}>{meta.hint}</div>
      {!list.length ? <EmptyState title="Nothing on this sheet yet" hint="It fills as the books post and the model prices tonight's props." /> : (
        <Glass style={{ padding: 4 }}>
          {list.map(({ r, v, side, b }, i) => {
            if (sheet === 'gaps') {
              const s = (r.ours.lean || (v >= 0 ? 'OVER' : 'UNDER')).toLowerCase()
              return <MiniRow key={i} row={r} onOpen={() => onOpen(r)}
                sub={<>{r.market_label} · line {fmtLine(r.line)} · Baseline {fmtLine(r.ours.projection)}</>}
                right={<div style={{ textAlign: 'right' }}><SideTag side={s}>{r.ours.edge >= 0 ? '+' : ''}{r.ours.edge.toFixed(1)}</SideTag></div>} />
            }
            if (sheet === 'streaks') {
              const over = r.hits.l10.pct >= 80
              return <MiniRow key={i} row={r} onOpen={() => onOpen(r)}
                sub={<>{r.market_label} {fmtLine(r.line)} · {r.hits.l10.hit}/{r.hits.l10.n} over · L20 {r.hits.l20?.pct ?? '—'}%</>}
                right={<SideTag side={over ? 'over' : 'under'}>{over ? r.hits.l10.pct : 100 - r.hits.l10.pct}%</SideTag>} />
            }
            if (sheet === 'shop') {
              const es = Object.entries(r.books).filter(([, e]) => e.line != null).sort((a, c) => a[1].line - c[1].line)
              return <MiniRow key={i} row={r} onOpen={() => onOpen(r)}
                sub={<>{r.market_label} · {es.map(([bk, e]) => `${bookMeta(bk).short} ${fmtLine(e.line)}`).join(' · ')}</>}
                right={<span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 16, color: th.primary }}>{v.toFixed(1)}</span>} />
            }
            return <MiniRow key={i} row={r} onOpen={() => onOpen(r)}
              sub={<>{r.market_label} · {side.toUpperCase()} {fmtLine(r.line)} · {bookMeta(b.book).label} {fmtAm(b.price)}</>}
              right={<span style={{ fontWeight: 900, fontSize: 13, color: v >= 0 ? LEAN.over : T.muted }}>{v >= 0 ? '+' : ''}{(v * 100).toFixed(1)}%</span>} />
          })}
        </Glass>
      )}
    </div>
  )
}

// ── INSIGHTS ─────────────────────────────────────────────────────────────────
export function InsightsScreen({ rows, onOpen }) {
  const th = useTheme()
  const items = useMemo(() => {
    const out = []
    for (const r of rows || []) {
      const side = leadSide(r)
      for (const x of insightsFor(r, side)) {
        if (x.tone === 'flat') continue
        const w = x.tone === 'brand' ? 2 : 1
        out.push({ r, x, w: w + (r.ours?.confidence || 0) / 50 })
      }
    }
    return out.sort((a, b) => b.w - a.w).slice(0, 80)
  }, [rows])
  if (!items.length) return <EmptyState title="No insights yet" hint="They are written from the hit rates, the books and our projections as the slate fills." />
  return (
    <div style={{ display: 'grid', gap: 10 }}>
      {items.map(({ r, x }, i) => (
        <Glass key={i} style={{ padding: 12 }} onClick={() => onOpen(r)}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <PlayerPhoto name={r.player} size={30} sport={PHOTO[r.sport] || 'nba'} />
            <div style={{ fontWeight: 800, fontSize: 14 }}>{r.player}</div>
            <div style={{ fontSize: 12, color: th.primary, fontWeight: 700 }}>{r.market_label} {fmtLine(r.line)}</div>
          </div>
          <div style={{ fontSize: 14, marginTop: 8, lineHeight: 1.45, display: 'flex', gap: 8 }}>
            <span style={{ width: 8, height: 8, borderRadius: 4, marginTop: 6, flex: '0 0 8px',
                           background: x.tone === 'good' ? LEAN.over : x.tone === 'bad' ? LEAN.under : th.primary }} />
            {x.text}
          </div>
        </Glass>
      ))}
    </div>
  )
}

// ── PLAYERS ──────────────────────────────────────────────────────────────────
export function PlayersScreen({ rows, onOpen }) {
  const [q, setQ] = useState('')
  const players = useMemo(() => {
    const m = new Map()
    for (const r of rows || []) {
      const p = m.get(r.player_key) || { player: r.player, sport: r.sport, team: r.team, opponent: r.opponent, start: r.start, rows: [] }
      p.rows.push(r)
      m.set(r.player_key, p)
    }
    const qq = q.trim().toLowerCase()
    return [...m.values()].filter(p => !qq || p.player.toLowerCase().includes(qq) || (p.team || '').toLowerCase().includes(qq))
      .sort((a, b) => b.rows.length - a.rows.length)
  }, [rows, q])
  return (
    <div>
      <input value={q} onChange={e => setQ(e.target.value)} placeholder="Find a player"
             style={{ width: '100%', boxSizing: 'border-box', background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLine}`,
                      borderRadius: 12, padding: '11px 12px', color: T.white, fontSize: 14, outline: 'none', marginBottom: 12 }} />
      <Glass style={{ padding: 4 }}>
        {players.slice(0, 80).map(p => (
          <div key={p.player} style={{ padding: '10px 12px', borderBottom: `1px solid ${T.glassLine}` }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <PlayerPhoto name={p.player} size={36} sport={PHOTO[p.sport] || 'nba'} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 800 }}>{p.player}</div>
                <div style={{ fontSize: 12, color: T.muted }}>{[p.team, p.opponent ? `vs ${p.opponent}` : '', startLabel(p.start)].filter(Boolean).join(' · ')}</div>
              </div>
              <span style={{ fontSize: 12, color: T.muted2 }}>{p.rows.length} props</span>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
              {p.rows.map(r => (
                <button key={r.market} onClick={() => onOpen(r)} style={{
                  padding: '5px 9px', borderRadius: 999, border: `1px solid ${T.glassLine}`, background: 'rgba(255,255,255,0.03)',
                  color: T.white, fontSize: 12, cursor: 'pointer' }}>
                  {r.market_label} <b>{fmtLine(r.line)}</b>
                </button>
              ))}
            </div>
          </div>
        ))}
      </Glass>
    </div>
  )
}

// ── MY PICKS ─────────────────────────────────────────────────────────────────
function slipText(slip) {
  return slip.map(p => `${p.player} — ${p.market_label} ${p.side.toUpperCase()} ${fmtLine(p.line)}${p.price != null ? ` (${fmtAm(p.price)} ${bookMeta(p.book).label})` : ''}`).join('\n')
}

export function MyPicksScreen({ slip, setSlip, onOpenPick }) {
  const th = useTheme()
  const [copied, setCopied] = useState(false)
  const priced = slip.filter(p => p.price != null)
  const parlay = priced.length >= 2 ? priced.reduce((a, p) => a * decimal(p.price), 1) : null
  const parlayAm = parlay == null ? null : parlay >= 2 ? Math.round((parlay - 1) * 100) : Math.round(-100 / (parlay - 1))
  const hitAll = priced.length >= 2 ? priced.reduce((a, p) => a * (p.fair ?? implied(p.price)), 1) : null
  const exportCsv = () => {
    const head = 'player,sport,market,side,line,book,price,added'
    const lines = slip.map(p => [p.player, p.sport, p.market_label, p.side, p.line, p.book || '', p.price ?? '', new Date(p.ts).toISOString()]
      .map(v => `"${String(v).replace(/"/g, '""')}"`).join(','))
    const blob = new Blob([[head, ...lines].join('\n')], { type: 'text/csv' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'baseline-my-picks.csv'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 2000)
  }
  const share = async () => {
    const text = `My Baseline picks\n${slipText(slip)}`
    try {
      if (navigator.share) { await navigator.share({ title: 'My Baseline picks', text }); return }
    } catch { /* cancelled */ }
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1600) } catch { /* blocked */ }
  }
  if (!slip.length) {
    return <EmptyState title="No picks yet" hint="Tap “My Picks +” on any prop. Your picks stay on this device; share or export them from here." />
  }
  return (
    <div>
      <Glass style={{ padding: 14 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 22 }}>{slip.length} pick{slip.length === 1 ? '' : 's'}</div>
          {parlayAm != null ? (
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontSize: 10.5, color: T.muted, letterSpacing: 1, fontWeight: 700 }}>PARLAY ({priced.length} PRICED)</div>
              <div style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 20 }}>{fmtAm(parlayAm)} <span style={{ fontSize: 13, color: T.muted }}>· all hit {pct(hitAll, 1)}</span></div>
            </div>
          ) : null}
        </div>
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <button onClick={share} style={{ flex: 1, padding: 11, borderRadius: 12, border: 'none', cursor: 'pointer', fontWeight: 900,
                                           background: th.primary, color: th.on }}>{copied ? 'Copied' : 'Share'}</button>
          <button onClick={exportCsv} style={{ flex: 1, padding: 11, borderRadius: 12, border: `1px solid ${T.glassLineHi}`, cursor: 'pointer',
                                               fontWeight: 800, background: 'rgba(255,255,255,0.04)', color: T.white }}>Export CSV</button>
          <button onClick={() => setSlip([])} style={{ padding: '11px 14px', borderRadius: 12, border: `1px solid ${T.glassLine}`, cursor: 'pointer',
                                                       fontWeight: 800, background: 'transparent', color: T.muted }}>Clear</button>
        </div>
      </Glass>
      <Section title="Picks">
        <Glass style={{ padding: 4 }}>
          {slip.map((p, i) => (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '11px 12px', borderBottom: `1px solid ${T.glassLine}` }}>
              <div style={{ flex: 1, minWidth: 0, cursor: 'pointer' }} onClick={() => onOpenPick?.(p)}>
                <div style={{ fontWeight: 800 }}>{p.player}</div>
                <div style={{ fontSize: 12.5, color: T.muted }}>{p.market_label} · {startLabel(p.start)}</div>
              </div>
              <SideTag side={p.side}>{p.side === 'under' ? 'U' : 'O'} {fmtLine(p.line)}</SideTag>
              <div style={{ width: 70, textAlign: 'right', fontSize: 12.5 }}>
                {p.book ? <><BookDot book={p.book} size={16} /> <b>{fmtAm(p.price)}</b></> : <span style={{ color: T.muted2 }}>—</span>}
              </div>
              <button onClick={() => setSlip(slip.filter((_, j) => j !== i))} style={{ background: 'none', border: 'none', color: T.muted2,
                                                                                       fontSize: 18, cursor: 'pointer' }}>×</button>
            </div>
          ))}
        </Glass>
      </Section>
    </div>
  )
}

// ── STILL TO COME ────────────────────────────────────────────────────────────
export function ComingScreen({ title, hint }) {
  return <EmptyState title={title} hint={hint} />
}
