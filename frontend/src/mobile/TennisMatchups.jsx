import { useEffect, useState } from 'react'
import { T } from './theme'
import { Spinner, Empty, GlassTabs } from './bits'
import { fetchTennisMatchups } from '../utils/api'

// ── TENNIS MATCHUPS (operator, 2026-11-03) ───────────────────────────────────
// "if its discord it has to use an embed but id like this to appear on the
// website as well" / "fantasy score could be used too since it uses multiple
// props". The same top-3 best and worst matchups the bot builds from the
// board it scans (discord-bot/matchups.py), read from /api/tennis/matchups.
//
// A MATCHUP GRADE, NOT A PICK: how soft tonight's opponent (and court) is for
// the player's stat, against every other line of that prop on the board. The
// line and the player's last five on the surface sit beside it as context.
const PROPS = [
  { key: 'Break Points Won', label: 'BP Won' },
  { key: 'Aces', label: 'Aces' },
  { key: 'Total Games', label: 'Games' },
  { key: 'Fantasy Score', label: 'Fantasy' },
]
const LIME = '#B6E34A'
const ORANGE = '#FF8A2A'
// Soft -> tough: green, lime, amber, orange, red.
const tone = (p) => (p >= 0.8 ? T.green : p >= 0.6 ? LIME : p >= 0.4 ? T.amber : p >= 0.2 ? ORANGE : T.red)
const gradeTone = (g) => ({ A: T.green, B: LIME, C: T.amber, D: ORANGE }[String(g || '')[0]] || T.red)
const HEAD = { fontFamily: T.cond, fontWeight: 800, fontSize: 12, letterSpacing: 1.4,
               textTransform: 'uppercase' }

// FanDuel's American price, signed.
const am = (v) => (typeof v === 'number' ? (v > 0 ? `+${Math.round(v)}` : `${Math.round(v)}`) : '—')

function cardLabel(card) {
  const [y, m, d] = String(card || '').split('-').map(Number)
  return y ? `${m}/${d}` : ''
}

// Green = that game went the lean's way (operator 2026-11-03: "the ranking
// should reflect the lean based on bot projection").
function L5({ row }) {
  const vals = row.l5 || []
  if (!vals.length) return <span style={{ color: T.muted2 }}>L5 —</span>
  const over = row.lean === 'OVER'
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <span style={{ color: T.muted2, fontFamily: T.cond, fontWeight: 700, letterSpacing: 0.8 }}>L5</span>
      <span style={{ display: 'inline-flex', gap: 3 }}>
        {vals.map((v, i) => (
          <span key={i} title={String(v)} style={{
            width: 9, height: 9, borderRadius: 2,
            background: v === row.line ? T.muted2 : ((v > row.line) === over ? T.green : T.red) }} />
        ))}
      </span>
      <span style={{ color: T.muted }}>
        {row.l5_lean_hit ?? row.l5_hit}/{vals.length} {String(row.lean || '').toLowerCase()}
      </span>
      {typeof row.l5_avg === 'number' ? (
        <span style={{ color: T.muted2 }}>· avg {row.l5_avg}</span>
      ) : null}
    </span>
  )
}

function Row({ row }) {
  const g = row.grade || '—'
  const gt = gradeTone(g)
  const where = [row.tournament, row.surface].filter(Boolean).join(' · ')
  return (
    <div style={{ display: 'flex', gap: 12, padding: '12px 12px', borderRadius: T.r2,
                  background: 'rgba(255,255,255,0.025)', border: `1px solid ${T.glassLine}` }}>
      <div style={{ width: 44, minWidth: 44, height: 44, borderRadius: 10, display: 'flex',
                    alignItems: 'center', justifyContent: 'center', background: `${gt}22`,
                    border: `1px solid ${gt}66`, color: gt, fontFamily: T.cond,
                    fontWeight: 800, fontSize: 19 }}>{g}</div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
          <div style={{ flex: 1, minWidth: 0, fontWeight: 700, color: T.white, fontSize: 15,
                        whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {row.player}
          </div>
          <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 15, whiteSpace: 'nowrap',
                        color: row.lean === 'OVER' ? T.green : T.red,
                        padding: '2px 10px', borderRadius: 8, background: 'rgba(255,255,255,0.05)',
                        border: `1px solid ${T.glassLine}` }}>
            {row.lean === 'OVER' ? 'O' : 'U'} {row.line}
          </div>
        </div>
        <div style={{ fontSize: 12, color: T.muted2, marginTop: 2, whiteSpace: 'nowrap',
                      overflow: 'hidden', textOverflow: 'ellipsis' }}>
          vs {row.opponent}{typeof row.projection === 'number' ? ` · proj ${row.projection}` : ''}
          {where ? ` · ${where}` : ''}
        </div>
        <div style={{ fontSize: 12, marginTop: 7 }}><L5 row={row} /></div>
        {row.fd && row.fd.line != null ? (
          <div style={{ fontSize: 12, marginTop: 6, color: T.muted }}>
            <span style={{ color: T.blue, fontWeight: 800, fontFamily: T.cond, letterSpacing: 0.6 }}>FD</span>
            {' '}{row.fd.line}
            <span style={{ color: T.muted2 }}> · O </span>{am(row.fd.over)}
            {row.fd.one_sided ? null : (<><span style={{ color: T.muted2 }}> / U </span>{am(row.fd.under)}</>)}
          </div>
        ) : null}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
          {(row.metrics || []).map((m) => (
            <span key={m.label} style={{ display: 'inline-flex', alignItems: 'center', gap: 6,
                                         padding: '3px 8px', borderRadius: 7, fontSize: 11.5,
                                         background: `${tone(m.pct)}18`,
                                         border: `1px solid ${tone(m.pct)}55` }}>
              <span style={{ color: T.muted }}>{m.label}</span>
              <span style={{ color: tone(m.pct), fontWeight: 800 }}>{m.display}</span>
            </span>
          ))}
        </div>
      </div>
    </div>
  )
}

function Section({ title, color, rows }) {
  return (
    <div style={{ marginTop: T.s5 }}>
      <div style={{ ...HEAD, marginBottom: 8 }}>
        <span style={{ color }}>{title}</span>
        <span style={{ color: T.white }}> matchups</span>
      </div>
      <div style={{ display: 'grid', gap: 8 }}>
        {rows.length ? rows.map((r) => <Row key={`${r.player}|${r.line}`} row={r} />)
                     : <div style={{ color: T.muted2, fontSize: 13 }}>Not enough lines tonight.</div>}
      </div>
    </div>
  )
}

export default function TennisMatchups() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(false)
  const [prop, setProp] = useState(PROPS[0].key)

  useEffect(() => {
    const ctl = new AbortController()
    fetchTennisMatchups(ctl.signal)
      .then((d) => setData(d || {}))
      .catch((e) => { if (e?.name !== 'CanceledError' && e?.name !== 'AbortError') setError(true) })
    return () => ctl.abort()
  }, [])

  if (!data && !error) {
    return <div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}><Spinner size={28} /></div>
  }
  const props = data?.props || {}
  const available = PROPS.filter((p) => props[p.key]?.best?.length)
  if (error || !available.length) {
    return <Empty title="Matchups go up with the tennis board"
                  hint="They're built from the board the bot scans before it posts." />
  }
  const key = props[prop]?.best?.length ? prop : available[0].key
  const cur = props[key]
  return (
    <div style={{ paddingBottom: 8 }}>
      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between',
                    margin: `${T.s3}px 0 ${T.s3}px` }}>
        <div style={{ ...HEAD, fontSize: 13, color: T.muted2 }}>
          Top 3 best &amp; worst {cardLabel(data.card) ? `· ${cardLabel(data.card)}` : 'tonight'}
        </div>
        <div style={{ fontSize: 11.5, color: T.muted2 }}>{cur?.n ? `${cur.n} lines graded` : ''}</div>
      </div>
      <GlassTabs value={key} onChange={setProp} style={{ marginBottom: 0 }}
                 options={available.map((p) => ({ key: p.key, label: p.label }))} />
      <Section title="Best" color={T.green} rows={cur?.best || []} />
      <Section title="Worst" color={T.red} rows={cur?.worst || []} />
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: T.s5,
                    fontSize: 11.5, color: T.muted2 }}>
        <span>Backs the lean</span>
        {[T.green, LIME, T.amber, ORANGE, T.red].map((c) => (
          <span key={c} style={{ width: 18, height: 6, borderRadius: 3, background: c }} />
        ))}
        <span>Against it</span>
      </div>
      <div style={{ fontSize: 11.5, color: T.muted2, marginTop: 6, lineHeight: 1.45 }}>
        Grade = how strongly the matchup backs our projection's lean, against the same tour's
        lines tonight.
      </div>
    </div>
  )
}
