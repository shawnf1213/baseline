import { useCallback, useEffect, useMemo, useState } from 'react'
import { T, useIsWide } from './theme'
import { Card, Spinner, Empty, PageTitle, SectionLabel } from './bits'
import PLChart from './PLChart'
import { fetchPL, updatePLEntry, deletePLEntry } from '../utils/api'
import { money, signed, pct, shortDate } from './plFormat'

// ── THE MEMBER'S OWN P/L ─────────────────────────────────────────────────────
// Operator, 2026-10-19: "a tab that allows users to track their P/L based on
// the plays they take using the optimizer on the website". The member puts
// plays on the slip from the boards and logs the entry they placed; this is
// where it lands. Legs grade themselves from what Baseline already grades
// (backend src/pl.py), and the member settles anything the books pay by a
// table: a void or push inside an entry, or a flex that missed a leg.
//
// THE MEMBER'S NUMBERS, NOT BASELINE'S. Nothing here is the posted record, and
// nothing here is shown to anyone but the signed-in member.

const FINAL = ['won', 'lost', 'refunded', 'settled']
const PERIODS = [{ key: '7', label: '7D', days: 7 }, { key: '30', label: '30D', days: 30 },
                 { key: 'all', label: 'All' }]
const SPORTS = [{ key: 'all', label: 'All' }, { key: 'tennis', label: 'Tennis' },
                { key: 'nba', label: 'NBA' }, { key: 'nfl', label: 'NFL' }]
const BOOK_LABEL = { prizepicks: 'PrizePicks', underdog: 'Underdog', other: 'Other' }
const TYPE_LABEL = { power: 'Power', flex: 'Flex', single: 'Single' }

const eyebrow = { fontFamily: T.cond, fontWeight: 700, fontSize: 11, letterSpacing: 1.4,
                  textTransform: 'uppercase', color: T.muted2 }
const ghostBtn = {
  minHeight: 36, padding: '0 14px', borderRadius: T.r1, cursor: 'pointer',
  background: 'rgba(255,255,255,0.05)', border: `1px solid ${T.glassLine}`, color: T.white,
  fontFamily: T.cond, fontWeight: 800, fontSize: 12, letterSpacing: 1, textTransform: 'uppercase',
  WebkitTapHighlightColor: 'transparent',
}
const smallBtn = { ...ghostBtn, minHeight: 40, fontSize: 12.5 }
const tinyBtn = { ...ghostBtn, minHeight: 34, minWidth: 40, padding: '0 8px', fontSize: 11.5,
                  color: T.muted }
const primaryBtn = {
  width: '100%', minHeight: 50, border: 'none', borderRadius: 13, background: T.green,
  color: '#000', cursor: 'pointer', fontFamily: T.cond, fontWeight: 800, fontSize: 16,
  letterSpacing: 1, textTransform: 'uppercase',
}
// 16px, or iOS zooms the page when the field takes focus.
const field = {
  width: '100%', height: 40, borderRadius: 10, boxSizing: 'border-box',
  background: 'rgba(255,255,255,0.04)', border: `1px solid ${T.glassLineHi}`,
  color: T.white, fontSize: 16, fontFamily: T.font, paddingRight: 10,
}

// Status always ships as an icon and a word, never as a colour alone.
function statusOf(e) {
  const tone = (e.pnl || 0) > 0 ? T.green : (e.pnl || 0) < 0 ? T.red : T.muted
  switch (e.status) {
    case 'won': return { label: 'Won', icon: 'check', tone: T.green }
    case 'lost': return { label: 'Lost', icon: 'x', tone: T.red }
    case 'refunded': return { label: 'Refunded', icon: 'undo', tone: T.muted }
    case 'settled': return { label: 'Settled', icon: 'coin', tone }
    case 'review': return { label: 'Review', icon: 'alert', tone: T.amber }
    default: return { label: 'Open', icon: 'clock', tone: T.muted }
  }
}

function Icon({ name, color, size = 13 }) {
  const p = { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: color,
              strokeWidth: 2.6, strokeLinecap: 'round', strokeLinejoin: 'round',
              'aria-hidden': true, style: { flexShrink: 0 } }
  switch (name) {
    case 'check': return <svg {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
    case 'x': return <svg {...p}><path d="M6 6l12 12M18 6L6 18" /></svg>
    case 'undo': return <svg {...p}><path d="M9 14L4 9l5-5" /><path d="M4 9h11a5 5 0 0 1 0 10h-3" /></svg>
    case 'coin': return <svg {...p}><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5v9" /></svg>
    case 'alert': return <svg {...p}><path d="M12 8v5M12 16.5v.01" /><circle cx="12" cy="12" r="9" /></svg>
    case 'up': return <svg {...p}><path d="M12 19V5M5.5 11.5L12 5l6.5 6.5" /></svg>
    case 'down': return <svg {...p}><path d="M12 5v14M5.5 12.5L12 19l6.5-6.5" /></svg>
    case 'dash': return <svg {...p}><path d="M5 12h14" /></svg>
    default: return <svg {...p}><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></svg>
  }
}

function StatusPill({ st }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, flexShrink: 0,
                   padding: '3px 8px', borderRadius: 7, border: `1px solid ${st.tone}44`,
                   background: `${st.tone}14`, color: st.tone, fontFamily: T.cond,
                   fontWeight: 800, fontSize: 11, letterSpacing: 1, textTransform: 'uppercase' }}>
      <Icon name={st.icon} color={st.tone} size={12} />{st.label}
    </span>
  )
}

const entryTitle = (e) => {
  const n = e.legs.length
  return `${BOOK_LABEL[e.book] || 'Other'} · ${n === 1 ? 'Single'
    : `${n}-Pick ${TYPE_LABEL[e.entry_type] || ''}`}`
}

// The summary, recomputed for whatever the filters leave. The server sends one
// for everything, and a 7-day or NBA-only view needs its own.
function summarise(entries) {
  const settled = entries.filter(e => FINAL.includes(e.status))
  const sum = (xs) => xs.reduce((a, b) => a + (b || 0), 0)
  const staked = sum(settled.map(e => e.stake))
  const net = sum(settled.map(e => e.payout)) - staked
  const won = settled.filter(e => (e.pnl || 0) > 0).length
  const lost = settled.filter(e => (e.pnl || 0) < 0).length
  const open = entries.filter(e => !FINAL.includes(e.status))
  let cum = 0
  const series = settled.slice()
    .sort((a, b) => (a.played_at || '').localeCompare(b.played_at || '') || a.id - b.id)
    .map(e => { cum += e.pnl || 0; return { net: Math.round(cum * 100) / 100, entry: e } })
  const groups = (key) => {
    const m = new Map()
    for (const e of settled) {
      const g = m.get(e[key]) || { key: e[key], n: 0, staked: 0, net: 0 }
      g.n += 1; g.staked += e.stake; g.net += e.pnl || 0
      m.set(e[key], g)
    }
    return [...m.values()].sort((a, b) => b.staked - a.staked)
  }
  return {
    net, staked, roi: staked ? net / staked : null, won, lost,
    even: settled.length - won - lost, settled: settled.length,
    open: open.length, openStake: sum(open.map(e => e.stake)),
    review: entries.filter(e => e.status === 'review').length,
    series, byBook: groups('book'), bySport: groups('sport'),
  }
}

export default function PLTab({ onGoBoards }) {
  const wide = useIsWide()
  const [entries, setEntries] = useState(null)
  const [err, setErr] = useState(null)
  // The period and its cutoff, fixed when it is picked rather than read from
  // the clock on every render.
  const [range, setRange] = useState({ key: 'all', cut: null })
  const setPeriod = (key) => {
    const days = PERIODS.find(p => p.key === key)?.days
    setRange({ key, cut: days ? Date.now() - days * 86400e3 : null })
  }
  const [sport, setSport] = useState('all')
  const [shown, setShown] = useState(30)

  const load = useCallback(async (signal) => {
    try {
      const d = await fetchPL(signal)
      setEntries(d?.entries || [])
      setErr(null)
    } catch (e) {
      if (e?.code === 'ERR_CANCELED') return
      setErr({ status: e?.response?.status || 0 })
    }
  }, [])
  // Every visit reads afresh: the read is what grades the open legs.
  useEffect(() => {
    const c = new AbortController()
    load(c.signal)
    return () => c.abort()
  }, [load])

  const replace = (e) => setEntries(xs => xs.map(x => (x.id === e.id ? e : x)))
  const act = async (id, body) => replace(await updatePLEntry(id, body))
  const remove = async (id) => {
    await deletePLEntry(id)
    setEntries(xs => xs.filter(x => x.id !== id))
  }

  const filtered = useMemo(() => (entries || []).filter(e =>
    (sport === 'all' || e.sport === sport)
    && (range.cut == null || Date.parse(e.played_at || e.created_at || '') >= range.cut)),
  [entries, range, sport])
  const s = useMemo(() => summarise(filtered), [filtered])

  const review = filtered.filter(e => e.status === 'review')
  const open = filtered.filter(e => e.status === 'open')
  const settled = useMemo(
    () => filtered.filter(e => FINAL.includes(e.status))
      .sort((a, b) => (b.played_at || '').localeCompare(a.played_at || '') || b.id - a.id),
    [filtered])

  const describe = (e) => {
    const st = statusOf(e)
    return `${st.label} ${signed(e.pnl)} · ${entryTitle(e)}`
  }

  const header = (
    <PageTitle sub={<span style={{ color: T.muted2 }}>
      Your entries, graded as the results come in</span>}>P/L</PageTitle>
  )

  if (err) {
    return (
      <div>
        {header}
        {err.status === 401 ? (
          <Empty icon="🔒" title="Sign in to track your P/L"
                 hint="Your entries are saved to your account. Reload the page and sign in again." />
        ) : err.status === 403 ? (
          <Empty icon="🔒" title="P/L tracking is part of the membership" />
        ) : (
          <>
            <Empty icon="⚠️" title="Couldn't load your P/L" hint="Check your connection and try again." />
            <div style={{ textAlign: 'center' }}>
              <button onClick={() => load()} style={ghostBtn}>Try again</button>
            </div>
          </>
        )}
      </div>
    )
  }
  if (!entries) {
    return <div>{header}<div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}>
      <Spinner size={28} /></div></div>
  }

  if (!entries.length) {
    return (
      <div>
        {header}
        <Card style={{ padding: '22px 18px', textAlign: 'center' }}>
          <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 20, color: T.white }}>
            No entries yet</div>
          <div style={{ color: T.muted, fontSize: 13.5, lineHeight: 1.55, marginTop: 8,
                        maxWidth: 380, marginLeft: 'auto', marginRight: 'auto' }}>
            Tap <b style={{ color: T.white }}>+</b> on the plays you take on the Boards,
            then open the slip and log the entry you placed: stake, and what your
            app pays. The legs grade themselves as the games finish.
          </div>
          {onGoBoards && (
            <button onClick={onGoBoards} style={{ ...primaryBtn, marginTop: 18, maxWidth: 320 }}>
              Go to the Boards</button>
          )}
        </Card>
        <HowItWorks />
      </div>
    )
  }

  const trend = s.net > 0.004 ? { icon: 'up', label: 'Up', tone: T.green }
    : s.net < -0.004 ? { icon: 'down', label: 'Down', tone: T.red }
      : { icon: 'dash', label: 'Even', tone: T.muted }

  return (
    <div style={{ paddingBottom: 8 }}>
      {header}

      {/* Filters, one row, above everything they change. */}
      <div className="no-scrollbar" style={{ display: 'flex', alignItems: 'center', gap: 10,
                                             overflowX: 'auto', marginBottom: T.s3 }}>
        <Seg options={PERIODS} value={range.key} onChange={setPeriod} label="Period" />
        <Seg options={SPORTS} value={sport} onChange={setSport} label="Sport" />
      </div>

      <div style={{ display: 'grid', gap: T.s2,
                    gridTemplateColumns: wide ? 'minmax(0, 1fr) minmax(0, 1.6fr)' : '1fr' }}>
        <Card style={{ padding: '16px 18px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={eyebrow}>Net P/L</span>
            <span style={{ flex: 1 }} />
            <StatusPill st={trend} />
          </div>
          <div style={{ fontSize: 'clamp(36px, 13vw, 52px)', fontWeight: 800, color: T.white,
                        letterSpacing: -1.5, lineHeight: 1.05, marginTop: 6,
                        fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
            {signed(s.net)}</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
                        gap: '12px 14px', marginTop: 14, paddingTop: 12,
                        borderTop: `1px solid ${T.glassLine}` }}>
            <Stat k="ROI" v={pct(s.roi)} />
            <Stat k="Record" v={`${s.won}–${s.lost}${s.even ? `–${s.even}` : ''}`}
                  sub={s.even ? 'won · lost · even' : 'won · lost'} />
            <Stat k="Staked" v={money(s.staked)} sub={`${s.settled} settled`} />
            <Stat k="Open" v={String(s.open)}
                  sub={s.open ? `${money(s.openStake)} staked` : 'nothing pending'} />
          </div>
        </Card>

        <Card style={{ padding: '14px 14px 8px' }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 6 }}>
            <span style={eyebrow}>Cumulative P/L</span>
            <span style={{ color: T.muted2, fontSize: 11.5 }}>
              by entry, in the order played</span>
          </div>
          {s.series.length ? (
            <PLChart series={s.series} describe={describe} />
          ) : (
            <div style={{ color: T.muted, fontSize: 13, padding: '36px 8px', textAlign: 'center' }}>
              The curve starts with your first settled entry.</div>
          )}
        </Card>
      </div>

      {(s.byBook.length > 1 || s.bySport.length > 1) && (
        <Card style={{ padding: '12px 14px', marginTop: T.s2 }}>
          <Breakdown title="By book" rows={s.byBook} label={k => BOOK_LABEL[k] || k} />
          <Breakdown title="By sport" rows={s.bySport}
                     label={k => (k === 'mixed' ? 'Mixed' : k === 'tennis' ? 'Tennis' : String(k).toUpperCase())} />
        </Card>
      )}

      {!filtered.length && (
        <Empty title="No entries in this view" hint="Try a longer period or another sport." />
      )}

      {review.length > 0 && (
        <>
          <SectionLabel right={<span style={{ color: T.muted2, fontSize: 11 }}>{review.length}</span>}>
            Needs review</SectionLabel>
          <div style={{ color: T.muted, fontSize: 12.5, lineHeight: 1.5, margin: '-2px 2px 10px' }}>
            A leg pushed or did not play, or a flex missed a leg. The books pay
            these from a table, so enter what your app actually paid.
          </div>
          <div className="baseline-cols">
            {review.map(e => <EntryCard key={e.id} e={e} act={act} remove={remove} startOpen />)}
          </div>
        </>
      )}

      {open.length > 0 && (
        <>
          <SectionLabel right={<span style={{ color: T.muted2, fontSize: 11 }}>{open.length}</span>}>
            Open</SectionLabel>
          <div className="baseline-cols">
            {open.map(e => <EntryCard key={e.id} e={e} act={act} remove={remove} />)}
          </div>
        </>
      )}

      {settled.length > 0 && (
        <>
          <SectionLabel right={<span style={{ color: T.muted2, fontSize: 11 }}>{settled.length}</span>}>
            Settled</SectionLabel>
          <div className="baseline-cols">
            {settled.slice(0, shown).map(e => <EntryCard key={e.id} e={e} act={act} remove={remove} />)}
          </div>
          {settled.length > shown && (
            <div style={{ textAlign: 'center', marginTop: 6 }}>
              <button onClick={() => setShown(v => v + 30)} style={ghostBtn}>
                Show {Math.min(30, settled.length - shown)} more</button>
            </div>
          )}
        </>
      )}

      <HowItWorks />
    </div>
  )
}

function Stat({ k, v, sub }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ ...eyebrow, fontSize: 10 }}>{k}</div>
      <div style={{ color: T.white, fontSize: 19, fontWeight: 800, marginTop: 2,
                    fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap',
                    overflow: 'hidden', textOverflow: 'ellipsis' }}>{v}</div>
      {sub && <div style={{ color: T.muted2, fontSize: 11, marginTop: 1 }}>{sub}</div>}
    </div>
  )
}

function Breakdown({ title, rows, label }) {
  if (rows.length < 2) return null
  return (
    <div style={{ marginBottom: 6 }}>
      <div style={{ ...eyebrow, fontSize: 10, margin: '4px 0 6px' }}>{title}</div>
      {rows.map(r => (
        <div key={r.key} style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) auto auto auto',
                                  gap: 12, alignItems: 'baseline', padding: '5px 0',
                                  borderTop: `1px solid ${T.glassLine}`, fontSize: 13,
                                  fontVariantNumeric: 'tabular-nums' }}>
          <span style={{ color: T.white, fontWeight: 700 }}>{label(r.key)}</span>
          <span style={{ color: T.muted2 }}>{r.n} entr{r.n === 1 ? 'y' : 'ies'}</span>
          <span style={{ color: T.white, fontWeight: 800 }}>{signed(r.net)}</span>
          <span style={{ color: T.muted, minWidth: 54, textAlign: 'right' }}>
            {pct(r.staked ? r.net / r.staked : null)}</span>
        </div>
      ))}
    </div>
  )
}

function Seg({ options, value, onChange, label }) {
  return (
    <div role="group" aria-label={label} style={{
      display: 'flex', gap: 3, padding: 3, borderRadius: 999, flexShrink: 0,
      background: 'rgba(255,255,255,0.025)', border: `1px solid ${T.glassLine}` }}>
      {options.map(o => {
        const on = o.key === value
        return (
          <button key={o.key} onClick={() => onChange(o.key)} aria-pressed={on} style={{
            minHeight: 34, padding: '0 12px', borderRadius: 999, cursor: 'pointer',
            border: on ? `1px solid ${T.green}55` : '1px solid transparent',
            background: on ? `${T.green}1C` : 'transparent', color: on ? T.green : T.muted2,
            fontFamily: T.cond, fontWeight: 800, fontSize: 12.5, letterSpacing: 1,
            textTransform: 'uppercase', whiteSpace: 'nowrap',
            WebkitTapHighlightColor: 'transparent',
          }}>{o.label}</button>
        )
      })}
    </div>
  )
}

// ── ONE ENTRY ────────────────────────────────────────────────────────────────
function legMark(l) {
  switch (l.result) {
    case 'W': return { icon: 'check', label: 'W', tone: T.green }
    case 'L': return { icon: 'x', label: 'L', tone: T.red }
    case 'PUSH': return { icon: 'dash', label: 'Push', tone: T.muted }
    case 'VOID': return { icon: 'dash', label: 'Void', tone: T.muted }
    default: return { icon: 'clock', label: 'Pending', tone: T.muted2 }
  }
}

function EntryCard({ e, act, remove, startOpen = false }) {
  const [manage, setManage] = useState(startOpen)
  const [payout, setPayout] = useState('')
  const [confirmDel, setConfirmDel] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const st = statusOf(e)
  const final = FINAL.includes(e.status)
  // A member's own settlement stands until they reopen it. One the grader
  // made can be corrected in place, by marking the leg it got wrong or by
  // settling over it, because reopening it would simply grade it again.
  const manual = final && e.settled_by === 'manual'
  const pays = e.stake * e.payout_mult

  const run = async (fn) => {
    if (busy) return
    setBusy(true); setMsg('')
    try { await fn() } catch (x) {
      setMsg(x?.response?.data?.detail || 'That did not save. Try again.')
    } finally { setBusy(false) }
  }

  return (
    <Card style={{ padding: '13px 14px 10px', marginBottom: T.s2 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <StatusPill st={st} />
        <span style={{ flex: 1, minWidth: 0, color: T.white, fontFamily: T.cond, fontWeight: 800,
                       fontSize: 15, letterSpacing: 0.3, whiteSpace: 'nowrap', overflow: 'hidden',
                       textOverflow: 'ellipsis' }}>{entryTitle(e)}</span>
        <span style={{ color: T.muted2, fontSize: 11.5, flexShrink: 0 }}>{shortDate(e.played_at)}</span>
      </div>

      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 8,
                    fontVariantNumeric: 'tabular-nums' }}>
        <span style={{ color: T.muted, fontSize: 13 }}>
          {final ? <>{money(e.stake)} → <b style={{ color: T.white }}>{money(e.payout)}</b></>
            : <>{money(e.stake)} to pay <b style={{ color: T.white }}>{money(pays)}</b>
                <span style={{ color: T.muted2 }}> · {e.payout_mult}x</span></>}
        </span>
        <span style={{ flex: 1 }} />
        {final && (
          <span style={{ color: T.white, fontSize: 17, fontWeight: 800 }}>{signed(e.pnl)}</span>
        )}
      </div>

      <div style={{ marginTop: 8 }}>
        {e.legs.map((l, i) => {
          const m = legMark(l)
          return (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 0',
                                  borderTop: `1px solid ${T.glassLine}` }}>
              <span style={{ flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden',
                             textOverflow: 'ellipsis', fontSize: 13 }}>
                <b style={{ color: T.white }}>{l.player}</b>
                <span style={{ color: T.muted2 }}> · {l.prop}</span>
              </span>
              <span style={{ color: T.muted, fontSize: 12.5, fontWeight: 700, flexShrink: 0,
                             fontVariantNumeric: 'tabular-nums' }}>
                {l.side === 'OVER' ? 'O' : 'U'} {l.line}</span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, minWidth: 74,
                             justifyContent: 'flex-end', flexShrink: 0, color: m.tone,
                             fontSize: 12, fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}
                    title={l.graded_by === 'manual' ? 'Marked by you' : l.graded_by === 'auto' ? 'Graded by Baseline' : undefined}>
                <Icon name={m.icon} color={m.tone} size={12} />
                {m.label}{typeof l.actual === 'number' ? ` · ${l.actual}` : ''}
              </span>
            </div>
          )
        })}
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
        <span style={{ color: T.muted2, fontSize: 11, flex: 1 }}>
          {e.settled_by === 'manual' ? 'Settled by you'
            : e.settled_by === 'auto' ? 'Graded automatically' : ''}
        </span>
        <button onClick={() => setManage(v => !v)} aria-expanded={manage} style={ghostBtn}>
          {manage ? 'Done' : 'Manage'}</button>
      </div>

      {manage && (
        <div style={{ marginTop: 8, paddingTop: 10, borderTop: `1px solid ${T.glassLine}` }}>
          {!manual ? (
            <>
              <div style={{ ...eyebrow, fontSize: 10, marginBottom: 6 }}>Settle</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                <button disabled={busy} style={smallBtn}
                        onClick={() => run(() => act(e.id, { action: 'settle', outcome: 'won' }))}>
                  Won · {money(pays)}</button>
                <button disabled={busy} style={smallBtn}
                        onClick={() => run(() => act(e.id, { action: 'settle', outcome: 'lost' }))}>
                  Lost</button>
                <button disabled={busy} style={smallBtn}
                        onClick={() => run(() => act(e.id, { action: 'settle', outcome: 'refunded' }))}>
                  Refund</button>
              </div>
              <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
                <span style={{ position: 'relative', flex: 1 }}>
                  <span style={{ position: 'absolute', left: 11, top: '50%',
                                 transform: 'translateY(-50%)', color: T.muted2 }}>$</span>
                  <input inputMode="decimal" value={payout} placeholder="What the app paid"
                         aria-label="Payout the app paid"
                         onChange={(x) => setPayout(x.target.value.replace(/[^0-9.]/g, ''))}
                         style={{ ...field, paddingLeft: 24 }} />
                </span>
                <button disabled={busy || payout === ''} style={smallBtn}
                        onClick={() => run(() => act(e.id, { action: 'settle', outcome: 'payout',
                                                             payout: Number(payout) }))}>
                  Save payout</button>
              </div>

              <div style={{ ...eyebrow, fontSize: 10, margin: '12px 0 6px' }}>Mark a leg</div>
              {e.legs.map((l, i) => (
                <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '4px 0' }}>
                  <span style={{ flex: 1, minWidth: 0, color: T.muted, fontSize: 12.5,
                                 whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {l.player}</span>
                  {['W', 'L', 'PUSH', 'VOID'].map(r => (
                    <button key={r} disabled={busy} aria-pressed={l.result === r}
                            onClick={() => run(() => act(e.id, { action: 'leg', index: i,
                                                                 result: l.result === r ? null : r }))}
                            style={{ ...tinyBtn,
                                     ...(l.result === r ? { color: T.white, borderColor: T.glassLineHi,
                                                            background: 'rgba(255,255,255,0.10)' } : null) }}>
                      {r === 'PUSH' ? 'Push' : r === 'VOID' ? 'Void' : r}</button>
                  ))}
                </div>
              ))}
              <div style={{ color: T.muted2, fontSize: 11, lineHeight: 1.45, marginTop: 4 }}>
                Tennis and NBA legs grade themselves, and so do NFL plays posted to
                Discord. Mark any other leg once its game is over.
              </div>
            </>
          ) : (
            <button disabled={busy} style={smallBtn}
                    onClick={() => run(() => act(e.id, { action: 'reopen' }))}>
              Reopen</button>
          )}

          <div style={{ marginTop: 12 }}>
            {confirmDel ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ color: T.muted, fontSize: 12.5 }}>Delete this entry for good?</span>
                <button disabled={busy} onClick={() => run(() => remove(e.id))}
                        style={{ ...smallBtn, color: T.red, borderColor: `${T.red}66` }}>Delete</button>
                <button onClick={() => setConfirmDel(false)} style={ghostBtn}>Keep</button>
              </div>
            ) : (
              <button onClick={() => setConfirmDel(true)} style={{ ...ghostBtn, color: T.muted2 }}>
                Delete entry</button>
            )}
          </div>
          {msg && <div style={{ color: T.red, fontSize: 12.5, marginTop: 8 }}>{msg}</div>}
        </div>
      )}
    </Card>
  )
}

function HowItWorks() {
  return (
    <div style={{ color: T.muted2, fontSize: 11.5, lineHeight: 1.55, textAlign: 'center',
                  padding: '18px 12px 4px', maxWidth: 560, margin: '0 auto' }}>
      Private to your account. Legs grade at your line and side from Baseline's results:
      tennis and NBA lines the model priced, and NFL plays posted to Discord. A lost leg
      settles a Power entry; every leg won pays your multiplier. Anything the books pay
      from a table (a push, a void, a flex that missed) waits for you to enter the payout.
    </div>
  )
}
