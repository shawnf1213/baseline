import { useId } from 'react'
import { T, G, grad } from './theme'
import { sideTone } from './bits'
import PlayerPhoto from './PlayerPhoto'

// ── THE PROJECTION CARD (the iOS app's 1.3 card, on the website) ─────────────
// Operator, 2026-11-21: "projection pages, etc still look very plain and
// clumped together, if someone wanted to take a screenshot of the full
// projection it would take about 2-3 screenshots"; then, of the website,
// 2026-11-22: "the website still looks the same". So the top of every prop
// page and projection is one card holding the whole read:
//   - who and when;
//   - our number against the line, with the edge and the confidence;
//   - the hit rates over each window;
//   - the last ten games as bars against the line;
//   - each side's key numbers (tennis) and the facts that frame it.
// It fits on one phone screen and screenshots as one image, with the mark in
// its corner. The sections under it are the detail behind each part. Same
// layout and data as mobile/src/components/ProjectionCard.tsx.
//
// NOTHING HERE DECIDES ANYTHING: every value is the caller's.

const one = (x) => (typeof x === 'number' && Number.isFinite(x) ? x.toFixed(1) : '—')
const signed = (x) => (typeof x === 'number' && Number.isFinite(x) ? `${x > 0 ? '+' : ''}${x.toFixed(1)}` : '—')
export const rateTone = (pct) => (pct == null ? T.white : pct >= 60 ? T.green : pct <= 40 ? T.red : T.white)
const TIER = (c) => (c == null ? 'conf.' : c >= 80 ? 'elite' : c >= 72 ? 'strong' : c >= 65 ? 'lean' : 'conf.')

const cap = { fontFamily: T.cond, fontWeight: 700, fontSize: 10, letterSpacing: 1.2, textTransform: 'uppercase',
              color: T.muted2 }

export default function ProjectionCard({
  sport = 'tennis', player, sub, propLabel, proj, line, lineLabel = 'Line', lean, conf, pOver = null,
  wins = [], avg = null, games = [], gamesWord = 'games', keyStats = null, facts = [],
  onProject = null, slip = null, style,
}) {
  const st = sideTone(lean)
  const has = typeof proj === 'number'
  const colors = has && st.side ? st.grad : G.brand
  const tone = has && st.side ? st.tone : T.cyan
  const edge = has && typeof line === 'number' ? proj - line : null
  const last = games.slice(-10)
  const over = typeof line === 'number' && last.length ? last.filter(g => g.value > line).length : null
  const cells = [...wins.map(w => ({ k: w.label, v: w.rate ? `${w.rate.pct}%` : '—', tone: w.rate ? rateTone(w.rate.pct) : T.muted2,
                                      sub: w.rate ? `${w.rate.o}/${w.rate.n}` : ' ' })),
                 ...(avg ? [{ k: avg.label, v: one(avg.value), tone: T.white, sub: 'average' }] : [])]
  return (
    <div style={{ padding: 1.5, borderRadius: 24, background: grad(colors), marginBottom: T.s2,
                  boxShadow: '0 12px 36px rgba(0,0,0,0.55)', ...style }}>
      <div style={{ borderRadius: 22.5, overflow: 'hidden',
                    background: `linear-gradient(135deg, ${colors[0]}26 0%, ${colors[colors.length - 1]}08 45%, transparent 100%), ${T.card}` }}>
        {/* WHO AND WHEN */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '14px 16px 0' }}>
          <div style={{ borderRadius: '50%', padding: 2, background: tone, flexShrink: 0 }}>
            <PlayerPhoto name={player} size={48} ring={false} sport={sport} />
          </div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 24, lineHeight: 1.05, color: T.white,
                          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{player}</div>
            {sub ? <div style={{ color: T.muted, fontSize: 12.5, marginTop: 3, lineHeight: 1.35 }}>{sub}</div> : null}
          </div>
          {st.side && has ? (
            <span style={{ flexShrink: 0, borderRadius: 9, padding: '5px 11px', background: grad(st.grad),
                           fontFamily: T.cond, fontWeight: 800, fontSize: 14, letterSpacing: 1.2, color: '#04120a' }}>
              {st.side}
            </span>
          ) : null}
          {slip ? <span onClick={e => e.stopPropagation()} style={{ flexShrink: 0 }}>{slip}</span> : null}
        </div>

        {/* THE NUMBER AGAINST THE LINE */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '12px 16px 0' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 12.5, letterSpacing: 1.6, textTransform: 'uppercase',
                          color: T.cyan, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{propLabel}</div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 16, marginTop: 1 }}>
              <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 58, lineHeight: 1, color: T.white,
                             letterSpacing: -1, fontVariantNumeric: 'tabular-nums',
                             textShadow: has && st.side ? `0 0 22px ${st.tone}99` : 'none' }}>{one(proj)}</span>
              <span style={{ display: 'grid', gap: 6 }}>
                <span style={{ display: 'flex', alignItems: 'baseline', gap: 6 }}>
                  <span style={cap}>{lineLabel}</span>
                  <b style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 20, color: T.white,
                              fontVariantNumeric: 'tabular-nums' }}>{typeof line === 'number' ? line : '—'}</b>
                </span>
                <span style={{ display: 'flex', alignItems: 'baseline', gap: 6 }}>
                  <span style={cap}>Edge</span>
                  <b style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 20, color: edge == null ? T.muted : st.tone,
                              fontVariantNumeric: 'tabular-nums' }}>{signed(edge)}</b>
                </span>
              </span>
            </div>
            <div style={{ color: T.muted2, fontSize: 11, marginTop: 2 }}>Baseline projection</div>
          </div>
          <GradientRing value={conf} colors={has && st.side ? st.grad : G.violet} size={88}>
            <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 28, lineHeight: 1, color: T.white }}>
              {typeof conf === 'number' ? Math.round(conf) : '—'}</span>
            <span style={{ ...cap, fontSize: 9, color: T.muted, marginTop: 2 }}>{TIER(conf)}</span>
            {pOver != null ? <span style={{ ...cap, fontSize: 8.5, letterSpacing: 0.4, marginTop: 1 }}>P(over) {Math.round(pOver * 100)}%</span> : null}
          </GradientRing>
        </div>

        {/* THE HIT RATES AND THE LAST TEN */}
        <div style={{ margin: '12px 10px 0', padding: 10, borderRadius: 14, background: 'rgba(4,6,11,0.55)',
                      border: `1px solid ${T.glassLine}` }}>
          {cells.length ? (
            <div style={{ display: 'grid', gridTemplateColumns: `repeat(${cells.length}, minmax(0, 1fr))` }}>
              {cells.map(c => (
                <div key={c.k} style={{ textAlign: 'center', minWidth: 0 }}>
                  <div style={{ ...cap, fontSize: 9.5, letterSpacing: 0.9, whiteSpace: 'nowrap', overflow: 'hidden',
                                textOverflow: 'ellipsis' }}>{c.k}</div>
                  <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 21, lineHeight: 1.1, color: c.tone,
                                fontVariantNumeric: 'tabular-nums' }}>{c.v}</div>
                  <div style={{ color: T.muted2, fontSize: 10 }}>{c.sub}</div>
                </div>
              ))}
            </div>
          ) : null}
          {last.length ? (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginTop: 10 }}>
                <span style={cap}>Last {last.length} {gamesWord}</span>
                {over != null ? (
                  <span style={{ color: T.muted, fontSize: 11.5 }}>
                    <b style={{ color: rateTone((over / last.length) * 100) }}>{over}/{last.length}</b> over {line}
                  </span>
                ) : null}
              </div>
              <MiniBars games={last} line={line} proj={proj} projTone={tone} />
            </>
          ) : null}
        </div>

        {/* EACH SIDE'S KEY NUMBERS (tennis): two lists, one per player, each in
            that player's colour — not a duel, so the values never meet in the
            middle as if they were one stat. */}
        {keyStats && (keyStats.left.rows.length || keyStats.right.rows.length) ? (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, margin: '10px 16px 0' }}>
            {[keyStats.left, keyStats.right].map((side, i) => (
              <div key={i} style={{ minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 3 }}>
                  <span style={{ width: 6, height: 6, borderRadius: 3, background: i ? T.violet : T.green }} />
                  <span style={{ ...cap, fontWeight: 800, fontSize: 10.5, color: i ? T.violetHi : T.green }}>{side.name}</span>
                </div>
                {side.rows.map(r => (
                  <div key={r.label} style={{ display: 'flex', alignItems: 'baseline', gap: 6, padding: '3px 0',
                                              borderTop: `1px solid ${T.glassLine}` }}>
                    <span style={{ flex: 1, minWidth: 0, color: T.muted, fontSize: 11.5, whiteSpace: 'nowrap',
                                   overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.label}</span>
                    <b style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 15, color: r.accent ? T.cyan : T.white,
                                fontVariantNumeric: 'tabular-nums' }}>{r.text}</b>
                  </div>
                ))}
              </div>
            ))}
          </div>
        ) : null}

        {/* WHAT FRAMES IT */}
        {facts.length ? (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, margin: '10px 16px 0' }}>
            {facts.map(f => (
              <span key={f.k} style={{ display: 'inline-flex', alignItems: 'baseline', gap: 5, padding: '5px 10px',
                                       borderRadius: 999, background: 'rgba(139,92,246,0.10)',
                                       border: '1px solid rgba(139,92,246,0.30)' }}>
                <span style={{ ...cap, fontSize: 9.5, letterSpacing: 0.9, color: T.violetHi }}>{f.k}</span>
                <b style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 13.5, color: f.tone || T.white,
                            fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>{f.v}</b>
              </span>
            ))}
          </div>
        ) : null}

        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 16px 12px' }}>
          {onProject ? (
            <button onClick={onProject} style={{
              flex: 1, minHeight: 40, borderRadius: 10, cursor: 'pointer', fontFamily: T.font, fontWeight: 700,
              fontSize: 13.5, color: T.green, border: `1px solid ${T.green}55`,
              background: `linear-gradient(135deg, ${T.green}2A, ${T.cyan}14)`,
            }}>Full projection →</button>
          ) : <span style={{ flex: 1 }} />}
          <span style={{ fontFamily: T.cond, fontWeight: 900, fontSize: 11.5, letterSpacing: 2.4,
                         color: 'rgba(255,255,255,0.55)' }}>BASE<span style={{ color: T.green }}>LINE</span></span>
        </div>
      </div>
    </div>
  )
}

// ── THE CONFIDENCE RING, IN THE LEAN'S GRADIENT ─────────────────────────────
export function GradientRing({ value, colors, size = 88, stroke = 7, children }) {
  const id = `gr${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const pct = typeof value === 'number' ? Math.max(0, Math.min(100, value)) / 100 : 0
  const mid = size / 2
  return (
    <div style={{ position: 'relative', width: size, height: size, flexShrink: 0 }}>
      <svg width={size} height={size} style={{ position: 'absolute', inset: 0 }}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor={colors[0]} />
            <stop offset="1" stopColor={colors[colors.length - 1]} />
          </linearGradient>
        </defs>
        <circle cx={mid} cy={mid} r={r} fill="none" stroke="rgba(150,170,255,0.12)" strokeWidth={stroke} />
        {pct > 0 ? (
          <circle cx={mid} cy={mid} r={r} fill="none" stroke={`url(#${id})`} strokeWidth={stroke}
                  strokeDasharray={`${c * pct} ${c}`} strokeLinecap="round"
                  transform={`rotate(-90 ${mid} ${mid})`} />
        ) : null}
      </svg>
      <div style={{ position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', alignItems: 'center',
                    justifyContent: 'center' }}>{children}</div>
    </div>
  )
}

// ── THE LAST TEN, AS BARS AGAINST THE LINE ──────────────────────────────────
// Over the line in the OVER gradient, under it in the UNDER one, level grey;
// the book's line solid white and ours dashed in the lean's colour.
const MB_H = 74
const MB_TOP = 13
export function MiniBars({ games, line, proj, projTone }) {
  const top = Math.max(1, ...games.map(g => g.value), typeof line === 'number' ? line : 0,
                       typeof proj === 'number' ? proj : 0) * 1.12
  const h = (v) => (Math.max(0, v) / top) * (MB_H - MB_TOP - 2)
  return (
    <div style={{ position: 'relative', height: MB_H, marginTop: 6 }}>
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'flex-end' }}>
        {games.map((g, i) => {
          const over = typeof line === 'number' && g.value > line
          const under = typeof line === 'number' && g.value < line
          const bg = over ? `linear-gradient(180deg, ${G.over[1]}, ${G.over[0]}C0)`
            : under ? `linear-gradient(180deg, ${G.under[1]}, ${G.under[0]}C0)` : T.muted2
          return (
            <div key={i} style={{ flex: 1, minWidth: 0, height: '100%', display: 'flex', flexDirection: 'column',
                                  alignItems: 'center', justifyContent: 'flex-end' }}>
              <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 10, lineHeight: 1, color: T.muted,
                             marginBottom: 3 }}>{Number.isInteger(g.value) ? g.value : g.value.toFixed(1)}</span>
              <div style={{ width: '66%', maxWidth: 26, height: Math.max(2, h(g.value)) + 2, borderRadius: 4, background: bg }} />
            </div>
          )
        })}
      </div>
      {typeof line === 'number' ? (
        <div style={{ position: 'absolute', left: 0, right: 0, bottom: h(line) + 1, height: 1.6, background: '#fff',
                      boxShadow: '0 0 0 1.2px rgba(0,0,0,0.7)' }} />
      ) : null}
      {typeof proj === 'number' ? (
        <div style={{ position: 'absolute', left: 0, right: 0, bottom: h(proj) + 1, borderTop: `2px dashed ${projTone}` }} />
      ) : null}
    </div>
  )
}
