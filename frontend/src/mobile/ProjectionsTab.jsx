import { useState, useMemo, useEffect } from 'react'
import { motion } from 'framer-motion'
import { T, G, grad, useIsWide, FLAT_PANEL as flatPanel } from './theme'
import ProjectionCard from './ProjectionCard'
import { Card, Chip, Spinner, Empty, SectionLabel,
         GlassTabs } from './bits'
import PlayerPhoto from './PlayerPhoto'
import { Reveal, Num, GrowBar, Ring } from './motion'
import { TeamMark } from './nflviz'
import { usePlayerSearch } from '../hooks/usePlayerSearch'
import { PROP_TYPES, SURFACES, shortProp, hitStrip } from './data'
import { calcProp, fetchHistory, searchNflPlayers,
         fetchNflPropTypes, projectNfl, fetchNextMatch,
         searchNbaPlayers, fetchNbaPropTypes, projectNba,
         fetchNbaSlate, projectNbaGame, fetchNflSlate, projectNflGame } from '../utils/api'
import { useTournamentConfig } from '../utils/tournaments'
import PropPage from './PropPage'
import HitChart from './HitChart'
import { SPORT_TABS, NBA_PROP_LABEL, startLabel } from './teamdata'
import { useSlowMode, slowRemaining, slowStart, slowClear, slowFromError,
         fmtWait } from './slowmode'

// Under a Run button while slow mode holds it (operator, 2026-10-22).
function SlowNote({ left }) {
  if (!(left > 0)) return null
  return (
    <div style={{ marginTop: 8, fontFamily: T.font, fontSize: 12, color: T.muted,
                  textAlign: 'center', lineHeight: 1.4 }}>
      Slow mode: one projection every 2 minutes. Prop cards on the boards open
      without waiting.
    </div>
  )
}


// The slate names a tournament the way a broadcast does ("Guadalajara, Mexico");
// the court picker speaks COURT_CPR keys ("Guadalajara WTA"). Map one to the
// other so the picker can actually show what the match is being played at, and
// so this screen sends the same court the board sends.
// Lowercase, accent-folded, punctuation dropped, tour tags removed — the same
// normalisation the backend's resolve_court_name applies, so the two agree on
// what "the same venue" means.
const normCourt = (s) => String(s || '')
  .normalize('NFKD').replace(/[̀-ͯ]/g, '')
  .toLowerCase().replace(/\b(atp|wta)\b/g, ' ')
  .replace(/[^a-z0-9 ]/g, ' ').trim().split(/\s+/).filter(Boolean)

function resolveCourtName(tournament, cfg, tour, surface) {
  const list = cfg?.[tour]?.[surface] || []
  if (!tournament) return ''
  const exact = list.find(c => c.name === tournament)
  if (exact) return exact.name
  const city = tournament.split(',')[0].trim().toLowerCase()
  if (!city) return ''
  const hit = list.find(c => c.name.toLowerCase().startsWith(city))
  if (hit) return hit.name
  // THE CITY ANYWHERE IN THE NAME, as a whole phrase. The venue list spells
  // Beijing "China Open Beijing", so a prefix match on "beijing" found nothing,
  // the handoff sent an empty court, and the backend priced Andreeva on the
  // generic hard-court pace with none of her Beijing matches blended in —
  // 5.0 OVER on the website against 4.0 UNDER in Discord (2026-10-09).
  const cityT = normCourt(city)
  if (!cityT.length) return ''
  const phrase = list.find(c => {
    const t = normCourt(c.name)
    return t.some((_, i) => cityT.every((w, j) => t[i + j] === w))
  })
  return phrase ? phrase.name : ''
}

// ── SERVE / RETURN STAT BLOCK ────────────────────────────────────────────────
// The gap this closes: Discord's /prop card carries a per-player stat table —
// break points generated, conversion, hold and return rates, serve splits,
// archetype — and the app showed none of it. Same endpoint, same payload; the
// fields were already in the response and simply were not rendered. A projection
// you cannot interrogate is a number to take on faith, which is the opposite of
// the point.
//
// PROP-AWARE, and deliberately the SAME rows as the bot (bot.py::_prop_stats),
// so the two surfaces cannot show different evidence for the same number.
// Precision matches bot.py::_pct / _num EXACTLY — 0 decimals on percentages,
// 1 on counts. Rendering 82.4% here against Discord's 82% would be the same
// disagreement this block exists to remove, only smaller.
const pct = (v) => (typeof v === 'number' ? `${v.toFixed(0)}%` : '—')
const num = (v) => (typeof v === 'number' ? v.toFixed(1) : '—')
const hand = (h) => {
  const u = String(h || '').toUpperCase()
  return u.startsWith('L') ? 'Left-handed' : u.startsWith('R') ? 'Right-handed' : null
}
// A row: its label, the text the bot prints, and the number behind that text
// (for the bars). The text is what is read, so the precision rule above holds
// for it; the number only sizes a bar.
const P = (label, v) => ({ label, text: pct(v), raw: typeof v === 'number' ? v : null, kind: 'pct' })
const N = (label, v) => ({ label, text: num(v), raw: typeof v === 'number' ? v : null, kind: 'num' })
const X = (label, text) => ({ label, text, raw: null, kind: 'text' })
// >35% earns the marker, same threshold as the bot.
const TB = (r) => ({ ...P('Tiebreak Rate', r), specialist: typeof r === 'number' && r > 35 })

// Row sets are a LINE-FOR-LINE mirror of bot.py::_prop_stats. Not "similar" --
// identical, because the two surfaces run the same engine and must therefore
// justify a projection with the same evidence. If you change one, change both.
function statRows(prop, res, surface) {
  const ps = res.player_stats || {}
  const os = res.opponent_stats || {}
  const sfx = surface && surface !== 'All' ? ` (${surface})` : ''
  let p, o
  switch (prop) {
    case 'Aces':
      p = [N(`Aces/Match${sfx}`, ps.aces), P('1st Serve %', ps.first_serve_pct),
           P('1st Srv Won', ps.first_serve_pts_won)]
      o = [N(`Aces Conceded/Match${sfx}`, res.opponent_ace_against),
           P('Return 1st Won', os.return_first_serve_pts_won),
           N(`Own Aces/Match${sfx}`, os.aces)]
      break
    case 'Double Faults':
      p = [N('DFs/Match', ps.double_faults), P('2nd Srv Won', ps.second_serve_pts_won),
           P('1st Serve %', ps.first_serve_pct)]
      o = [P('Return 2nd Won', os.return_second_serve_pts_won),
           N('DFs/Match', os.double_faults)]
      break
    case 'Break Points Won':
      p = [N('BP Generated/Match', res.bp_generated_per_match),
           N('BP Gen (Quality-Adj)', res.bp_generated_quality_adj),
           P('BP Conversion', res.bp_blended_conv_pct ?? ps.bp_converted),
           P('Service Games Won', ps.service_games_won_pct),
           P('Return Games Won', ps.return_games_won_pct)]
      o = [N('BP Faced/Match', res.bp_blended_opp_faced),
           P('Service Games Won', os.service_games_won_pct),
           P('Hold Rate', res.opp_hold_rate_pct),
           X('Server Quality', res.opp_server_quality_tier || res.opp_serve_tier || '—'),
           P('1st Srv Won', os.first_serve_pts_won),
           P('2nd Srv Won', os.second_serve_pts_won)]
      break
    case 'Break Points Saved':
      // Drivers of (games broken) x (save rate). Serve-point splits and win rate
      // are deliberately absent here, exactly as in the bot.
      p = [P('Service Games Won', ps.service_games_won_pct),
           P('Hold vs This Opp', res.bps_effective_hold),
           P('BP Saved', res.bps_save_rate ?? ps.bp_saved),
           N('BP Faced/Match', ps.bp_faced_count),
           N('Proj. BP Faced', res.bps_faced_proj)]
      o = [P('Return Games Won', os.return_games_won_pct),
           N('BP Created/Match', os.return_bp_opportunities),
           P('BP Conversion', os.bp_converted),
           P('Service Games Won', os.service_games_won_pct)]
      break
    case 'Player Total Games Won':
      p = [P('Hold Rate', res.player_hold_rate),
           P('Break Rate vs Opp', res.player_break_rate)]
      o = [P('Hold Rate', res.opp_hold_rate_g), P('Win Rate', os.win_rate)]
      break
    case 'Fantasy Score':
      // FANTASY SCORE IS A COMPOSITE, so it has to show what composes it. It
      // used to fall through to the generic serve rows below, which told a
      // reader nothing about where the number came from — while the BOT has
      // always printed "Projected · N aces · N double faults · N sets" on its
      // card. Same engine, same payload, two different amounts of evidence.
      //
      // fs_ace_proj and fs_df_proj are the per-match projections the score is
      // literally built from (each ace and double fault moves FS by ±0.5), and
      // they were already in the response — just never rendered here. The
      // per-match rates sit underneath them so the projection can be read
      // against the player's own baseline rather than taken on faith.
      //
      // The layout differs from the bot's (a table here, a drivers line there)
      // but the EVIDENCE is now the same, which is what the mirror is for.
      p = [N('Proj. Aces', res.fs_ace_proj),
           N('Proj. Double Faults', res.fs_df_proj),
           N(`Aces/Match${sfx}`, ps.aces),
           N('DFs/Match', ps.double_faults),
           P('1st Serve %', ps.first_serve_pct),
           P('1st Srv Won', ps.first_serve_pts_won),
           P('2nd Srv Won', ps.second_serve_pts_won),
           P('Win Rate', ps.win_rate)]
      o = [N(`Aces Conceded/Match${sfx}`, res.opponent_ace_against),
           N('DFs/Match', os.double_faults),
           P('Return 1st Won', os.return_first_serve_pts_won),
           P('Return 2nd Won', os.return_second_serve_pts_won),
           P('1st Srv Won', os.first_serve_pts_won),
           P('2nd Srv Won', os.second_serve_pts_won),
           P('Win Rate', os.win_rate)]
      break
    default:   // Total Games
      p = [P('1st Srv Won', ps.first_serve_pts_won),
           P('2nd Srv Won', ps.second_serve_pts_won), P('Win Rate', ps.win_rate)]
      o = [P('1st Srv Won', os.first_serve_pts_won),
           P('2nd Srv Won', os.second_serve_pts_won), P('Win Rate', os.win_rate)]
  }
  // Tiebreak rate is suppressed for Break Points Saved: reaching 6-6 is a
  // match-length signal, not a serve-pressure one.
  if (prop !== 'Break Points Saved') {
    if (res.player_tiebreak_rate != null) p.push(TB(res.player_tiebreak_rate))
    if (res.opponent_tiebreak_rate != null) o.push(TB(res.opponent_tiebreak_rate))
  }
  return [p, o]
}

// ── THE EVIDENCE, MADE TO COMPARE (2026-10-23) ──────────────────────────────
// Operator: "can we increase the appeal from these sections". WHAT they show
// is unchanged — the rows, their order and their precision still mirror the
// bot, and the match context is still readings only. HOW they read changed:
//   • a stat both players carry is ONE head-to-head row — the two values facing
//     each other over a pair of bars, the better side lit where "better" is
//     unambiguous (BETTER below); everything else is drawn, never judged;
//   • a stat only one side carries is a tile under that player, with the
//     projections in green;
//   • style, archetype and hand are chips under the name;
//   • each win probability is one split bar.
// Unlisted labels (tiebreak rate, the whole workload card) stay neutral.
const BETTER = { '1st Srv Won': 1, '2nd Srv Won': 1, 'Win Rate': 1, 'Service Games Won': 1,
                 'Return Games Won': 1, 'Hold Rate': 1, '1st Serve %': 1, 'Return 1st Won': 1,
                 'Return 2nd Won': 1, 'BP Conversion': 1, 'DFs/Match': -1 }

const capLabel = { fontFamily: T.cond, fontWeight: 700, fontSize: 10.5, letterSpacing: 1.1,
                   textTransform: 'uppercase', color: T.muted2 }
const bigNum = { fontFamily: T.cond, fontWeight: 800, lineHeight: 1, fontVariantNumeric: 'tabular-nums' }
// The better side's bar in the OVER sweep (the app's 1.3 colourway).
const LIT = grad(G.over, 90), DIM = 'rgba(150,170,255,0.16)', EVEN = 'rgba(255,255,255,0.42)'

// Each section in its own colour (1.3): the model's green-cyan by default,
// violet for the market and ratings, gold for the schedule, sky for the
// conditions — a lit hairline across the top and a lit mark before the title.
function EvidenceCard({ title, children, footer, accent = G.over }) {
  return (
    <Card style={{ padding: 16, marginBottom: 10, background: T.card, boxShadow: 'none',
                   position: 'relative', overflow: 'hidden' }}>
      <div aria-hidden style={{ position: 'absolute', left: 0, right: 0, top: 0, height: 2,
                                background: `linear-gradient(90deg, transparent, ${accent[0]}AA, ${accent[accent.length - 1]}AA, transparent)` }} />
      <div style={{ ...capLabel, fontWeight: 800, fontSize: 12, letterSpacing: 1.4, color: T.white,
                    display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
        <span style={{ width: 3, height: 13, borderRadius: 2, background: grad(accent, 180) }} />
        {title}
      </div>
      {children}
      {footer && <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 12 }}>{footer}</div>}
    </Card>
  )
}

function Tag({ children, lit }) {
  return (
    <span style={{ fontSize: 10.5, fontWeight: 600, padding: '3px 8px', borderRadius: 999,
                   whiteSpace: 'nowrap', lineHeight: 1.3,
                   color: lit ? T.green : T.muted,
                   background: lit ? 'rgba(0,230,118,0.08)' : 'rgba(255,255,255,0.04)',
                   border: `1px solid ${lit ? 'rgba(0,230,118,0.35)' : T.glassLine}` }}>{children}</span>
  )
}

// The two players across the top of a card: faces, names, and their chips.
function Matchup({ playerName, opponentName, pTags = [], oTags = [] }) {
  const wide = useIsWide()
  const side = (name, tags, right) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0,
                  flexDirection: right ? 'row-reverse' : 'row' }}>
      <PlayerPhoto name={name} size={wide ? 40 : 34} sport="tennis" />
      <div style={{ minWidth: 0, textAlign: right ? 'right' : 'left' }}>
        <div style={{ fontWeight: 800, fontSize: wide ? 15 : 13.5, color: T.white, lineHeight: 1.15,
                      overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{name}</div>
        {/* ONE LINE OF TEXT (1.3): three chips stacked three rows deep under
            each name were most of the card's height on a phone. */}
        {tags.length ? (
          <div style={{ color: T.muted, fontSize: 11, fontWeight: 500, lineHeight: 1.35, marginTop: 4 }}>
            {tags.join(' · ')}
          </div>
        ) : null}
      </div>
    </div>
  )
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'center',
                  gap: 10, marginBottom: 14 }}>
      {side(playerName, pTags, false)}
      <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11, letterSpacing: 1, color: T.muted2,
                     width: 30, height: 30, borderRadius: 15, display: 'flex', alignItems: 'center',
                     justifyContent: 'center', border: `1px solid ${T.glassLine}`,
                     background: 'rgba(255,255,255,0.03)' }}>VS</span>
      {side(opponentName, oTags, true)}
    </div>
  )
}

// One stat, both players: values facing each other, a bar each from the middle.
// Percentages draw against 100; counts against the larger of the two.
function DuelRow({ label, a, b, dir = 0, delay = 0 }) {
  const av = typeof a?.raw === 'number' ? a.raw : null
  const bv = typeof b?.raw === 'number' ? b.raw : null
  const kind = a?.kind || b?.kind
  const max = Math.max(av ?? 0, bv ?? 0)
  const size = (v) => (v == null ? 0 : kind === 'pct' ? v : max > 0 ? (v / max) * 100 : 0)
  const win = dir && av != null && bv != null && av !== bv ? ((av - bv) * dir > 0 ? 'a' : 'b') : null
  const tone = (s) => (win === s ? LIT : win ? DIM : EVEN)
  const val = (r, s, right) => (
    <div style={{ textAlign: right ? 'right' : 'left', minWidth: 0 }}>
      <span style={{ ...bigNum, fontSize: 20, color: win === s ? T.green : win ? T.muted : T.white }}>
        {r?.text ?? '—'}</span>
      {r?.specialist ? (
        <div style={{ ...capLabel, fontSize: 9, color: T.amber, marginTop: 3 }}>{'\u{1F3AF} Specialist'}</div>
      ) : null}
      {r?.sub ? <div style={{ ...capLabel, fontSize: 9.5, marginTop: 3 }}>{r.sub}</div> : null}
    </div>
  )
  return (
    <div style={{ padding: '10px 0 11px', borderTop: `1px solid ${T.glassLine}` }}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'center', gap: 10 }}>
        {val(a, 'a', false)}
        <div style={{ ...capLabel, textAlign: 'center', whiteSpace: 'nowrap' }}>{label}</div>
        {val(b, 'b', true)}
      </div>
      {(av != null || bv != null) && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 4, marginTop: 8 }}>
          <div style={{ transform: 'scaleX(-1)' }}>
            <GrowBar pct={size(av)} tone={tone('a')} height={5} delay={delay} />
          </div>
          <GrowBar pct={size(bv)} tone={tone('b')} height={5} delay={delay} />
        </div>
      )}
    </div>
  )
}

function MiniTile({ r, accent }) {
  return (
    <div style={{ padding: '10px 12px 11px', borderRadius: 12, minWidth: 0,
                  background: accent ? 'rgba(0,230,118,0.07)' : 'rgba(255,255,255,0.03)',
                  border: `1px solid ${accent ? 'rgba(0,230,118,0.32)' : T.glassLine}` }}>
      <div style={{ ...capLabel, fontSize: 9.5, lineHeight: 1.25 }}>{r.label}</div>
      <div style={{ ...bigNum, fontSize: 22, marginTop: 5, color: accent ? T.green : T.white,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.text}</div>
    </div>
  )
}

// ANCHORED TO ITS PLAYER'S SIDE. The opponent's tiles filled from the left of
// the right-hand half, so three of them sat mid-card while the name they belong
// to sat at the far right (operator, 2026-10-23: "yulias stats arent' appearing
// under her name"). Flex, not an auto-fill grid, so a short row can hug the edge.
// STACKED on a phone: each player's column is one tile wide there, so the tiles
// fill it rather than leaving a gap beside a 132px tile.
// 1.3: each column a compact list — label, value — under the player's name in
// that player's colour (green, violet), instead of a stack of tiles a screen
// tall on a phone.
function SideTiles({ name, rows, right }) {
  if (!rows.length) return <div />
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ ...capLabel, fontWeight: 800, color: right ? T.violetHi : T.green, marginBottom: 5,
                    overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{name}</div>
      {rows.map(r => (
        <div key={r.label} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '5px 0',
                                    borderTop: `1px solid ${T.glassLine}` }}>
          <span style={{ flex: 1, minWidth: 0, color: T.muted, fontSize: 12, lineHeight: 1.3 }}>{r.label}</span>
          <b style={{ ...bigNum, fontSize: 17, color: /^Proj\./.test(r.label) ? T.cyan : T.white }}>{r.text}</b>
        </div>
      ))}
    </div>
  )
}

function StatBlock({ prop, res, surface, playerName, opponentName }) {
  const wide = useIsWide()
  const [pRows, oRows] = statRows(prop, res, surface)
  const oBy = new Map(oRows.map(r => [r.label, r]))
  const pBy = new Map(pRows.map(r => [r.label, r]))
  const duels = pRows.filter(r => oBy.has(r.label))
  const pOnly = pRows.filter(r => !oBy.has(r.label))
  const oOnly = oRows.filter(r => !pBy.has(r.label))
  // The serve profile unless the archetype already starts with it ("All-Court"
  // beside "All-Court Player"), the archetype, and the hand.
  const tags = (serve, arch, hd) => [
    serve && !String(arch || '').toLowerCase().startsWith(String(serve).toLowerCase()) ? serve : '', arch, hd,
  ].filter(Boolean)
  return (
    <EvidenceCard title="Serve & return">
      <Matchup playerName={playerName} opponentName={opponentName}
               pTags={tags(res.player_serve_profile, res.player_archetype, hand(res.player_handedness))}
               oTags={tags(res.opponent_serve_profile, res.opponent_archetype, hand(res.opponent_handedness))} />
      {/* SIDE BY SIDE AT EVERY WIDTH. On a phone the two players' tiles were
          one block under the other (operator, 2026-10-29: "the formatting for
          players should be side by side and currently they're stacked"). Two
          columns now, each under its own player in the matchup above. */}
      {pOnly.length || oOnly.length ? (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)',
                      gap: wide ? 24 : 16, marginBottom: duels.length ? 14 : 0 }}>
          <SideTiles name={playerName} rows={pOnly} />
          <SideTiles name={opponentName} rows={oOnly} right />
        </div>
      ) : null}
      {/* ONE COLUMN AT EVERY WIDTH. Split into two columns on a wide screen,
          the right-hand column of rows sat under the OPPONENT's name and read
          as their numbers alone, though every row carries both players
          (operator, 2026-10-23: "this appears as if both numbers on the side
          of the line are for one player"). Left value under the left player,
          right under the right — always — with the names restated above. */}
      {duels.length ? (
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, marginBottom: 2 }}>
            <span style={{ ...capLabel, color: T.muted, maxWidth: '45%', overflow: 'hidden',
                           textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{playerName}</span>
            <span style={{ ...capLabel, color: T.muted, maxWidth: '45%', overflow: 'hidden',
                           textOverflow: 'ellipsis', whiteSpace: 'nowrap', textAlign: 'right' }}>{opponentName}</span>
          </div>
          {duels.map((r, i) => (
            <DuelRow key={r.label} label={r.label} a={r} b={oBy.get(r.label)}
                     dir={BETTER[r.label] || 0} delay={0.04 * i} />
          ))}
        </div>
      ) : null}
    </EvidenceCard>
  )
}

// ── MATCH CONTEXT: RATINGS, SCHEDULE, CONDITIONS ─────────────────────────────
// Operator, 2026-10-15: the in-depth numbers behind a match — each player's
// Elo, the market's price, each player's recent schedule, and the conditions
// at the venue — shown on this tab as stats, in the same cards and rows as
// Serve & return. The backend publishes them as `match_context` (readings
// only; src/match_context.py). Any section the request did not have is
// simply absent, and a missing value reads as a dash like every other cell.
const elo = (v) => (typeof v === 'number' ? String(Math.round(v)) : '—')
const cnt = (v) => (typeof v === 'number' ? String(v) : '—')
const days = (v) => (typeof v === 'number' ? v.toFixed(1) : '—')
const mins = (m) => {
  if (typeof m !== 'number') return '—'
  const h = Math.floor(m / 60), r = Math.round(m % 60)
  return h ? `${h}h ${String(r).padStart(2, '0')}m` : `${r}m`
}
const lastMatch = (lm) => {
  if (!lm) return '—'
  const parts = []
  if (typeof lm.minutes === 'number') parts.push(mins(lm.minutes))
  if (typeof lm.sets === 'number') parts.push(`${lm.sets} sets`)
  return parts.length ? parts.join(' · ') : '—'
}

// A win probability as one bar: the player's share from the left, the
// opponent's the rest, the favourite lit.
function SplitBar({ label, p, delay = 0 }) {
  const has = typeof p === 'number'
  const o = has ? 100 - p : null
  const favP = has && p >= o
  // The favourite in violet → blue: the market's and the ratings' numbers,
  // kept apart from the model's green (1.3).
  const lit = grad(G.violet, 90)
  return (
    <div style={{ padding: '10px 0 4px', borderTop: `1px solid ${T.glassLine}` }}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'baseline', gap: 10 }}>
        <span style={{ ...bigNum, fontSize: 25, color: !has ? T.white : favP ? T.violetHi : T.muted }}>{pct(p)}</span>
        <span style={{ ...capLabel, textAlign: 'center', whiteSpace: 'nowrap' }}>{label}</span>
        <span style={{ ...bigNum, fontSize: 25, textAlign: 'right',
                       color: !has ? T.white : favP ? T.muted : T.violetHi }}>{pct(o)}</span>
      </div>
      {has && (
        <div style={{ position: 'relative', height: 8, borderRadius: 999, marginTop: 8, overflow: 'hidden',
                      background: favP ? 'rgba(150,170,255,0.14)' : lit }}>
          <motion.div initial={{ width: '50%' }} animate={{ width: `${p}%` }}
                      transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1], delay }}
                      style={{ position: 'absolute', left: 0, top: 0, bottom: 0,
                               borderRight: `3px solid ${T.card}`,
                               background: favP ? lit : 'rgba(150,170,255,0.14)' }} />
        </div>
      )}
    </div>
  )
}

function RatingsCard({ ratings, market, playerName, opponentName }) {
  if (!ratings && !market) return null
  const p = ratings?.player || {}, o = ratings?.opponent || {}
  const sfc = ratings?.surface ? ` (${ratings.surface})` : ''
  const rank = (r) => (r.inactive ? 'inactive' : r.rank ? `#${r.rank}` : '—')
  const win = typeof p.elo === 'number' && typeof o.elo === 'number' && p.elo !== o.elo
    ? (p.elo > o.elo ? 'a' : 'b') : null
  const side = (r, s, right) => (
    <div style={{ textAlign: right ? 'right' : 'left', minWidth: 0 }}>
      <div style={{ ...bigNum, fontSize: 32, color: win && win !== s ? T.muted : T.white }}>{elo(r.elo)}</div>
      <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 7, flexWrap: 'wrap',
                    justifyContent: right ? 'flex-end' : 'flex-start' }}>
        <Tag lit={win === s}>{rank(r)}</Tag>
        <span style={{ fontSize: 10.5, color: T.muted2, whiteSpace: 'nowrap' }}>{cnt(r.matches)} rated</span>
      </div>
    </div>
  )
  return (
    <EvidenceCard title="Ratings & market" accent={G.violet}>
      <Matchup playerName={playerName} opponentName={opponentName} />
      {ratings && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'center', gap: 10,
                      padding: '12px 0', borderTop: `1px solid ${T.glassLine}` }}>
          {side(p, 'a', false)}
          <div style={{ ...capLabel, textAlign: 'center', whiteSpace: 'nowrap' }}>{`Elo${sfc}`}</div>
          {side(o, 'b', true)}
        </div>
      )}
      {ratings && <SplitBar label="Elo win prob" p={ratings.elo_win_prob} />}
      {market && <SplitBar label="Market win prob" p={market.win_prob} delay={0.12} />}
    </EvidenceCard>
  )
}

// Readings, not verdicts: every bar here is neutral — more rest or more court
// time is drawn, never scored.
function ScheduleCard({ schedule, playerName, opponentName }) {
  const [all, setAll] = useState(false)
  if (!schedule) return null
  const a = schedule.player || {}, b = schedule.opponent || {}
  const row = (label, get, fmt) => {
    const av = get(a), bv = get(b)
    return { label, a: { text: fmt(av), raw: typeof av === 'number' ? av : null, kind: 'num' },
             b: { text: fmt(bv), raw: typeof bv === 'number' ? bv : null, kind: 'num' } }
  }
  const rows = [
    row('Days rest', s => s.rest_days, days),
    row('Matches · 3 days', s => s.matches_72h, cnt),
    row('Court time · 3 days', s => s.minutes_72h, mins),
    row('Matches · 7 days', s => s.matches_7d, cnt),
    row('Sets · 7 days', s => s.sets_7d, cnt),
    row('Weeks in a row', s => s.consecutive_weeks, cnt),
  ]
  if (a.qualifying_this_week > 0 || b.qualifying_this_week > 0) {
    rows.push(row('Qualifying this week', s => (s.qualifying_this_week > 0 ? s.qualifying_this_week : null), cnt))
  }
  if (a.tz_hours_crossed >= 1 || b.tz_hours_crossed >= 1) {
    rows.push(row('Time zones crossed', s => (s.tz_hours_crossed >= 1 ? Math.round(s.tz_hours_crossed) : null),
                  v => (typeof v === 'number' ? `${v}h` : '—')))
  }
  // THE FIRST THREE, THEN THE REST ON A TAP (1.3): eight rows of workload was
  // a screen of its own under every projection.
  const shown = all ? rows : rows.slice(0, 3)
  return (
    <EvidenceCard title="Schedule & workload" accent={G.gold}>
      <Matchup playerName={playerName} opponentName={opponentName} />
      {shown.map((r, i) => <DuelRow key={r.label} label={r.label} a={r.a} b={r.b} delay={0.04 * i} />)}
      {all ? <DuelRow label="Last match" a={{ text: lastMatch(a.last_match) }} b={{ text: lastMatch(b.last_match) }} /> : null}
      <button onClick={() => setAll(v => !v)} style={{
        width: '100%', minHeight: 38, marginTop: 6, borderRadius: 10, cursor: 'pointer', fontFamily: T.font,
        fontWeight: 600, fontSize: 12.5, color: T.amber, background: 'rgba(150,170,255,0.045)',
        border: `1px solid ${T.glassLine}`,
      }}>{all ? 'Show less' : `Show all ${rows.length + 1} rows`}</button>
    </EvidenceCard>
  )
}

function ConditionsCard({ conditions }) {
  if (!conditions?.setting) return null
  const f = conditions.forecast
  const indoor = conditions.setting === 'indoor'
  const court = indoor ? 'Indoor'
    : conditions.roof ? 'Outdoor · retractable roof' : 'Outdoor'
  const tiles = []
  let when = null
  if (f) {
    const t = (iso) => {
      const d = iso ? new Date(iso) : null
      return d && !isNaN(d) ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : null
    }
    const start = f.window_start ? new Date(f.window_start) : null
    when = start && !isNaN(start)
      ? `${start.toLocaleDateString([], { weekday: 'short' })} ${t(f.window_start)}`
        + (t(f.window_end) ? `–${t(f.window_end)}` : '')
      : null
    const mph = (ms) => Math.round(ms * 2.23694)
    tiles.push(
      X('Temperature', typeof f.temp_c === 'number'
        ? `${Math.round(f.temp_c * 9 / 5 + 32)}°F · ${Math.round(f.temp_c)}°C` : '—'),
      X('Wind', typeof f.wind_ms === 'number'
        ? `${mph(f.wind_ms)} mph${typeof f.gust_ms === 'number' ? ` · gusts ${mph(f.gust_ms)}` : ''}`
        : '—'),
      X('Humidity', pct(f.humidity_pct)),
      X('Rain', typeof f.precip_prob_pct === 'number' ? `${Math.round(f.precip_prob_pct)}% chance`
        : typeof f.precip_mm_h === 'number' ? (f.precip_mm_h > 0 ? `${f.precip_mm_h.toFixed(1)} mm/h` : 'None')
        : '—'),
      X('Cloud cover', pct(f.cloud_pct)),
    )
  }
  return (
    <EvidenceCard title="Conditions" footer={f ? conditions.credit : null} accent={G.sky}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <div style={{ width: 46, height: 46, borderRadius: 14, flexShrink: 0, display: 'flex',
                      alignItems: 'center', justifyContent: 'center', fontSize: 22,
                      background: 'rgba(0,230,118,0.08)', border: '1px solid rgba(0,230,118,0.3)' }}>
          {indoor ? '\u{1F3DF}️' : conditions.roof ? '⛅' : '☀️'}
        </div>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontWeight: 800, fontSize: 15, color: T.white, overflow: 'hidden',
                        textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{conditions.venue || 'Venue'}</div>
          <div style={{ marginTop: 5 }}><Tag lit>{court}</Tag></div>
        </div>
      </div>
      {tiles.length ? (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(118px, 1fr))',
                      gap: 6, marginTop: 14 }}>
          {tiles.map(r => <MiniTile key={r.label} r={r} />)}
        </div>
      ) : null}
      {when && <div style={{ fontSize: 11, color: T.muted2, marginTop: 9 }}>Forecast for {when}</div>}
    </EvidenceCard>
  )
}

function MatchContext({ ctx, playerName, opponentName }) {
  const wide = useIsWide()
  if (!ctx) return null
  // Side by side on a wide screen, where two full-width cards of short rows
  // would leave most of each one empty.
  const pair = wide && (ctx.ratings || ctx.market) && ctx.schedule
  return (
    <>
      <div style={{ display: 'grid', gridTemplateColumns: pair ? '1fr 1fr' : '1fr',
                    columnGap: 10, alignItems: 'start' }}>
        <RatingsCard ratings={ctx.ratings} market={ctx.market}
                     playerName={playerName} opponentName={opponentName} />
        <ScheduleCard schedule={ctx.schedule}
                      playerName={playerName} opponentName={opponentName} />
      </div>
      <ConditionsCard conditions={ctx.conditions} />
    </>
  )
}

// ── PROJECTIONS ──────────────────────────────────────────────────────────────
// The bot's /prop command, in the app. Same inputs (player, opponent, prop,
// surface, line), same engine (/api/prop/calculate), same answer — so a number
// read here and a number read in Discord cannot disagree.
//
// Laid out the way props.cash and Pick Finder present a prop: the verdict first
// at a size you can read without focusing, the supporting evidence under it,
// and the raw game log at the bottom. Discord has to lead with a title and a
// field list; a phone does not, so the projection and the lean carry the top of
// the card and everything else is support.
//
// THE SCANNER THAT USED TO BE IN THIS SLOT CRASHED THE APP, and the cause is
// worth not repeating: its resolve effect depended on a `visible` array rebuilt
// on every render while also calling setState, so each render scheduled the
// effect that caused the next render. Here the projection runs from an explicit
// button press and nothing derived feeds an effect, which makes that class of
// loop unreachable rather than merely absent.

// ── A PLAYER, AS A TILE ──────────────────────────────────────────────────────
// This was a text input with a caption over it, twice, with the word VS wedged
// between them — which is a form pretending to be a matchup. A matchup has two
// faces in it. Empty, the tile is a dashed target that says what to do; filled,
// it is the player, and the search panel opens BELOW the pair rather than
// pushing the second tile down the page, so the block never changes height
// while you are picking.
function PlayerTile({ label, value, onClear, active, onActivate }) {
  if (value) {
    return (
      <div style={{
        flex: 1, minWidth: 0, padding: '14px 10px', borderRadius: T.r2,
        background: 'rgba(255,255,255,0.035)',
        border: `1px solid ${T.glassLine}`, textAlign: 'center',
        position: 'relative',
      }}>
        <button onClick={onClear} aria-label={`Clear ${label}`} style={{
          position: 'absolute', top: 4, right: 6, background: 'transparent',
          border: 'none', color: T.muted2, fontSize: 19, cursor: 'pointer',
          lineHeight: 1, padding: 4,
        }}>×</button>
        <div style={{ display: 'flex', justifyContent: 'center' }}>
          <PlayerPhoto id={value.id} name={value.name} size={52} />
        </div>
        <div style={{ fontSize: 14, fontWeight: 700, color: T.white, marginTop: 8,
                      lineHeight: 1.25, wordBreak: 'break-word' }}>
          {value.name}
        </div>
        <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
          {value.currentRank ? `#${value.currentRank}` : label}
        </div>
      </div>
    )
  }

  return (
    <button onClick={onActivate} style={{
      flex: 1, minWidth: 0, padding: '14px 10px', borderRadius: T.r2,
      background: active ? `${T.green}0F` : 'transparent',
      border: `1.5px dashed ${active ? `${T.green}77` : T.glassLine}`,
      cursor: 'pointer', textAlign: 'center', fontFamily: T.font,
      WebkitTapHighlightColor: 'transparent',
    }}>
      <div style={{
        width: 52, height: 52, borderRadius: 26, margin: '0 auto',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        border: `1.5px dashed ${active ? `${T.green}77` : T.glassLine}`,
        color: active ? T.green : T.muted2, fontSize: 24, lineHeight: 1,
      }}>+</div>
      <div style={{ fontSize: 13, fontWeight: 700, marginTop: 8,
                    color: active ? T.green : T.muted }}>{label}</div>
      <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
        {active ? 'search below' : 'tap to add'}
      </div>
    </button>
  )
}

// The search panel for whichever tile is active. One input for both tiles —
// two always-visible search boxes was the thing that made this read as a form.
function PlayerSearchPanel({ label, tour, onPick, onCancel }) {
  const { query, setQuery, results, loading } = usePlayerSearch(tour)
  return (
    <div style={{ marginTop: T.s2 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8,
                    marginBottom: 6 }}>
        <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 9.5,
                       letterSpacing: 1.2, textTransform: 'uppercase',
                       color: T.green, flex: 1 }}>Choose {label}</span>
        <button onClick={onCancel} style={{
          background: 'transparent', border: 'none', color: T.muted2,
          fontSize: 11.5, cursor: 'pointer', fontFamily: T.font,
        }}>Cancel</button>
      </div>
      <input
        autoFocus
        value={query}
        onChange={e => setQuery(e.target.value)}
        placeholder={`Search ${label.toLowerCase()}…`}
        style={{
          width: '100%', boxSizing: 'border-box', minHeight: 46, padding: '0 14px',
          background: 'rgba(255,255,255,0.04)',
          border: `1px solid ${T.green}55`, borderRadius: T.r1,
          // 16px MINIMUM. Below it, iOS Safari zooms the page on focus and does
          // not zoom back out, so tapping the box left the whole app magnified.
          color: T.white, fontSize: 16, outline: 'none',
        }}
      />
      {loading && <div style={{ padding: 10 }}><Spinner size={16} /></div>}
      {results?.slice(0, 6).map(p => (
        <button key={p.id} onClick={() => {
          const t = p.gender === 'F' ? 'WTA' : p.gender === 'M' ? 'ATP' : tour
          onPick({ id: p.id, name: p.name, tour: t, currentRank: p.currentRank })
        }} style={{
          display: 'flex', alignItems: 'center', gap: 10, width: '100%',
          padding: 9, marginTop: 6, borderRadius: T.r1, cursor: 'pointer',
          background: 'rgba(255,255,255,0.03)',
          border: `1px solid ${T.glassLine}`, fontFamily: T.font,
          textAlign: 'left', WebkitTapHighlightColor: 'transparent',
        }}>
          <PlayerPhoto id={p.id} name={p.name} size={32} />
          <span style={{ flex: 1, fontSize: 14, color: T.white }}>{p.name}</span>
          {p.currentRank ? (
            <span style={{ fontSize: 11, color: T.muted2 }}>#{p.currentRank}</span>
          ) : null}
        </button>
      ))}
    </div>
  )
}

// Native <select>, deliberately not a custom menu. A horizontally scrolling chip
// row put "Break Pts Saved" and "Madrid Open" off the right edge of the screen
// with nothing indicating they were there. iOS renders a select as the system
// wheel picker, which shows every option, is reachable one-handed, and needs no
// scroll affordance of our own.
//
// fontSize MUST stay >= 16px: below that, Safari zooms the whole page when the
// control takes focus and the user is left pinched in on a form they were only
// trying to tap.
function NumField({ label, value, onChange, placeholder, signed, width = 108 }) {
  // A signed field keeps ONE leading minus and nothing else non-numeric, so a
  // typed "4-5" cannot become a value Number() rejects.
  const clean = (v) => {
    const digits = v.replace(/[^\d.\-]/g, '')
    if (!signed) return digits.replace(/-/g, '')
    return (digits.startsWith('-') ? '-' : '') + digits.replace(/-/g, '')
  }
  // THE SIGN IS A BUTTON ON A PHONE. inputMode="decimal" is the right keypad
  // for a line — digits and a point — but iOS's decimal pad has no minus key,
  // so a games spread could not be entered as negative at all (operator,
  // 2026-10-09). The toggle flips the sign of whatever is typed, and a typed
  // minus still works where the keyboard offers one.
  const neg = signed && String(value || '').startsWith('-')
  const flip = () => onChange(neg ? String(value).slice(1)
                                  : '-' + String(value || ''))
  return (
    <div style={{
      width, flexShrink: 0, position: 'relative', minHeight: 46,
      borderRadius: T.r1, background: 'rgba(255,255,255,0.03)',
      border: `1px solid ${value ? `${T.green}66` : T.glassLine}`,
    }}>
      <span style={{ position: 'absolute', left: 11, top: 6,
                     fontFamily: T.cond, fontWeight: 700, fontSize: 8.5,
                     letterSpacing: 1.2, color: T.muted2,
                     pointerEvents: 'none', whiteSpace: 'nowrap' }}>{label}</span>
      <input
        value={value}
        onChange={e => onChange(clean(e.target.value))}
        inputMode="decimal"
        placeholder={placeholder}
        style={{
          width: '100%', boxSizing: 'border-box', minHeight: 46,
          padding: signed ? '13px 46px 0 11px' : '13px 11px 0',
          background: 'transparent', border: 'none',
          color: T.white, fontSize: 19, fontWeight: 800, outline: 'none',
          fontVariantNumeric: 'tabular-nums',
        }}
      />
      {signed ? (
        <button type="button" onClick={flip}
                aria-label={neg ? 'Make the spread positive' : 'Make the spread negative'}
                title="Flip the sign"
                style={{
                  position: 'absolute', right: 5, top: 5, bottom: 5, width: 36,
                  borderRadius: 9, cursor: 'pointer', padding: 0,
                  background: neg ? `${T.red}1F` : 'rgba(255,255,255,0.05)',
                  border: `1px solid ${neg ? `${T.red}66` : T.glassLine}`,
                  color: neg ? T.red : T.muted, fontSize: 20, fontWeight: 800,
                  lineHeight: 1, WebkitTapHighlightColor: 'transparent',
                }}>
          {neg ? '−' : '+'}
        </button>
      ) : null}
    </div>
  )
}

function FieldLabel({ children }) {
  return (
    <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 9.5,
                  letterSpacing: 1.2, textTransform: 'uppercase',
                  color: T.muted2, marginBottom: 5 }}>{children}</div>
  )
}

function Select({ label, value, onChange, options, inline, bare }) {
  // A FRAGMENT HERE IS A LAYOUT BUG. Grid and flex parents lay out a fragment's
  // CHILDREN, not the fragment, so the label and the control became two
  // separate cells — the label stranded in one column with its dropdown in the
  // next. Wrapped, they move as one.
  return (
    <div style={{ minWidth: 0 }}>
      {bare ? null
        : inline ? <FieldLabel>{label}</FieldLabel>
        : <SectionLabel>{label}</SectionLabel>}
      <div style={{ position: 'relative', marginBottom: inline ? 0 : 12 }}>
        <select
          value={value}
          onChange={e => onChange(e.target.value)}
          style={{
            width: '100%', boxSizing: 'border-box', minHeight: 46,
            padding: '0 40px 0 14px',
            background: 'rgba(255,255,255,0.03)',
            border: `1px solid ${T.glassLine}`, borderRadius: T.r1,
            color: T.white, fontSize: 16, fontWeight: 600, fontFamily: T.font,
            outline: 'none', appearance: 'none', WebkitAppearance: 'none',
            textOverflow: 'ellipsis',
          }}
        >
          {options.map(o => (
            <option key={o.value} value={o.value}
                    style={{ background: '#111', color: '#fff' }}>{o.label}</option>
          ))}
        </select>
        <span style={{ position: 'absolute', right: 15, top: '50%',
                       transform: 'translateY(-50%)', pointerEvents: 'none' }}>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke={T.muted}
               strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M6 9l6 6 6-6" />
          </svg>
        </span>
      </div>
    </div>
  )
}




// ── THE VERDICT SHELL ────────────────────────────────────────────────────────
// One frame, three answers. Prop, spread and match all come off the SAME
// scenario mixture in one response, so they must look like one family — a
// separate card per mode is how three views of one calculation start reading as
// three different products.
function Verdict({ rgb, children }) {
  return (
    <Reveal>
      <div style={{
        position: 'relative', overflow: 'hidden', marginBottom: T.s3,
        borderRadius: T.r4, border: `1px solid rgba(${rgb},0.28)`,
        background: T.glass,
        boxShadow: `0 0 0 1px rgba(${rgb},0.08), 0 18px 46px rgba(0,0,0,0.5)`,
      }}>
        <div aria-hidden style={{
          position: 'absolute', inset: 0, pointerEvents: 'none',
          background: `radial-gradient(130% 95% at 8% 0%,`
                    + ` rgba(${rgb},0.16), transparent 62%),`
                    + ` radial-gradient(90% 70% at 100% 100%,`
                    + ` rgba(255,255,255,0.035), transparent 60%)`,
        }} />
        <div style={{ position: 'relative', padding: '18px 18px 16px' }}>
          {children}
        </div>
      </div>
    </Reveal>
  )
}

function VerdictHead({ player, opponent, surface, court }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
      <PlayerPhoto id={player.id} name={player.name} size={44} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 19,
                      color: T.white, lineHeight: 1.1, whiteSpace: 'nowrap',
                      overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {player.name}
        </div>
        <div style={{ fontSize: 11.5, color: T.muted2, marginTop: 2,
                      whiteSpace: 'nowrap', overflow: 'hidden',
                      textOverflow: 'ellipsis' }}>
          vs {opponent.name} · {surface}{court ? ` · ${court}` : ''}
        </div>
      </div>
      <PlayerPhoto id={opponent.id} name={opponent.name} size={34} />
    </div>
  )
}

// A row of figures under a verdict, on the shell's own divider.
function VerdictStats({ cells }) {
  return (
    <div style={{
      display: 'grid', gap: T.s2, marginTop: T.s4, paddingTop: T.s3,
      borderTop: `1px solid ${T.glassLine}`,
      gridTemplateColumns: 'repeat(auto-fit, minmax(88px, 1fr))',
    }}>
      {cells.filter(Boolean).map(([k, v, tone, bar], i) => (
        <div key={k}>
          <div style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9.5,
                        letterSpacing: 1.2, textTransform: 'uppercase',
                        color: T.muted2 }}>{k}</div>
          <div style={{ fontSize: 19, fontWeight: 800, color: tone || T.white,
                        lineHeight: 1.2, marginTop: 1,
                        fontVariantNumeric: 'tabular-nums' }}>{v}</div>
          {typeof bar === 'number' ? (
            <div style={{ marginTop: 5 }}>
              <GrowBar pct={bar} tone={tone || T.white} height={3}
                       delay={0.25 + i * 0.06} />
            </div>
          ) : null}
        </div>
      ))}
    </div>
  )
}

// ── SPREAD ───────────────────────────────────────────────────────────────────
// The engine has answered this since it was written and nothing ever asked. The
// headline is the probability of covering, because that is the decision; the
// projected margin is the working behind it.
function SpreadVerdict({ res, spread, player, opponent, surface, court }) {
  const cover = typeof res.spread_p_cover === 'number'
    ? res.spread_p_cover * 100 : null
  const margin = res.spread_margin_proj
  const covers = cover != null && cover >= 50
  const tone = cover == null ? T.muted2 : covers ? T.green : T.red
  const rgb = cover == null ? '107,107,107' : covers ? '0,230,118' : '255,68,68'
  const sp = Number(spread)
  // NO ANSWER IS NOT "NO COVER". When the backend returns no cover
  // probability the card used to print the NO COVER badge beside a blank
  // number — a verdict the model never gave (operator, 2026-10-09).
  const badge = cover == null ? 'NO ANSWER' : covers ? 'COVERS' : 'NO COVER'
  // Competitiveness arrives as a LABEL ("Clear favorite"), not a number; the
  // cell rounded it and printed "NaN%".
  const comp = res.competitiveness
  const compText = typeof comp === 'number' ? `${Math.round(comp)}%`
    : (typeof comp === 'string' && comp) ? comp : '—'

  return (
    <Verdict rgb={rgb}>
      <VerdictHead player={player} opponent={opponent} surface={surface}
                   court={court} />
      <div style={{ display: 'flex', alignItems: 'center', gap: T.s3,
                    marginTop: T.s4 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11.5,
                        letterSpacing: 1.6, textTransform: 'uppercase',
                        color: T.muted2 }}>
            Games spread {sp > 0 ? '+' : ''}{sp}
          </div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 10,
                        marginTop: 2 }}>
            <Num value={cover} decimals={0} suffix="%" style={{
              fontSize: 'clamp(46px, 13vw, 62px)', fontWeight: 800,
              color: T.white, lineHeight: 1, letterSpacing: -2.5,
              fontVariantNumeric: 'tabular-nums' }} />
            <span style={{
              fontFamily: T.cond, fontWeight: 800, fontSize: 18,
              letterSpacing: 1, color: tone, padding: '3px 10px',
              borderRadius: 8, background: `rgba(${rgb},0.14)`,
              border: `1px solid rgba(${rgb},0.34)`,
            }}>{badge}</span>
          </div>
          <div style={{ fontSize: 12, color: T.muted, marginTop: 8 }}>
            {cover == null ? (
              <>projected margin <b style={{ color: T.white }}>—</b></>
            ) : (
              <>projected margin{' '}
                <b style={{ color: T.white }}>
                  {typeof margin === 'number'
                    ? `${margin > 0 ? '+' : ''}${margin.toFixed(1)} games` : '—'}
                </b>
              </>
            )}
          </div>
        </div>
        {cover != null && (
          <Ring pct={cover} size={92} stroke={8} tone={tone} delay={0.15}>
            <Num value={cover} decimals={0} style={{ fontSize: 22,
              fontWeight: 800, color: T.white, lineHeight: 1 }} />
            <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9,
                           letterSpacing: 1.2, color: T.muted2,
                           marginTop: 2 }}>COVER</span>
          </Ring>
        )}
      </div>
      <VerdictStats cells={[
        // The win probability the SPREAD was priced on. Blends the market
        // moneyline the way the games-won and break-point props do, so the
        // cover answer and this number describe the same match.
        ['Win prob', (res.spread_win_prob ?? res.p1_win_prob) != null
          ? `${Math.round(res.spread_win_prob ?? res.p1_win_prob)}%` : '—', T.white,
         res.spread_win_prob ?? res.p1_win_prob],
        ['Exp. sets', res.expected_sets != null
          ? res.expected_sets.toFixed(2) : '—', T.white, null],
        ['Format', res.match_format_label || '—', T.muted, null],
        ['Matchup', compText, T.white,
         typeof comp === 'number' ? comp : null],
      ]} />
    </Verdict>
  )
}

// ── MATCH ────────────────────────────────────────────────────────────────────
// No line, no book — just what the model thinks happens. Every figure here was
// already in every response; the tab only ever showed the one the prop needed.
function MatchVerdict({ res, player, opponent, surface, court }) {
  const wp = res.p1_win_prob
  const favoured = wp != null && wp >= 50
  const tone = wp == null ? T.muted2 : favoured ? T.green : T.red
  const rgb = wp == null ? '107,107,107' : favoured ? '0,230,118' : '255,68,68'

  return (
    <Verdict rgb={rgb}>
      <VerdictHead player={player} opponent={opponent} surface={surface}
                   court={court} />
      <div style={{ display: 'flex', alignItems: 'center', gap: T.s3,
                    marginTop: T.s4 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11.5,
                        letterSpacing: 1.6, textTransform: 'uppercase',
                        color: T.muted2 }}>To win the match</div>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 10,
                        marginTop: 2 }}>
            <Num value={wp} decimals={0} suffix="%" style={{
              fontSize: 'clamp(46px, 13vw, 62px)', fontWeight: 800,
              color: T.white, lineHeight: 1, letterSpacing: -2.5,
              fontVariantNumeric: 'tabular-nums' }} />
            <span style={{
              fontFamily: T.cond, fontWeight: 800, fontSize: 18,
              letterSpacing: 1, color: tone, padding: '3px 10px',
              borderRadius: 8, background: `rgba(${rgb},0.14)`,
              border: `1px solid rgba(${rgb},0.34)`,
            }}>{favoured ? 'FAVOURED' : 'UNDERDOG'}</span>
          </div>
          <div style={{ fontSize: 12, color: T.muted, marginTop: 8 }}>
            {res.match_format_label || 'Best of 3'} ·{' '}
            <b style={{ color: T.white }}>
              {res.expected_sets != null
                ? `${res.expected_sets.toFixed(2)} sets` : '—'}
            </b> expected
          </div>
        </div>
        {wp != null && (
          <Ring pct={wp} size={92} stroke={8} tone={tone} delay={0.15}>
            <Num value={wp} decimals={0} style={{ fontSize: 22,
              fontWeight: 800, color: T.white, lineHeight: 1 }} />
            <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9,
                           letterSpacing: 1.2, color: T.muted2,
                           marginTop: 2 }}>WIN</span>
          </Ring>
        )}
      </div>
      <VerdictStats cells={[
        ['Total games', res.tg_model_proj != null
          ? res.tg_model_proj.toFixed(1) : '—', T.white, null],
        ['Competitive', res.competitiveness != null
          ? `${Math.round(res.competitiveness)}%` : '—', T.white,
         res.competitiveness],
        ['Gap', res.win_prob_gap != null
          ? `${Math.round(res.win_prob_gap)}%` : '—', T.muted, null],
        ['Environment', res.environment_label || '—', T.muted, null],
      ]} />
    </Verdict>
  )
}

// ── NFL PROJECTIONS ──────────────────────────────────────────────────────────
// The same builder and the same verdict as tennis, because it is the same
// question asked of a different sport — a second layout here would say the two
// are different products when they are one engine each.
//
// It exists at all because backend/nfl now sits beside the API. Before that the
// model ran only where the bot ran, so the site could show what had already
// been scanned and nothing else.
//
// ONE PLAYER, NOT TWO. A football prop is priced against the defence the
// schedule says he faces, so the opponent is looked up rather than chosen —
// picking one would let a reader ask for a game that is not being played.
//
// The Prop mode of NflProjections below (Spread and Moneyline sit beside it).
function NflPropProjections({ prefill }) {
  const [avail, setAvail] = useState(null)      // null = still asking
  const [autoRun, setAutoRun] = useState(false)
  const [props, setProps] = useState([])
  const [prop, setProp] = useState('rush_yards')
  const [player, setPlayer] = useState(null)
  const [picking, setPicking] = useState(false)
  const [line, setLine] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    let alive = true
    fetchNflPropTypes()
      .then(d => { if (!alive) return
        setAvail(!!d?.ready); setProps(d?.props || []) })
      .catch(() => { if (alive) setAvail(false) })
    return () => { alive = false }
  }, [])

  // Same handoff as tennis. The NFL board row carries the player, the prop and
  // the line, and the projection endpoint resolves the game itself — so nothing
  // has to be typed.
  useEffect(() => {
    if (!prefill || prefill.sport !== 'nfl') return
    if (prefill.prop) setProp(prefill.prop)
    if (prefill.line != null) setLine(String(prefill.line))
    setPlayer(prefill.player
      ? { name: prefill.player, team: prefill.team } : null)
    setRes(null); setErr(null)
    setAutoRun(Boolean(prefill.player))
  }, [prefill?._at])   // eslint-disable-line react-hooks/exhaustive-deps

  const ready = !!player && !!prop && line !== '' && !isNaN(Number(line))
  const missing = !player ? 'Add a player'
    : !line ? 'Enter the book line' : 'Run projection'
  const slowLeft = useSlowMode()
  const on = ready && !busy && !(slowLeft > 0)

  // `manual` is the Run button (slow mode); the auto-run below is a card's
  // hand-off and is never held.
  const run = async (manual = false) => {
    if (!ready) return
    setBusy(true); setErr(null); setRes(null)
    try {
      const d = await projectNfl({ player: player.name, prop,
                                   line: Number(line), team: player.team }, { manual })
      if (d?.ok === false) setErr(d.reason || 'Could not price this player.')
      else setRes(d)
    } catch (e) {
      // A failed request costs no wait; the server's own 429 restarts it.
      if (!slowFromError(e) && manual) slowClear()
      setErr(e?.response?.data?.detail || e?.message || 'Projection failed')
    } finally { setBusy(false) }
  }
  const runManual = () => {
    if (!ready || busy || slowRemaining() > 0) return
    slowStart()
    run(true)
  }


  // AFTER run(), NOT BEFORE IT. `run` is a const arrow function, so referencing
  // it from an effect declared above it sits in the temporal dead zone — the
  // same shape as the 'w' before initialization crash, which is why
  // no-use-before-define is enabled. It happens to work because effects run
  // after render, and that is exactly the kind of accident that breaks later.
  useEffect(() => {
    if (autoRun && ready && !busy) { setAutoRun(false); run() }
  }, [autoRun, ready])   // eslint-disable-line react-hooks/exhaustive-deps

  // A deploy without the package says so, rather than showing a form whose
  // button can only ever fail.
  if (avail === false) {
    return <Empty icon="🏈" title="NFL pricing unavailable"
                  hint="This deploy does not carry the NFL model. The board and
                        player pages still work." />
  }

  // The result is drawn by the prop page (website revamp, 2026-10-21), which
  // reads the fair line, the lean and the edge itself; this only needs the
  // line as typed and the game the projection was priced against.
  const ln = Number(line)
  const g = res?.game || {}

  return (
    <>
      <Card style={{ padding: 16, background: T.card, boxShadow: 'none', marginBottom: T.s3 }}>
        <div style={{ display: 'flex', alignItems: 'stretch', gap: T.s2 }}>
          {player ? (
            <div style={{
              flex: 1, minWidth: 0, padding: '14px 10px', borderRadius: T.r2,
              background: 'rgba(255,255,255,0.035)',
              border: `1px solid ${T.glassLine}`, textAlign: 'center',
              position: 'relative',
            }}>
              <button onClick={() => { setPlayer(null); setRes(null); setErr(null) }}
                      style={{
                position: 'absolute', top: 4, right: 6, background: 'transparent',
                border: 'none', color: T.muted2, fontSize: 19, cursor: 'pointer',
                lineHeight: 1, padding: 4,
              }}>×</button>
              <div style={{ display: 'flex', justifyContent: 'center' }}>
                <TeamMark abbr={player.team} size={52} />
              </div>
              <div style={{ fontSize: 14, fontWeight: 700, color: T.white,
                            marginTop: 8, lineHeight: 1.25 }}>{player.name}</div>
              <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
                {[player.position, player.team].filter(Boolean).join(' · ')}
              </div>
            </div>
          ) : (
            <button onClick={() => setPicking(true)} style={{
              flex: 1, padding: '14px 10px', borderRadius: T.r2,
              background: picking ? `${T.green}0F` : 'transparent',
              border: `1.5px dashed ${picking ? `${T.green}77` : T.glassLine}`,
              cursor: 'pointer', textAlign: 'center', fontFamily: T.font,
            }}>
              <div style={{
                width: 52, height: 52, borderRadius: 26, margin: '0 auto',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                border: `1.5px dashed ${picking ? `${T.green}77` : T.glassLine}`,
                color: picking ? T.green : T.muted2, fontSize: 24,
              }}>+</div>
              <div style={{ fontSize: 13, fontWeight: 700, marginTop: 8,
                            color: picking ? T.green : T.muted }}>Player</div>
              <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
                {picking ? 'search below' : 'tap to add'}
              </div>
            </button>
          )}

          {/* THE OPPONENT IS A FACT, NOT A CHOICE — it comes from the schedule
              once a player is picked. Offering it as a second tile would let a
              reader build a matchup that is not on the calendar. */}
          <div style={{
            flex: 1, minWidth: 0, padding: '14px 10px', borderRadius: T.r2,
            background: 'rgba(255,255,255,0.02)',
            border: `1px dashed ${T.glassLine}`, textAlign: 'center',
            display: 'flex', flexDirection: 'column', alignItems: 'center',
            justifyContent: 'center',
          }}>
            {g.opponent_team ? (
              <>
                <TeamMark abbr={g.opponent_team} size={52} />
                <div style={{ fontSize: 14, fontWeight: 700, color: T.white,
                              marginTop: 8 }}>{g.opponent_team}</div>
                <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
                  {g.matchup || 'opponent'}
                </div>
              </>
            ) : (
              <>
                <div style={{ fontSize: 22, color: T.muted2 }}>🏈</div>
                <div style={{ fontSize: 12.5, color: T.muted2, marginTop: 8,
                              lineHeight: 1.4 }}>
                  Opponent comes<br />from the schedule
                </div>
              </>
            )}
          </div>
        </div>

        {picking && (
          <NflSearchPanel onCancel={() => setPicking(false)}
                          onPick={p => { setPlayer(p); setPicking(false) }} />
        )}

        <div style={{ height: 1, background: T.glassLine,
                      margin: `${T.s3}px 0` }} />

        <div style={{ display: 'flex', gap: T.s2, alignItems: 'stretch' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <Select value={prop} onChange={setProp} inline bare
                    options={props.map(p => ({ value: p.key, label: p.label }))} />
          </div>
          <NumField label="LINE" value={line} onChange={setLine}
                    placeholder="50.5" />
        </div>

        <button onClick={runManual} disabled={!on} style={{
          width: '100%', minHeight: 54, borderRadius: T.r2,
          border: on ? 'none' : `1px dashed ${T.glassLine}`,
          background: on
            ? grad(G.cta) : 'transparent',
          color: on ? '#04240f' : T.muted2,
          fontFamily: T.cond, fontWeight: 800, fontSize: 17, letterSpacing: 1.2,
          textTransform: 'uppercase',
          cursor: on ? 'pointer' : 'default', marginTop: T.s4,
          boxShadow: on ? `0 10px 30px ${T.green}3D` : 'none',
        }}>{busy ? 'Projecting…' : slowLeft > 0 ? `Slow mode · ${fmtWait(slowLeft)}`
            : ready ? 'Run projection' : missing}</button>
        {!busy && <SlowNote left={slowLeft} />}
      </Card>

      {busy && (
        <Card style={{ padding: 24, textAlign: 'center' }}>
          <Spinner />
        </Card>
      )}

      {err && !busy && <Empty title="Could not project" hint={String(err)} />}

      {/* THE RESULT IS THE PROP PAGE (website revamp, 2026-10-21): the same
          header tiles, hit chart, built-from and matchup as everywhere else. */}
      {res && !busy && player && (
        <PropPage ctx={{ sport: 'nfl', player: player.name, team: player.team || g.player_team,
                         opponent: g.opponent_team, prop, line: !isNaN(ln) ? ln : null }} rows={[]} />
      )}
    </>
  )
}


// ── NBA ──────────────────────────────────────────────────────────────────────
// The same screen as NflPropProjections against /api/nba/project: one player
// (the opponent is a fact from the schedule), a prop, the book line. Since
// 2026-10-12 the backend's `projection` is the fair line and the expected
// value arrives as `projection_mean`, exactly as it does for the NFL.
//
// The Prop mode of NbaProjections below (Spread and Moneyline sit beside it).
function NbaPropProjections({ prefill }) {
  const [avail, setAvail] = useState(null)
  const [autoRun, setAutoRun] = useState(false)
  const [props, setProps] = useState([])
  const [prop, setProp] = useState('pts')
  const [player, setPlayer] = useState(null)
  const [picking, setPicking] = useState(false)
  const [line, setLine] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    let alive = true
    fetchNbaPropTypes()
      .then(d => { if (!alive) return
        setAvail(!!d?.available)
        setProps((d?.props || []).map(p => ({ key: p.value ?? p.key,
                                              label: p.label || NBA_PROP_LABEL[p.value] || p.value }))) })
      .catch(() => { if (alive) setAvail(false) })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (!prefill || prefill.sport !== 'nba') return
    if (prefill.prop) setProp(prefill.prop)
    if (prefill.line != null) setLine(String(prefill.line))
    setPlayer(prefill.player ? { name: prefill.player, team: prefill.team } : null)
    setRes(null); setErr(null)
    setAutoRun(Boolean(prefill.player))
  }, [prefill?._at])   // eslint-disable-line react-hooks/exhaustive-deps

  const ready = !!player && !!prop && line !== '' && !isNaN(Number(line))
  const missing = !player ? 'Add a player'
    : !line ? 'Enter the book line' : 'Run projection'
  const slowLeft = useSlowMode()
  const on = ready && !busy && !(slowLeft > 0)

  // `manual` is the Run button (slow mode); the auto-run below is a card's
  // hand-off and is never held.
  const run = async (manual = false) => {
    if (!ready) return
    setBusy(true); setErr(null); setRes(null)
    try {
      const d = await projectNba({ player: player.name, prop,
                                   line: Number(line), team: player.team }, { manual })
      if (!d || d.available === false) setErr('NBA pricing is not available right now.')
      else if (d.error === 'timeout') setErr('The projection took too long — try again.')
      else if (d.skipped || typeof d.projection !== 'number') {
        setErr(d.reason || 'Not enough games to price this player.')
      } else setRes(d)
    } catch (e) {
      // A failed request costs no wait; the server's own 429 restarts it.
      if (!slowFromError(e) && manual) slowClear()
      setErr(e?.response?.data?.detail || e?.message || 'Projection failed')
    } finally { setBusy(false) }
  }
  const runManual = () => {
    if (!ready || busy || slowRemaining() > 0) return
    slowStart()
    run(true)
  }

  useEffect(() => {
    if (autoRun && ready && !busy) { setAutoRun(false); run() }
  }, [autoRun, ready])   // eslint-disable-line react-hooks/exhaustive-deps

  if (avail === false) {
    return <Empty icon="🏀" title="NBA pricing unavailable"
                  hint="This deploy does not carry the NBA model. The board and
                        player pages still work." />
  }

  const ln = Number(line)
  const teamAbbr = res?.team || player?.team || ''
  const opponent = res?.opponent || ''

  return (
    <>
      <Card style={{ padding: 16, background: T.card, boxShadow: 'none', marginBottom: T.s3 }}>
        <div style={{ display: 'flex', alignItems: 'stretch', gap: T.s2 }}>
          {player ? (
            <div style={{
              flex: 1, minWidth: 0, padding: '14px 10px', borderRadius: T.r2,
              background: 'rgba(255,255,255,0.035)',
              border: `1px solid ${T.glassLine}`, textAlign: 'center',
              position: 'relative',
            }}>
              <button onClick={() => { setPlayer(null); setRes(null); setErr(null) }}
                      style={{
                position: 'absolute', top: 4, right: 6, background: 'transparent',
                border: 'none', color: T.muted2, fontSize: 19, cursor: 'pointer',
                lineHeight: 1, padding: 4,
              }}>×</button>
              <div style={{ display: 'flex', justifyContent: 'center' }}>
                <PlayerPhoto name={player.name} size={52} sport="nba" />
              </div>
              <div style={{ fontSize: 14, fontWeight: 700, color: T.white,
                            marginTop: 8, lineHeight: 1.25 }}>{player.name}</div>
              <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
                {[player.team, player.games != null ? `${player.games} games` : '']
                  .filter(Boolean).join(' · ')}
              </div>
            </div>
          ) : (
            <button onClick={() => setPicking(true)} style={{
              flex: 1, padding: '14px 10px', borderRadius: T.r2,
              background: picking ? `${T.green}0F` : 'transparent',
              border: `1.5px dashed ${picking ? `${T.green}77` : T.glassLine}`,
              cursor: 'pointer', textAlign: 'center', fontFamily: T.font,
            }}>
              <div style={{
                width: 52, height: 52, borderRadius: 26, margin: '0 auto',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                border: `1.5px dashed ${picking ? `${T.green}77` : T.glassLine}`,
                color: picking ? T.green : T.muted2, fontSize: 24,
              }}>+</div>
              <div style={{ fontSize: 13, fontWeight: 700, marginTop: 8,
                            color: picking ? T.green : T.muted }}>Player</div>
              <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
                {picking ? 'search below' : 'tap to add'}
              </div>
            </button>
          )}

          <div style={{
            flex: 1, minWidth: 0, padding: '14px 10px', borderRadius: T.r2,
            background: 'rgba(255,255,255,0.02)',
            border: `1px dashed ${T.glassLine}`, textAlign: 'center',
            display: 'flex', flexDirection: 'column', alignItems: 'center',
            justifyContent: 'center',
          }}>
            {opponent ? (
              <>
                <TeamMark abbr={opponent} size={52} sport="nba" />
                <div style={{ fontSize: 14, fontWeight: 700, color: T.white,
                              marginTop: 8 }}>{opponent}</div>
                <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2 }}>
                  {res?.back_to_back ? 'back-to-back' : 'opponent'}
                </div>
              </>
            ) : (
              <>
                <div style={{ fontSize: 22, color: T.muted2 }}>🏀</div>
                <div style={{ fontSize: 12.5, color: T.muted2, marginTop: 8,
                              lineHeight: 1.4 }}>
                  Opponent comes<br />from the schedule
                </div>
              </>
            )}
          </div>
        </div>

        {picking && (
          <NbaSearchPanel onCancel={() => setPicking(false)}
                          onPick={p => { setPlayer(p); setPicking(false) }} />
        )}

        <div style={{ height: 1, background: T.glassLine,
                      margin: `${T.s3}px 0` }} />

        <div style={{ display: 'flex', gap: T.s2, alignItems: 'stretch' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <Select value={prop} onChange={setProp} inline bare
                    options={props.map(p => ({ value: p.key, label: p.label }))} />
          </div>
          <NumField label="LINE" value={line} onChange={setLine}
                    placeholder="24.5" />
        </div>

        <button onClick={runManual} disabled={!on} style={{
          width: '100%', minHeight: 54, borderRadius: T.r2,
          border: on ? 'none' : `1px dashed ${T.glassLine}`,
          background: on
            ? grad(G.cta) : 'transparent',
          color: on ? '#04240f' : T.muted2,
          fontFamily: T.cond, fontWeight: 800, fontSize: 17, letterSpacing: 1.2,
          textTransform: 'uppercase',
          cursor: on ? 'pointer' : 'default', marginTop: T.s4,
          boxShadow: on ? `0 10px 30px ${T.green}3D` : 'none',
        }}>{busy ? 'Projecting…' : slowLeft > 0 ? `Slow mode · ${fmtWait(slowLeft)}`
            : ready ? 'Run projection' : missing}</button>
        {!busy && <SlowNote left={slowLeft} />}
      </Card>

      {busy && (
        <Card style={{ padding: 24, textAlign: 'center' }}>
          <Spinner />
        </Card>
      )}

      {err && !busy && <Empty title="Could not project" hint={String(err)} />}

      {res && !busy && player && (
        <PropPage ctx={{ sport: 'nba', player: player.name, team: teamAbbr || player.team, opponent,
                         prop, line: !isNaN(ln) ? ln : null }} rows={[]} />
      )}
    </>
  )
}


function NbaSearchPanel({ onPick, onCancel }) {
  const [q, setQ] = useState('')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return }
    let alive = true
    setLoading(true)
    const t = setTimeout(() => {
      searchNbaPlayers(q.trim())
        .then(d => { if (alive) setRows(Array.isArray(d) ? d : []) })
        .catch(() => { if (alive) setRows([]) })
        .finally(() => { if (alive) setLoading(false) })
    }, 220)
    return () => { alive = false; clearTimeout(t) }
  }, [q])

  return (
    <div style={{ marginTop: T.s2 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8,
                    marginBottom: 6 }}>
        <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 9.5,
                       letterSpacing: 1.2, textTransform: 'uppercase',
                       color: T.green, flex: 1 }}>Choose player</span>
        <button onClick={onCancel} style={{ background: 'transparent',
          border: 'none', color: T.muted2, fontSize: 11.5, cursor: 'pointer',
          fontFamily: T.font }}>Cancel</button>
      </div>
      <input autoFocus value={q} onChange={e => setQ(e.target.value)}
        placeholder="Search any NBA player…"
        style={{
          width: '100%', boxSizing: 'border-box', minHeight: 46,
          padding: '0 14px', background: 'rgba(255,255,255,0.04)',
          border: `1px solid ${T.green}55`, borderRadius: T.r1,
          color: T.white, fontSize: 16, outline: 'none',
        }} />
      {loading && <div style={{ padding: 10 }}><Spinner size={16} /></div>}
      {rows.slice(0, 6).map(p => (
        <button key={`${p.name}-${p.team}`} onClick={() => onPick(p)} style={{
          display: 'flex', alignItems: 'center', gap: 10, width: '100%',
          padding: 9, marginTop: 6, borderRadius: T.r1, cursor: 'pointer',
          background: 'rgba(255,255,255,0.03)',
          border: `1px solid ${T.glassLine}`, fontFamily: T.font,
          textAlign: 'left',
        }}>
          <PlayerPhoto name={p.name} size={32} ring={false} sport="nba" />
          <span style={{ flex: 1, fontSize: 14, color: T.white }}>{p.name}</span>
          <span style={{ fontSize: 11, color: T.muted2 }}>
            {[p.team, p.games != null ? `${p.games} games` : ''].filter(Boolean).join(' · ')}
          </span>
        </button>
      ))}
    </div>
  )
}

function NflSearchPanel({ onPick, onCancel }) {
  const [q, setQ] = useState('')
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return }
    let alive = true
    setLoading(true)
    const t = setTimeout(() => {
      searchNflPlayers(q.trim())
        .then(d => { if (alive) setRows(d?.players || []) })
        .catch(() => { if (alive) setRows([]) })
        .finally(() => { if (alive) setLoading(false) })
    }, 220)
    return () => { alive = false; clearTimeout(t) }
  }, [q])

  return (
    <div style={{ marginTop: T.s2 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8,
                    marginBottom: 6 }}>
        <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 9.5,
                       letterSpacing: 1.2, textTransform: 'uppercase',
                       color: T.green, flex: 1 }}>Choose player</span>
        <button onClick={onCancel} style={{ background: 'transparent',
          border: 'none', color: T.muted2, fontSize: 11.5, cursor: 'pointer',
          fontFamily: T.font }}>Cancel</button>
      </div>
      <input autoFocus value={q} onChange={e => setQ(e.target.value)}
        placeholder="Search any NFL player…"
        style={{
          width: '100%', boxSizing: 'border-box', minHeight: 46,
          padding: '0 14px', background: 'rgba(255,255,255,0.04)',
          border: `1px solid ${T.green}55`, borderRadius: T.r1,
          color: T.white, fontSize: 16, outline: 'none',
        }} />
      {loading && <div style={{ padding: 10 }}><Spinner size={16} /></div>}
      {rows.slice(0, 6).map(p => (
        <button key={`${p.name}-${p.team}`} onClick={() => onPick(p)} style={{
          display: 'flex', alignItems: 'center', gap: 10, width: '100%',
          padding: 9, marginTop: 6, borderRadius: T.r1, cursor: 'pointer',
          background: 'rgba(255,255,255,0.03)',
          border: `1px solid ${T.glassLine}`, fontFamily: T.font,
          textAlign: 'left',
        }}>
          <TeamMark abbr={p.team} size={32} />
          <span style={{ flex: 1, fontSize: 14, color: T.white }}>{p.name}</span>
          <span style={{ fontSize: 11, color: T.muted2 }}>
            {[p.position, p.team].filter(Boolean).join(' · ')}
          </span>
        </button>
      ))}
    </div>
  )
}


// ── SPREAD AND MONEYLINE FOR THE TEAM SPORTS (operator, 2026-10-24) ─────────
// "on the website, nfl and nba do not have a moneyline or spread subtab".
// Tennis has Prop / Spread / Match off one builder; the NFL and NBA get Prop /
// Spread / Moneyline. The NBA reads OUR team model — the numbers /nbaspread and
// /nbamoneyline print, from the same nba.games helpers. The NFL reads the
// MARKET's own spread and total, as /nflspread and /nflgame do, and its cards
// say so: a reading aid, not an edge.
//
// ONE RUN ANSWERS EVERY MODE. The backend sends the cover chance at every half
// point, so another spread, the moneyline, or the same game from the other
// bench reads off the answer already here instead of costing a second run
// under slow mode.
const TEAM_MODES = [{ key: 'prop', label: 'Prop' },
                    { key: 'spread', label: 'Spread' },
                    { key: 'moneyline', label: 'Moneyline' }]

// The bot's formats: nba/post.py::_ordinal, a spread as "+g", a price as "+d".
const ordinal = (n) => {
  if (typeof n !== 'number') return ''
  if (n % 100 >= 11 && n % 100 <= 13) return `${n}th`
  return `${n}${({ 1: 'st', 2: 'nd', 3: 'rd' })[n % 10] || 'th'}`
}
const lineText = (v) => (typeof v === 'number' ? `${v > 0 ? '+' : ''}${v}` : '—')
const priceText = lineText
// The grid's own half point for whatever was typed, so a label always names
// the spread its number belongs to.
const halfPoint = (v) => Math.round(Number(v) * 2) / 2
// nba.games.implied: an American price's chance, the book's margin included;
// null when the number is not a price (under 100 either way).
const impliedProb = (o) => (o <= -100 ? -o / (-o + 100) : o >= 100 ? 100 / (o + 100) : null)
const flipVenue = (v) => (v === 'home' ? 'away' : v === 'away' ? 'home' : v)
const flipLine = (s) => (s === '' || s === '-' ? s : s.startsWith('-') ? s.slice(1) : `-${s}`)

// THE SAME GAME FROM THE OTHER BENCH. Every number is the mirror image — the
// margin and home court change sign, the win chances and fair prices trade
// places, and covering s is the other side failing to cover -s — so a swap
// reads off the answer already here. Exact: nba.games.project(opp, team) on
// the flipped venue returns these same numbers.
function mirrorGame(r) {
  const at = new Map((r.covers || []).map(c => [c[0], c]))
  return {
    ...r,
    team: r.opponent, opponent: r.team,
    team_name: r.opponent_name, opponent_name: r.team_name,
    venue: flipVenue(r.venue),
    margin: -r.margin, p_win: 1 - r.p_win, hca: -r.hca,
    pts_team: r.pts_opp, pts_opp: r.pts_team,
    team_ratings: r.opp_ratings, opp_ratings: r.team_ratings,
    fair_team: r.fair_opp, fair_opp: r.fair_team,
    covers: (r.covers || []).map(([s]) => {
      const o = at.get(-s)
      return o ? [s, o[3], o[2], o[1]] : [s, null, null, null]
    }),
  }
}

// Where the NBA number was priced, and where that came from — nba/post.py's
// _game_venue, in the reader's own time zone like every time on this site.
function nbaVenue(r) {
  const tm = r.team, op = r.opponent
  if (r.venue_source === 'schedule') {
    const [home, away] = r.venue === 'home' ? [tm, op] : [op, tm]
    const when = startLabel(r.tipoff)
    return `${away} @ ${home}${when ? ` · ${when}` : ''} — from the schedule`
  }
  if (r.venue === 'neutral') {
    return r.venue_source === 'chosen' ? 'Neutral court — your choice'
      : 'Neutral court — not on the schedule; set the venue for home court'
        + (typeof r.hca_pts === 'number' ? ` (worth ${r.hca_pts.toFixed(1)} pts)` : '')
  }
  return `${tm} ${r.venue === 'home' ? 'at home' : 'on the road'} — your choice`
}

function nflGameText(r) {
  const when = startLabel(r.kickoff)
  const at = r.home ? (r.home === r.team ? `${r.opponent} @ ${r.team}` : `${r.team} @ ${r.opponent}`)
    : (r.matchup || `${r.team} vs ${r.opponent}`)
  return `${at}${when ? ` · ${when}` : ''}`
}

// A CLUB, AS A TILE. The picker is the system's own: a native select laid over
// the tile, so a tap opens the iOS wheel with every club on it (see Select for
// why a native control) while the tile is what the reader sees. Without
// options it is a fact, not a choice — the NFL opponent comes off the schedule.
function TeamTile({ label, abbr, sub, sport, options, onChange,
                    emptyHint = 'tap to choose', emptyIcon = '+' }) {
  const filled = !!abbr
  return (
    <div style={{
      flex: 1, minWidth: 0, position: 'relative', padding: '14px 10px',
      borderRadius: T.r2, textAlign: 'center',
      background: filled ? 'rgba(255,255,255,0.035)' : options ? 'transparent' : 'rgba(255,255,255,0.02)',
      border: filled ? `1px solid ${T.glassLine}`
        : `${options ? '1.5px' : '1px'} dashed ${T.glassLine}`,
    }}>
      {filled ? (
        <div style={{ display: 'flex', justifyContent: 'center' }}>
          <TeamMark abbr={abbr} size={52} sport={sport} />
        </div>
      ) : (
        <div style={{
          width: 52, height: 52, borderRadius: 26, margin: '0 auto',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          border: options ? `1.5px dashed ${T.glassLine}` : 'none',
          color: T.muted2, fontSize: options ? 24 : 22,
        }}>{emptyIcon}</div>
      )}
      <div style={{ fontSize: 14, fontWeight: 700, marginTop: 8, lineHeight: 1.25,
                    color: filled ? T.white : T.muted }}>{filled ? abbr : label}</div>
      <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2, whiteSpace: 'nowrap',
                    overflow: 'hidden', textOverflow: 'ellipsis' }}>
        {filled ? sub || '' : emptyHint}
      </div>
      {options ? (
        <select aria-label={label} value={abbr || ''} onChange={e => onChange(e.target.value)}
                style={{ position: 'absolute', inset: 0, width: '100%', height: '100%',
                         opacity: 0, cursor: 'pointer', fontSize: 16 }}>
          <option value="" disabled>{`Choose the ${label.toLowerCase()}…`}</option>
          {options.map(o => (
            <option key={o.value} value={o.value}
                    style={{ background: '#111', color: '#fff' }}>{o.label}</option>
          ))}
        </select>
      ) : null}
    </div>
  )
}

// The VS medallion, which swaps the two sides once both are picked.
function SwapMedallion({ can, onSwap }) {
  return (
    <button type="button" onClick={onSwap} disabled={!can}
            aria-label="Swap the two teams" title={can ? 'Swap sides' : undefined}
            style={{
              alignSelf: 'center', flexShrink: 0, width: 34, height: 34,
              borderRadius: 17, padding: 0, display: 'flex', alignItems: 'center',
              justifyContent: 'center', background: 'rgba(255,255,255,0.05)',
              border: `1px solid ${can ? `${T.green}55` : T.glassLine}`,
              fontFamily: T.cond, fontWeight: 800, fontSize: can ? 16 : 12,
              letterSpacing: 0.6, color: can ? T.green : T.muted,
              cursor: can ? 'pointer' : 'default', WebkitTapHighlightColor: 'transparent',
            }}>{can ? '⇄' : 'VS'}</button>
  )
}

function RunButton({ on, onClick, children }) {
  return (
    <button onClick={onClick} disabled={!on} style={{
      width: '100%', minHeight: 54, borderRadius: T.r2,
      border: on ? 'none' : `1px dashed ${T.glassLine}`,
      background: on
        ? grad(G.cta) : 'transparent',
      color: on ? '#04240f' : T.muted2,
      fontFamily: T.cond, fontWeight: 800, fontSize: 17, letterSpacing: 1.2,
      textTransform: 'uppercase',
      cursor: on ? 'pointer' : 'default', marginTop: T.s4,
      boxShadow: on ? `0 10px 30px ${T.green}3D` : 'none',
    }}>{children}</button>
  )
}

function SlateRetry({ icon, onRetry }) {
  return (
    <div style={{ textAlign: 'center', paddingBottom: T.s4 }}>
      <Empty icon={icon} title="Could not load the teams"
             hint="The connection dropped before the clubs arrived." />
      <button onClick={onRetry} style={{
        minHeight: 42, padding: '0 22px', borderRadius: 999, cursor: 'pointer',
        border: `1px solid ${T.glassLine}`, background: 'rgba(255,255,255,0.04)',
        color: T.white, fontFamily: T.cond, fontWeight: 800, fontSize: 13.5,
        letterSpacing: 1, textTransform: 'uppercase',
      }}>Try again</button>
    </div>
  )
}

// VerdictHead for clubs: the crest and name, a line under them, the other crest.
function GameHead({ sport, team, opp, name, sub }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
      <TeamMark abbr={team} size={44} sport={sport} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 19,
                      color: T.white, lineHeight: 1.1, whiteSpace: 'nowrap',
                      overflow: 'hidden', textOverflow: 'ellipsis' }}>{name || team}</div>
        <div style={{ fontSize: 11.5, color: T.muted2, marginTop: 2, whiteSpace: 'nowrap',
                      overflow: 'hidden', textOverflow: 'ellipsis' }}>{sub}</div>
      </div>
      <TeamMark abbr={opp} size={34} sport={sport} />
    </div>
  )
}

// The headline of a team verdict — SpreadVerdict's and MatchVerdict's block:
// what is asked, the chance as the big number, its badge, the working under
// it, and the ring.
function BigVerdict({ label, value, badge, tone, rgb, sub, ring }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: T.s3, marginTop: T.s4 }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11.5,
                      letterSpacing: 1.6, textTransform: 'uppercase',
                      color: T.muted2 }}>{label}</div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, marginTop: 2,
                      flexWrap: 'wrap' }}>
          <Num value={value} decimals={0} suffix="%" style={{
            fontSize: 'clamp(46px, 13vw, 62px)', fontWeight: 800,
            color: T.white, lineHeight: 1, letterSpacing: -2.5,
            fontVariantNumeric: 'tabular-nums' }} />
          <span style={{
            fontFamily: T.cond, fontWeight: 800, fontSize: 18,
            letterSpacing: 1, color: tone, padding: '3px 10px',
            borderRadius: 8, background: `rgba(${rgb},0.14)`,
            border: `1px solid rgba(${rgb},0.34)`, whiteSpace: 'nowrap',
          }}>{badge}</span>
        </div>
        <div style={{ fontSize: 12, color: T.muted, marginTop: 8 }}>{sub}</div>
      </div>
      {typeof value === 'number' && (
        <Ring pct={value} size={92} stroke={8} tone={tone} delay={0.15}>
          <Num value={value} decimals={0} style={{ fontSize: 22,
            fontWeight: 800, color: T.white, lineHeight: 1 }} />
          <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 9,
                         letterSpacing: 1.2, color: T.muted2,
                         marginTop: 2 }}>{ring}</span>
        </Ring>
      )}
    </div>
  )
}

function VerdictNote({ children }) {
  return (
    <div style={{ fontSize: 11.5, color: T.muted2, lineHeight: 1.5, marginTop: T.s3 }}>
      {children}
    </div>
  )
}

const NBA_GAME_NOTE = '⚠️ Team ratings only — tonight\'s injury report, rest and recent '
  + 'trades are not in this number.'
const NFL_MARKET_NOTE = 'From the posted spread and total — a reading aid, not an edge. '
  + 'The edge is in the player props.'

// /nbaspread: the chance `team` covers, the push on a whole number, what
// covering takes in points, and the margin it all comes from.
function NbaSpreadVerdict({ res, spread }) {
  const tm = res.team, op = res.opponent
  const row = spread == null ? null : (res.covers || []).find(r => r[0] === spread)
  const has = !!row && typeof row[1] === 'number'
  const pc = has ? row[1] * 100 : null
  const pp = has ? row[2] * 100 : 0
  const po = has ? row[3] * 100 : null
  const covers = has && pc >= po
  const tone = !has ? T.muted2 : covers ? T.green : T.red
  const rgb = !has ? '107,107,107' : covers ? '0,230,118' : '255,68,68'
  const m = res.margin || 0
  // Spell out what covering REQUIRES in points — the card's rule in Discord.
  let rule = null
  if (spread != null) {
    const whole = Number.isInteger(spread), n = Math.trunc(Math.abs(spread))
    const maxLoss = whole ? n - 1 : n
    const need = spread < 0 ? `winning by ${n + 1}+`
      : maxLoss > 0 ? `losing by ${maxLoss} or fewer, or winning outright` : 'winning outright'
    rule = `Covering ${lineText(spread)} means ${need}.`
      + (whole ? ` A ${n}-point ${tm} ${spread < 0 ? 'win' : 'loss'} is a push.` : '')
  }
  const pw = (res.p_win || 0) * 100
  return (
    <Verdict rgb={rgb}>
      <GameHead sport="nba" team={tm} opp={op} name={res.team_name}
                sub={`vs ${res.opponent_name || op}`} />
      <div style={{ fontSize: 11.5, color: T.muted2, marginTop: 10, lineHeight: 1.45 }}>
        {nbaVenue(res)}
      </div>
      <BigVerdict label={spread == null ? 'Point spread' : `Point spread · ${tm} ${lineText(spread)}`}
                  value={pc} tone={tone} rgb={rgb} ring="COVER"
                  badge={!has ? 'ENTER SPREAD' : covers ? 'COVERS' : 'NO COVER'}
                  sub={<>projected margin{' '}
                    <b style={{ color: T.white }}>
                      {tm} {m >= 0 ? 'wins' : 'loses'} by {Math.abs(m).toFixed(1)}
                    </b></>} />
      {rule && (
        <div style={{ fontSize: 12, color: T.muted, marginTop: 8, fontStyle: 'italic' }}>{rule}</div>
      )}
      <VerdictStats cells={[
        has ? [`${op} ${lineText(-spread)}`, `${po.toFixed(0)}%`, T.white, po] : null,
        has && pp > 0 ? ['Push', `${pp.toFixed(0)}%`, T.muted, null] : null,
        ['Win prob', `${pw.toFixed(0)}%`, T.white, pw],
        ['Projected', typeof res.pts_team === 'number' && typeof res.pts_opp === 'number'
          ? `${res.pts_team.toFixed(0)}–${res.pts_opp.toFixed(0)}` : '—', T.white, null],
      ]} />
      <VerdictNote>{NBA_GAME_NOTE}</VerdictNote>
    </Verdict>
  )
}

// The book's price against the model, when the member typed one. A single
// price cannot be de-vigged, so the book's chance keeps its margin and the
// panel says so — /nbamoneyline's "Against" field.
function EdgePanel({ team, odds, pWin }) {
  const imp = impliedProb(odds)
  if (imp == null) return null
  const edge = (pWin - imp) * 100
  const up = edge > 0
  return (
    <div style={{ marginTop: T.s3, padding: '12px 14px', borderRadius: T.r2,
                  background: up ? 'rgba(0,230,118,0.06)' : 'rgba(255,255,255,0.03)',
                  border: `1px solid ${up ? 'rgba(0,230,118,0.3)' : T.glassLine}` }}>
      <div style={capLabel}>Against {team} {priceText(odds)}</div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: T.s2, marginTop: 8 }}>
        {[['Book', `${(imp * 100).toFixed(1)}%`, T.white],
          ['Model', `${(pWin * 100).toFixed(1)}%`, T.white],
          ['Edge', `${up ? '+' : ''}${edge.toFixed(1)} pts`, up ? T.green : T.red]].map(([k, v, c]) => (
          <div key={k}>
            <div style={{ ...capLabel, fontSize: 9.5 }}>{k}</div>
            <div style={{ ...bigNum, fontSize: 19, color: c, marginTop: 3 }}>{v}</div>
          </div>
        ))}
      </div>
      <div style={{ fontSize: 11, color: T.muted2, marginTop: 8, lineHeight: 1.45 }}>
        {up ? 'The model is above the price.' : 'The price already asks more than the model gives.'}
        {' '}The book's chance keeps its margin — one price cannot be de-vigged.
      </div>
    </div>
  )
}

// /nbamoneyline: each side's chance to win and the price that breaks even on it.
function NbaMoneylineVerdict({ res, odds }) {
  const tm = res.team, op = res.opponent
  const pw = (res.p_win || 0) * 100, po = 100 - pw
  const fav = pw >= 50
  const tone = fav ? T.green : T.red
  const rgb = fav ? '0,230,118' : '255,68,68'
  const m = res.margin || 0
  return (
    <Verdict rgb={rgb}>
      <GameHead sport="nba" team={tm} opp={op} name={res.team_name}
                sub={`vs ${res.opponent_name || op}`} />
      <div style={{ fontSize: 11.5, color: T.muted2, marginTop: 10, lineHeight: 1.45 }}>
        {nbaVenue(res)}
      </div>
      <BigVerdict label={`To win · ${tm}`} value={pw} tone={tone} rgb={rgb} ring="WIN"
                  badge={fav ? 'FAVOURED' : 'UNDERDOG'}
                  sub={<>fair price <b style={{ color: T.white }}>{priceText(res.fair_team)}</b></>} />
      <VerdictStats cells={[
        [`${op} wins`, `${po.toFixed(0)}%`, T.white, po],
        [`${op} fair`, priceText(res.fair_opp), T.muted, null],
        [`${tm} margin`, `${m > 0 ? '+' : ''}${m.toFixed(1)}`, T.white, null],
        ['Total', typeof res.total === 'number' ? res.total.toFixed(0) : '—', T.white, null],
      ]} />
      {odds != null && <EdgePanel team={tm} odds={odds} pWin={res.p_win || 0} />}
      <VerdictNote>
        The fair price is the one that breaks even at that chance. {NBA_GAME_NOTE}
      </VerdictNote>
    </Verdict>
  )
}

// The two clubs across the top of an evidence card.
function TeamMatchup({ sport, team, opp, teamName, oppName }) {
  const side = (abbr, name, right) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0,
                  flexDirection: right ? 'row-reverse' : 'row' }}>
      <TeamMark abbr={abbr} size={36} sport={sport} />
      <div style={{ minWidth: 0, textAlign: right ? 'right' : 'left' }}>
        <div style={{ fontWeight: 800, fontSize: 14, color: T.white, lineHeight: 1.15 }}>{abbr}</div>
        <div style={{ fontSize: 10.5, color: T.muted2, marginTop: 2, overflow: 'hidden',
                      textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{name}</div>
      </div>
    </div>
  )
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr auto 1fr', alignItems: 'center',
                  gap: 10, marginBottom: 14 }}>
      {side(team, teamName, false)}
      <span style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 11, letterSpacing: 1, color: T.muted2,
                     width: 30, height: 30, borderRadius: 15, display: 'flex', alignItems: 'center',
                     justifyContent: 'center', border: `1px solid ${T.glassLine}`,
                     background: 'rgba(255,255,255,0.03)' }}>VS</span>
      {side(opp, oppName, true)}
    </div>
  )
}

// /nbaspread's "Where it comes from", as head-to-head rows: offence and
// defence per 100 possessions and pace, each with its rank of 30. THE BARS ARE
// THE RANK (1st = full): the ratings sit within a few points of one another
// and would draw as two equal bars.
function TeamRatingsCard({ res }) {
  const tm = res.team, op = res.opponent
  const a = res.team_ratings || {}, b = res.opp_ratings || {}
  const side = (r, k) => {
    const rank = r[`${k}_rank`]
    return { text: typeof r[k] === 'number' ? r[k].toFixed(1) : '—', sub: ordinal(rank),
             raw: typeof rank === 'number' ? ((31 - rank) / 30) * 100 : null, kind: 'pct' }
  }
  const played = (r) => ({ text: String(r.games ?? 0), sub: r.games === 1 ? 'game' : 'games' })
  const hca = res.hca || 0
  const prior = Math.max(a.prior_weight || 0, b.prior_weight || 0)
  return (
    <EvidenceCard title="Where it comes from"
                  footer="Per 100 possessions · ranks of 30: 1st = most scored / fewest allowed / fastest">
      <TeamMatchup sport="nba" team={tm} opp={op} teamName={res.team_name} oppName={res.opponent_name} />
      <DuelRow label="Offense" a={side(a, 'ortg')} b={side(b, 'ortg')} dir={1} />
      <DuelRow label="Defense" a={side(a, 'drtg')} b={side(b, 'drtg')} dir={1} delay={0.04} />
      <DuelRow label="Pace" a={side(a, 'pace')} b={side(b, 'pace')} delay={0.08} />
      <DuelRow label="This season" a={played(a)} b={played(b)} />
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 12 }}>
        <Tag lit={!!hca}>{hca ? `Home court ${Math.abs(hca).toFixed(1)} pts to ${hca > 0 ? tm : op}`
                              : 'Home court: none (neutral)'}</Tag>
        <Tag>{`Game pace ${typeof res.pace === 'number' ? res.pace.toFixed(1) : '—'} possessions`}</Tag>
        <Tag>{prior > 0 ? `Last season counts as ${prior} more games` : 'This season only'}</Tag>
      </div>
    </EvidenceCard>
  )
}

// The NBA Spread and Moneyline modes. Two clubs (the team model can price any
// pairing, as /nbaspread can), where it is played, and the spread or the
// book's price. Picking a game off the schedule fills the pair.
function NbaGameProjections({ mode }) {
  const m = mode === 'moneyline' ? 'moneyline' : 'spread'
  const [slate, setSlate] = useState(null)     // null = still asking
  const [tick, setTick] = useState(0)
  const [team, setTeam] = useState('')
  const [opp, setOpp] = useState('')
  const [venue, setVenue] = useState('')       // '' = read it off the schedule
  const [spread, setSpread] = useState('')
  const [odds, setOdds] = useState('')
  const [busy, setBusy] = useState(false)
  const [ans, setAns] = useState(null)         // { key, res } | { key, err }
  const slowLeft = useSlowMode()

  useEffect(() => {
    let alive = true
    fetchNbaSlate()
      .then(d => { if (alive) setSlate(d || { available: false }) })
      .catch(() => { if (alive) setSlate({ failed: true }) })
    return () => { alive = false }
  }, [tick])
  const retry = () => { setSlate(null); setTick(t => t + 1) }

  const names = useMemo(() => Object.fromEntries((slate?.teams || []).map(t => [t.abbr, t.name])),
                        [slate])
  const teamOptions = useMemo(() => (slate?.teams || []).map(t => (
    { value: t.abbr, label: `${t.name} (${t.abbr})` })), [slate])
  const games = slate?.games || []
  const gameKey = (g) => `${g.away}@${g.home}`
  const picked = games.find(g => (g.away === team && g.home === opp)
                                 || (g.home === team && g.away === opp))

  // An answer shows only under the question it answers; the same game asked
  // from the other bench reads off its mirror image.
  const key = JSON.stringify([team, opp, venue])
  const flipped = JSON.stringify([opp, team, flipVenue(venue)])
  const res = useMemo(() => (ans?.res && ans.key === key ? ans.res
    : ans?.res && ans.key === flipped ? mirrorGame(ans.res) : null), [ans, key, flipped])
  const err = ans?.key === key ? ans.err : null

  const sp = spread === '' ? NaN : halfPoint(spread)
  const spOk = Number.isFinite(sp) && sp !== 0 && Math.abs(sp) <= 40
  const od = odds === '' || odds === '-' ? null : Number(odds)
  const odOk = od == null || (Number.isFinite(od) && Math.abs(od) >= 100)
  const ready = !!team && !!opp && team !== opp && (m === 'spread' ? spOk : odOk)
  const missing = !team ? 'Pick a team' : !opp ? 'Pick the opponent'
    : team === opp ? 'Pick two different teams'
    : m === 'spread' ? (spread === '' ? 'Enter the point spread' : 'Spread: -40 to 40, not 0')
    : 'Odds: 100 or more either way'
  const fresh = !!res
  const on = ready && !busy && !fresh && !(slowLeft > 0)

  const pickGame = (k) => {
    const g = games.find(x => gameKey(x) === k)
    if (!g) return
    setTeam(g.away); setOpp(g.home); setVenue(''); setSpread(''); setOdds('')
  }
  const swap = () => {
    if (!team || !opp) return
    setTeam(opp); setOpp(team); setVenue(flipVenue); setSpread(flipLine); setOdds('')
  }

  const run = async () => {
    if (!ready || busy || fresh || slowRemaining() > 0) return
    slowStart()
    const asked = key
    setBusy(true)
    try {
      const d = await projectNbaGame({ team, opponent: opp, ...(venue ? { venue } : {}) },
                                     { manual: true })
      if (!d || d.available === false) setAns({ key: asked, err: 'NBA pricing is not available right now.' })
      else if (d.error) setAns({ key: asked, err: d.error })
      else setAns({ key: asked, res: d })
    } catch (e) {
      // A failed request costs no wait; the server's own 429 restarts it.
      if (!slowFromError(e)) slowClear()
      setAns({ key: asked, err: e?.response?.data?.detail || e?.message || 'Projection failed' })
    } finally { setBusy(false) }
  }

  if (slate?.available === false) {
    return <Empty icon="🏀" title="NBA pricing unavailable"
                  hint="This deploy does not carry the NBA model. The board and
                        player pages still work." />
  }
  if (slate?.failed) return <SlateRetry icon="🏀" onRetry={retry} />
  if (!slate) return <Card style={{ padding: 24, textAlign: 'center' }}><Spinner /></Card>

  const side = team || 'the team'
  return (
    <>
      <Card style={{ padding: 16, background: T.card, boxShadow: 'none', marginBottom: T.s3 }}>
        {games.length ? (
          <div style={{ marginBottom: T.s3 }}>
            <Select value={picked ? gameKey(picked) : ''} onChange={pickGame} inline bare
                    options={[{ value: '', label: 'Pick a game from the schedule…' },
                              ...games.map(g => ({ value: gameKey(g),
                                label: `${g.away} @ ${g.home}${startLabel(g.tipoff) ? ` · ${startLabel(g.tipoff)}` : ''}` }))]} />
          </div>
        ) : null}

        <div style={{ display: 'flex', alignItems: 'stretch', gap: T.s2 }}>
          <TeamTile label="Team" sport="nba" abbr={team} sub={names[team]}
                    options={teamOptions} onChange={setTeam} />
          <SwapMedallion can={!!team && !!opp} onSwap={swap} />
          <TeamTile label="Opponent" sport="nba" abbr={opp} sub={names[opp]}
                    options={teamOptions} onChange={setOpp} />
        </div>

        <div style={{ height: 1, background: T.glassLine, margin: `${T.s3}px 0` }} />

        <div style={{ display: 'flex', gap: T.s3, alignItems: 'center' }}>
          {m === 'spread' ? (
            <NumField label="POINT SPREAD" value={spread} onChange={setSpread}
                      placeholder="-4.5" signed width={132} />
          ) : (
            <NumField label="ODDS · OPTIONAL" value={odds} onChange={setOdds}
                      placeholder="-150" signed width={132} />
          )}
          <span style={{ color: T.muted2, fontSize: 11.5, lineHeight: 1.45, flex: 1, minWidth: 0 }}>
            {m === 'spread'
              ? `Negative lays points, positive receives — from ${side}'s side.`
              : `The book's American odds for ${side}, to read the edge against. Leave it empty for the fair price alone.`}
          </span>
        </div>

        <div style={{ marginTop: T.s3 }}>
          <Select label="Venue" value={venue} onChange={setVenue} inline
                  options={[{ value: '', label: 'From the schedule' },
                            { value: 'home', label: `${team || 'Team'} at home` },
                            { value: 'away', label: `${team || 'Team'} on the road` },
                            { value: 'neutral', label: 'Neutral court' }]} />
        </div>

        <RunButton on={on} onClick={run}>
          {busy ? 'Projecting…' : fresh ? (ready ? 'Answered below' : missing)
            : slowLeft > 0 ? `Slow mode · ${fmtWait(slowLeft)}` : ready ? 'Run projection' : missing}
        </RunButton>
        {!busy && !fresh && <SlowNote left={slowLeft} />}
      </Card>

      {busy && (
        <Card style={{ padding: 24, textAlign: 'center' }}>
          <Spinner />
        </Card>
      )}

      {err && !busy && <Empty title="Could not project" hint={String(err)} />}

      {res && !busy && (
        <>
          {m === 'spread'
            ? <NbaSpreadVerdict res={res} spread={spOk ? sp : null} />
            : <NbaMoneylineVerdict res={res} odds={odOk ? od : null} />}
          <TeamRatingsCard res={res} />
          <div style={{ fontSize: 10.5, color: T.muted2, textAlign: 'center', marginTop: 14 }}>
            Baseline · Model projections, not betting advice
          </div>
        </>
      )}
    </>
  )
}

// /nflspread: the chance `team` covers a handicap, Normal around the market's
// own margin — about 50% at the posted number BY CONSTRUCTION, which the card
// says rather than dressing it up.
function NflSpreadVerdict({ res, spread }) {
  const tm = res.team, op = res.opponent
  const row = spread == null ? null : (res.covers || []).find(r => r[0] === spread)
  const has = !!row && typeof row[1] === 'number'
  const pc = has ? row[1] * 100 : null
  const covers = has && pc >= 50
  const tone = !has ? T.muted2 : covers ? T.green : T.red
  const rgb = !has ? '107,107,107' : covers ? '0,230,118' : '255,68,68'
  const em = res.expected_margin || 0
  const wp = (res.win_prob || 0) * 100
  return (
    <Verdict rgb={rgb}>
      <GameHead sport="nfl" team={tm} opp={op} name={res.team_name} sub={nflGameText(res)} />
      <BigVerdict label={spread == null ? 'Handicap' : `Handicap · ${tm} ${lineText(spread)}`}
                  value={pc} tone={tone} rgb={rgb} ring="COVER"
                  badge={!has ? 'ENTER SPREAD' : covers ? 'COVERS' : 'NO COVER'}
                  sub={<>the market has{' '}
                    <b style={{ color: T.white }}>
                      {tm} {em >= 0 ? 'winning' : 'losing'} by {Math.abs(em).toFixed(1)}
                    </b></>} />
      <VerdictStats cells={[
        has ? [`${op} ${lineText(-spread)}`, `${(100 - pc).toFixed(0)}%`, T.white, 100 - pc] : null,
        ['Market spread', lineText(res.spread), T.white, null],
        ['Win prob', `${wp.toFixed(0)}%`, T.white, wp],
        ['Total', typeof res.total === 'number' ? String(res.total) : '—', T.white, null],
      ]} />
      <VerdictNote>
        Normal around the market's margin with sd {res.margin_sd} (measured on 5,431
        games), so the posted number reads about 50% by construction. {NFL_MARKET_NOTE}
      </VerdictNote>
    </Verdict>
  )
}

// /nflgame: the market's spread as each side's chance to win, the price that
// breaks even on it, and the score the spread and total imply.
function NflMoneylineVerdict({ res }) {
  const tm = res.team, op = res.opponent
  const wp = (res.win_prob || 0) * 100
  const fav = wp >= 50
  const tone = fav ? T.green : T.red
  const rgb = fav ? '0,230,118' : '255,68,68'
  return (
    <Verdict rgb={rgb}>
      <GameHead sport="nfl" team={tm} opp={op} name={res.team_name} sub={nflGameText(res)} />
      <BigVerdict label={`To win · ${tm} · from the market`} value={wp} tone={tone} rgb={rgb}
                  ring="WIN" badge={fav ? 'FAVOURED' : 'UNDERDOG'}
                  sub={<>fair price <b style={{ color: T.white }}>{priceText(res.fair_team)}</b></>} />
      <VerdictStats cells={[
        [`${op} wins`, `${(100 - wp).toFixed(0)}%`, T.white, 100 - wp],
        [`${op} fair`, priceText(res.fair_opp), T.muted, null],
        ['Projected', typeof res.proj_for === 'number' && typeof res.proj_against === 'number'
          ? `${res.proj_for.toFixed(1)}–${res.proj_against.toFixed(1)}` : '—', T.white, null],
        ['Market', `${lineText(res.spread)}${typeof res.total === 'number' ? ` · ${res.total}` : ''}`,
         T.muted, null],
      ]} />
      <VerdictNote>{NFL_MARKET_NOTE}</VerdictNote>
    </Verdict>
  )
}

// The NFL Spread and Moneyline modes. ONE club, as on the Prop mode: the
// opponent, the kick-off and the market's line are facts off the week's
// schedule, shown the moment the team is picked.
function NflGameProjections({ mode }) {
  const m = mode === 'moneyline' ? 'moneyline' : 'spread'
  const [slate, setSlate] = useState(null)
  const [tick, setTick] = useState(0)
  const [team, setTeam] = useState('')
  const [spread, setSpread] = useState('')     // the handicap, from team's side
  const [busy, setBusy] = useState(false)
  const [ans, setAns] = useState(null)
  const slowLeft = useSlowMode()

  useEffect(() => {
    let alive = true
    fetchNflSlate()
      .then(d => { if (alive) setSlate(d || { ready: false }) })
      .catch(() => { if (alive) setSlate({ failed: true }) })
    return () => { alive = false }
  }, [tick])
  const retry = () => { setSlate(null); setTick(t => t + 1) }

  // Every club with a game this week, in kick-off order; every club when the
  // schedule could not be read, so the picker is never empty.
  const options = useMemo(() => {
    const gs = slate?.games || []
    const names = Object.fromEntries((slate?.teams || []).map(t => [t.abbr, t.name]))
    if (!gs.length) return (slate?.teams || []).map(t => ({ value: t.abbr, label: `${t.name} (${t.abbr})` }))
    const out = [], seen = new Set()
    for (const g of gs) {
      const when = startLabel(g.kickoff)
      for (const [t, o, at] of [[g.away, g.home, '@'], [g.home, g.away, 'vs']]) {
        if (seen.has(t)) continue
        seen.add(t)
        out.push({ value: t, label: `${names[t] || t} ${at} ${o}${when ? ` · ${when}` : ''}` })
      }
    }
    return out
  }, [slate])
  const names = useMemo(() => Object.fromEntries((slate?.teams || []).map(t => [t.abbr, t.name])),
                        [slate])
  // Soonest first, as the backend's lookup takes it: the team's NEXT game.
  const next = team ? (slate?.games || []).find(g => g.home === team || g.away === team) : null
  const opp = next ? (next.home === team ? next.away : next.home) : ''
  const mkt = next && typeof next.spread_home === 'number'
    ? (next.home === team ? next.spread_home : -next.spread_home) : null

  const res = ans?.key === team ? ans.res : null
  const err = ans?.key === team ? ans.err : null
  const sp = spread === '' ? NaN : halfPoint(spread)
  const spOk = Number.isFinite(sp) && sp !== 0 && Math.abs(sp) <= 30
  const ready = !!team && (m === 'moneyline' || spOk)
  const missing = !team ? 'Pick a team'
    : spread === '' ? 'Enter the handicap' : 'Handicap: -30 to 30, not 0'
  const fresh = !!res
  const on = ready && !busy && !fresh && !(slowLeft > 0)

  const run = async () => {
    if (!ready || busy || fresh || slowRemaining() > 0) return
    slowStart()
    const asked = team
    setBusy(true)
    try {
      const d = await projectNflGame({ team }, { manual: true })
      if (!d || d.ready === false) setAns({ key: asked, err: 'NFL pricing is not available right now.' })
      else if (d.error) setAns({ key: asked, err: d.error })
      else setAns({ key: asked, res: d })
    } catch (e) {
      // A failed request costs no wait; the server's own 429 restarts it.
      if (!slowFromError(e)) slowClear()
      setAns({ key: asked, err: e?.response?.data?.detail || e?.message || 'Projection failed' })
    } finally { setBusy(false) }
  }

  if (slate?.ready === false) {
    return <Empty icon="🏈" title="NFL pricing unavailable"
                  hint="This deploy does not carry the NFL model. The board and
                        player pages still work." />
  }
  if (slate?.failed) return <SlateRetry icon="🏈" onRetry={retry} />
  if (!slate) return <Card style={{ padding: 24, textAlign: 'center' }}><Spinner /></Card>

  return (
    <>
      <Card style={{ padding: 16, background: T.card, boxShadow: 'none', marginBottom: T.s3 }}>
        <div style={{ display: 'flex', alignItems: 'stretch', gap: T.s2 }}>
          <TeamTile label="Team" sport="nfl" abbr={team} sub={names[team]}
                    options={options} onChange={setTeam} />
          <TeamTile label="Opponent" sport="nfl" abbr={opp} sub={names[opp]}
                    emptyIcon="🏈" emptyHint="from the schedule" />
        </div>
        {team && (
          <div style={{ marginTop: 10, fontSize: 11.5, color: T.muted2, textAlign: 'center',
                        lineHeight: 1.45 }}>
            {next
              ? <>{next.away} @ {next.home}{startLabel(next.kickoff) ? ` · ${startLabel(next.kickoff)}` : ''}
                  {' · '}{mkt != null ? <>market <b style={{ color: T.white }}>{team} {lineText(mkt)}</b></>
                                       : 'no spread posted yet'}
                  {typeof next.total === 'number' ? ` · total ${next.total}` : ''}</>
              : 'No game for this team on the week\'s schedule.'}
          </div>
        )}

        <div style={{ height: 1, background: T.glassLine, margin: `${T.s3}px 0` }} />

        {m === 'spread' ? (
          <div style={{ display: 'flex', gap: T.s3, alignItems: 'center' }}>
            <NumField label="HANDICAP" value={spread} onChange={setSpread}
                      placeholder="-3.5" signed width={132} />
            <span style={{ color: T.muted2, fontSize: 11.5, lineHeight: 1.45, flex: 1, minWidth: 0 }}>
              Negative lays points, positive receives — from {team || 'the team'}'s side.
            </span>
          </div>
        ) : (
          <div style={{ color: T.muted2, fontSize: 12, lineHeight: 1.5 }}>
            No line needed. This turns the market's spread into each side's chance to
            win and the price that breaks even on it.
          </div>
        )}

        <RunButton on={on} onClick={run}>
          {busy ? 'Projecting…' : fresh ? (ready ? 'Answered below' : missing)
            : slowLeft > 0 ? `Slow mode · ${fmtWait(slowLeft)}` : ready ? 'Run projection' : missing}
        </RunButton>
        {!busy && !fresh && <SlowNote left={slowLeft} />}
      </Card>

      {busy && (
        <Card style={{ padding: 24, textAlign: 'center' }}>
          <Spinner />
        </Card>
      )}

      {err && !busy && <Empty title="Could not project" hint={String(err)} />}

      {res && !busy && (
        <>
          {m === 'spread'
            ? <NflSpreadVerdict res={res} spread={spOk ? sp : null} />
            : <NflMoneylineVerdict res={res} />}
          <div style={{ fontSize: 10.5, color: T.muted2, textAlign: 'center', marginTop: 14 }}>
            Baseline · Market readings, not betting advice
          </div>
        </>
      )}
    </>
  )
}

// ── NFL AND NBA: PROP / SPREAD / MONEYLINE ───────────────────────────────────
// The Prop builder stays mounted while another mode shows, and Spread and
// Moneyline mount on their first visit and stay, so switching modes keeps
// what was typed and answered. A board tap is always a prop: a new hand-off
// stamp returns the screen to Prop, set during render rather than in an
// effect so the tap's own render already shows it.
function NflProjections({ prefill }) {
  const [mode, setMode] = useState('prop')
  const [teamOpened, setTeamOpened] = useState(false)
  const [tapSeen, setTapSeen] = useState(prefill?._at)
  if (prefill?.sport === 'nfl' && prefill._at !== tapSeen) {
    setTapSeen(prefill._at); setMode('prop')
  }
  const pick = (k) => { setMode(k); if (k !== 'prop') setTeamOpened(true) }
  return (
    <>
      <GlassTabs value={mode} onChange={pick} style={{ marginBottom: T.s3 }}
                 options={TEAM_MODES} />
      <div style={{ display: mode === 'prop' ? 'block' : 'none' }}>
        <NflPropProjections prefill={prefill} />
      </div>
      {teamOpened && (
        <div style={{ display: mode === 'prop' ? 'none' : 'block' }}>
          <NflGameProjections mode={mode} />
        </div>
      )}
    </>
  )
}

function NbaProjections({ prefill }) {
  const [mode, setMode] = useState('prop')
  const [teamOpened, setTeamOpened] = useState(false)
  const [tapSeen, setTapSeen] = useState(prefill?._at)
  if (prefill?.sport === 'nba' && prefill._at !== tapSeen) {
    setTapSeen(prefill._at); setMode('prop')
  }
  const pick = (k) => { setMode(k); if (k !== 'prop') setTeamOpened(true) }
  return (
    <>
      <GlassTabs value={mode} onChange={pick} style={{ marginBottom: T.s3 }}
                 options={TEAM_MODES} />
      <div style={{ display: mode === 'prop' ? 'block' : 'none' }}>
        <NbaPropProjections prefill={prefill} />
      </div>
      {teamOpened && (
        <div style={{ display: mode === 'prop' ? 'none' : 'block' }}>
          <NbaGameProjections mode={mode} />
        </div>
      )}
    </>
  )
}


// ── THE TENNIS PROP RESULT, IN THE NEW FORMAT (website revamp, 2026-10-21) ───
// The prop page's header tiles and hit chart for a projection priced here: our
// number against the line, his recent matches on the surface as bars, and the
// two lines named on the chart. `children` (the Serve & return card) sits
// between the two (operator, 2026-10-29: "serve and return should be shown
// before last 5 bar graphs").
// THE QUESTION, FOLDED (the app's 1.3 QueryBar). Once a projection has run,
// the matchup form folds into this one bar — who, what and where, and Edit —
// so the answer starts near the top of the screen instead of under a full
// form, and the projection card fits on the screen with it.
function QueryBar({ names, title, sub, busy, onEdit }) {
  return (
    <div style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 10, minHeight: 58,
                  padding: '10px 12px 10px 16px', borderRadius: 14, border: `1px solid ${T.glassLine}`,
                  background: 'rgba(140,160,255,0.045)', overflow: 'hidden', marginBottom: T.s3 }}>
      <span style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: grad(G.over, 180) }} />
      <span style={{ display: 'flex', flexShrink: 0 }}>
        {names.filter(Boolean).slice(0, 2).map((n, i) => (
          <span key={n} style={{ marginLeft: i ? -12 : 0, borderRadius: '50%', padding: 2,
                                 background: i ? T.violet : T.green, display: 'flex' }}>
            <PlayerPhoto name={n} size={32} ring={false} sport="tennis" />
          </span>
        ))}
      </span>
      <span style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontFamily: T.cond, fontWeight: 800, fontSize: 16, color: T.white, whiteSpace: 'nowrap',
                      overflow: 'hidden', textOverflow: 'ellipsis' }}>{title}</div>
        <div style={{ color: T.muted, fontSize: 12, marginTop: 1, whiteSpace: 'nowrap', overflow: 'hidden',
                      textOverflow: 'ellipsis' }}>{sub}</div>
      </span>
      {busy ? <Spinner size={18} /> : (
        <button onClick={onEdit} style={{
          flexShrink: 0, minHeight: 34, padding: '0 14px', borderRadius: 999, cursor: 'pointer',
          border: `1px solid ${T.cyan}77`, background: `${T.cyan}14`, color: T.cyan, fontFamily: T.cond,
          fontWeight: 800, fontSize: 13, letterSpacing: 1, textTransform: 'uppercase',
        }}>Edit</button>
      )}
    </div>
  )
}

function TennisPropResult({ res, player, opponent, surface, court, prop, ln, proj, lean, hist, children }) {
  const [range, setRange] = useState('L10')
  const tone = lean === 'OVER' ? T.green : lean === 'UNDER' ? T.red : T.muted2
  const games = (hist?.games || []).filter(g => typeof g.value === 'number')
  const pick = range === 'L5' ? games.slice(0, 5) : games.slice(0, 10)
  const rate = (vals) => (vals.length && !isNaN(ln) ? { o: vals.filter(v => v > ln).length, n: vals.length } : null)
  const r5 = rate(games.slice(0, 5).map(g => g.value))
  const r10 = rate(games.slice(0, 10).map(g => g.value))
  const avg10 = games.length ? games.slice(0, 10).reduce((a, g) => a + g.value, 0) / Math.min(10, games.length) : null
  const shown = pick.slice().reverse().map(g => {
    const [, m, d] = String(g.date || '').split('-')
    return { value: g.value, date: g.date, matchup: `vs ${g.opponent || ''}`,
             label: m ? `${Number(m)}/${Number(d)}` : '', sub: String(g.opponent || '').split(' ').pop() }
  })
  const pct = (r) => (r ? Math.round((r.o / r.n) * 100) : null)
  const pTone = (p) => (p == null ? T.muted2 : p >= 60 ? T.green : p <= 40 ? T.red : T.white)
  // THE PROJECTION CARD (the app's 1.3 card): the whole read on one screen —
  // the number against the line, the edge and confidence, the hit rates, the
  // last ten on this surface, each player's first three serve & return rows
  // for the prop (the rows Discord prints), the win probability and the
  // expected sets. The full comparison is the Serve & return card below.
  const withPct = (r) => (r ? { ...r, pct: pct(r) } : null)
  const lastName = (n) => String(n || '').trim().split(/\s+/).slice(-1)[0] || n
  const [pr, or0] = res ? statRows(prop, res, surface) : [[], []]
  const keyRow = (r) => ({ label: r.label, text: r.text, accent: /^Proj\./.test(r.label) })
  const facts = []
  if (typeof res?.p1_win_prob === 'number') {
    facts.push({ k: 'Win prob', v: `${Math.round(res.p1_win_prob)}%`, tone: res.p1_win_prob >= 50 ? T.green : T.red })
  }
  if (typeof res?.expected_sets === 'number') facts.push({ k: 'Exp. sets', v: res.expected_sets.toFixed(2) })
  return (
    <>
      <ProjectionCard sport="tennis" player={player.name}
                      sub={[player.tour, `vs ${opponent.name}`, surface, court].filter(Boolean).join(' · ')}
                      propLabel={prop} proj={proj} line={isNaN(ln) ? null : ln} lineLabel="Your line" lean={lean}
                      conf={typeof res?.confidence === 'number' ? res.confidence : null}
                      wins={[{ label: `L5 ${surface}`, rate: withPct(r5) }, { label: `L10 ${surface}`, rate: withPct(r10) }]}
                      avg={{ label: `Avg ${surface}`, value: avg10 }}
                      games={games.slice(0, 10).reverse()} gamesWord={`on ${surface}`}
                      keyStats={res ? { left: { name: lastName(player.name), rows: pr.slice(0, 3).map(keyRow) },
                                        right: { name: lastName(opponent.name), rows: or0.slice(0, 3).map(keyRow) } } : null}
                      facts={facts} />
      {children}
      <div style={flatPanel}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8, flexWrap: 'wrap' }}>
          <span style={{ fontFamily: T.cond, fontWeight: 700, fontSize: 11, letterSpacing: 1.2,
                         textTransform: 'uppercase', color: T.muted2 }}>{shortProp(prop)} · last matches on {surface}</span>
          <span style={{ flex: 1 }} />
          {[['L5', r5], ['L10', r10]].map(([k, r]) => (
            <button key={k} onClick={() => setRange(k)} disabled={!r} style={{
              padding: '4px 10px', borderRadius: 8, cursor: r ? 'pointer' : 'default', textAlign: 'center',
              border: `1px solid ${range === k ? T.glassLineHi : 'transparent'}`,
              background: range === k ? 'rgba(255,255,255,0.08)' : 'transparent',
            }}>
              <div style={{ fontSize: 10.5, color: T.muted2, fontWeight: 600 }}>{k}</div>
              <div style={{ fontSize: 13, fontWeight: 800, color: pTone(pct(r)) }}>{r ? `${pct(r)}%` : '—'}</div>
            </button>
          ))}
        </div>
        {hist ? <HitChart games={shown} line={isNaN(ln) ? null : ln} proj={proj} projTone={tone} />
          : <div style={{ display: 'flex', justifyContent: 'center', padding: 30 }}><Spinner /></div>}
        {hist?.season?.n ? (
          <div style={{ color: T.muted, fontSize: 12, marginTop: 6 }}>
            Last {hist.season.n} on {surface}: over {ln} in <b style={{ color: T.white }}>{hist.season.over} of {hist.season.n}</b>
          </div>
        ) : null}
      </div>
    </>
  )
}

export default function ProjectionsTab({ prefill, sport: sportProp, setSport: setSportProp }) {
  const wide = useIsWide()
  const [tour, setTour] = useState('ATP')
  // THE SPORT IS SHARED with the other tabs when the shell passes it, so
  // switching to NFL on the board keeps the projection tool on NFL. Falls
  // back to its own state when mounted alone.
  const [sportLocal, setSportLocal] = useState('tennis')
  const sport = sportProp ?? sportLocal
  const setSport = setSportProp ?? setSportLocal
  const [player, setPlayer] = useState(null)
  const [opponent, setOpponent] = useState(null)
  // PROP_TYPES holds {key, short, history} objects — state is the KEY string.
  const [prop, setProp] = useState(PROP_TYPES[0].key)
  const [surface, setSurface] = useState('Hard')
  // '' = generic, matching the bot's court=None. Court names are
  // surface-specific, so switching surface must clear it or the request
  // carries a clay venue on a hard-court projection.
  const [court, setCourt] = useState('')
  // The raw tournament string a handed-over or scheduled court was resolved
  // FROM (FREEZE_LOG 28). The picker shows the venue name, and the name drops
  // the draw: a qualifying event's "…, Qualifying" resolves to the main
  // event's venue, while the bot reads `qualifying` off the raw string.
  const [courtFrom, setCourtFrom] = useState({ value: '', raw: '' })

  const tournamentConfig = useTournamentConfig()
  // Declared after `court` because the options include it: a handoff can carry
  // a venue string the list does not spell the same way (see the prefill
  // effect), and a select whose value matches no option silently displays its
  // first one — "Generic" — while the request carries the real venue. The
  // transient option makes the picker show what will be sent.
  const courtOptions = useMemo(() => {
    const list = tournamentConfig?.[tour]?.[surface] || []
    const opts = [{ value: '', label: 'Generic (no venue)' }]
      .concat(list.map(c => ({ value: c.name, label: c.name })))
    if (court && !opts.some(o => o.value === court)) {
      opts.push({ value: court, label: court })
    }
    return opts
  }, [tournamentConfig, tour, surface, court])
  // Courts are TOUR-specific as well as surface-specific. COURTS_BY_SURFACE —
  // which this used — is labelled "legacy flat list (backward compat)" in
  // constants.js and has no tour dimension, so selecting WTA still offered
  // Vienna, Basel and ATP Finals Turin: men's events a woman cannot play.
  // The tour-split map is the real one, and every name in it exists in the
  // backend's COURT_CPR, so these resolve rather than silently falling back to
  // generic. It is FETCHED (see useTournamentConfig) so this picker and the
  // bot's cannot drift apart again.
  const [line, setLine] = useState('')
  // Which tile the one shared search panel is filling.
  const [picking, setPicking] = useState(null)
  const [mode, setMode] = useState('prop')   // prop | spread | match
  const [spread, setSpread] = useState('')
  // set when a board tap has populated the form; cleared once it runs
  const [autoRun, setAutoRun] = useState(false)
  // Which board tap filled the form (its _at stamp). Each tap re-checks the
  // scheduled match, and its auto-run waits for that check (FREEZE_LOG 28).
  const [handoff, setHandoff] = useState(0)
  // Names the ONE thing still missing, in the order a reader fills them.
  const missingLabel = !player ? 'Add a player'
    : !opponent ? 'Add an opponent'
    : mode === 'prop' && !line ? 'Enter the book line'
    : mode === 'spread' && !spread ? 'Enter the game spread'
    : 'Run projection'
  const [busy, setBusy] = useState(false)
  const slowLeft = useSlowMode()
  // Held raw, and shown as `res` / `err` / `hist` only while the form still
  // asks the question they answer — see askKey below (FREEZE_LOG 28).
  const [resRaw, setRes] = useState(null)
  const [histRaw, setHist] = useState(null)
  const [errRaw, setErr] = useState(null)
  const [answeredFor, setAnsweredFor] = useState(null)
  // The form folds into a bar while an answer (or a run) is on screen, until
  // Edit opens it again (1.3, QueryBar).
  const [editing, setEditing] = useState(false)

  // Clearing a selection must clear the ANSWER TOO. A verdict card is built
  // entirely from the two players it was run for — it prints their names and
  // their photos — so leaving one on screen after a player is removed is both
  // wrong (it describes a matchup that is no longer selected) and fatal: the
  // card reads player.name, and player is now null.
  //
  // That is the crash. Run an ATP projection, switch to WTA, press × on one of
  // the ATP players, and the whole app goes down on a null dereference.
  const clearResult = () => { setRes(null); setHist(null); setErr(null) }
  const clearPlayer = () => { setPlayer(null); clearResult() }
  const clearOpponent = () => { setOpponent(null); clearResult() }

  // SWITCHING TOUR CLEARS BOTH PLAYERS. An ATP player cannot be part of a WTA
  // matchup, so leaving them selected offers a projection that cannot be run
  // and, worse, one that LOOKS runnable.
  const switchTour = (t) => {
    if (t === tour) return
    setTour(t); setCourt(''); setPicking(null)
    setPlayer(null); setOpponent(null); clearResult()
  }

  // Readiness follows the MODE. A match question needs no line at all, and
  // gating that screen on a number it never uses would be asking for input to
  // throw away.
  const num = (v) => v !== '' && !isNaN(Number(v))
  // ── ARRIVED FROM A BOARD TAP ─────────────────────────────────────────────
  // The board already knows the matchup, the surface, the prop and the line —
  // and, because it priced the row, the resolved player ids. Re-typing all of
  // that is the step people abandon, so it is filled in and run for them.
  // Keyed on prefill._at so tapping the SAME prop twice re-runs.
  useEffect(() => {
    if (prefill?.sport === 'nfl' || prefill?.sport === 'nba') { setSport(prefill.sport); return }
    if (!prefill || prefill.sport !== 'tennis') return
    setSport('tennis')
    setMode('prop')
    if (prefill.tour) setTour(prefill.tour)
    if (prefill.surface) setSurface(prefill.surface)
    // RESOLVED TO A PICKER NAME, not copied. The board and the pick log carry
    // the slate's own string ("Shanghai, China"); the picker's options are
    // the backend's venue names ("Shanghai Masters"). Setting the raw string
    // matched no option, so the select silently showed Generic on every
    // handoff (operator, 2026-10-08). Resolved against the tour and surface
    // being handed over — the state values are still last run's here.
    // A venue the picker does not list is still sent AS GIVEN, never as
    // Generic: the backend resolves the slate's own string to its pace index
    // and recognises the player's matches at that event from it, which an
    // empty court throws away. The picker shows the string as a transient
    // option (see courtOptions) so what is sent is what is shown.
    const handed = resolveCourtName(prefill.court, tournamentConfig,
                                    prefill.tour || tour, prefill.surface || surface)
                   || prefill.court || ''
    setCourt(handed)
    setCourtFrom({ value: handed, raw: prefill.court || '' })
    if (prefill.prop) setProp(prefill.prop)
    if (prefill.line != null) setLine(String(prefill.line))
    setPlayer(prefill.playerId
      ? { id: prefill.playerId, name: prefill.player, tour: prefill.tour }
      : null)
    setOpponent(prefill.opponentId
      ? { id: prefill.opponentId, name: prefill.opponent, tour: prefill.tour }
      : null)
    setRes(null); setErr(null); setHist(null)
    // Only auto-run when the ids came through. Without them the form still
    // arrives filled, the reader picks the players, and nothing fires a
    // projection against someone we guessed at.
    setAutoRun(Boolean(prefill.playerId && prefill.opponentId))
    setHandoff(prefill._at)
    setEditing(false)
  }, [prefill?._at])   // eslint-disable-line react-hooks/exhaustive-deps

  // ── THE SURFACE COMES FROM THE MATCH, NOT FROM THE PICKER ────────────────
  // This screen let the surface chip be whatever it was last set to, and then
  // projected on it. Pick Samsonova vs Kostyuk while the chip still says Clay
  // and you get 2.3 UNDER on a match that is actually being played on hard in
  // Guadalajara, where the model says 6.4 OVER. Same prop, same line, two
  // opposite calls — and the board was right, because the board has always
  // taken the surface from the scheduled match rather than from a control.
  //
  // So take it from the same place. The chips stay, because asking "what would
  // this be on clay" is a real question, but they start at reality instead of
  // at whatever the last question happened to be. Runs once per matchup per
  // board tap (a new tap is a new question), so a deliberate change afterwards
  // sticks.
  const [scheduled, setScheduled] = useState(null)
  // The last check (pair + tap) that FINISHED, found or not (FREEZE_LOG 28).
  const [checkedFor, setCheckedFor] = useState(null)
  const pairKey = player?.id && opponent?.id ? `${player.id}|${opponent.id}` : ''
  const checkKey = pairKey ? `${pairKey}|${handoff}` : ''
  // A scheduled match only ever describes the pair it was fetched for.
  const sched = scheduled?.pair === pairKey ? scheduled : null

  // ── PRICED THE BOT'S WAY (FREEZE_LOG 28) ─────────────────────────────────
  // pick_of_day._evaluate sends the scheduled match's surface and tournament,
  // `qualifying` read off that tournament string, and `indoor` ONLY when the
  // scheduled match says TRUE — omitted otherwise, so the backend falls back
  // to its hand-checked indoor list. This screen sent neither flag. The
  // indoor flag holds only while the form still prices the scheduled surface
  // and venue: a what-if at another court is not that court's roof.
  const courtRaw = court && court === courtFrom.value ? courtFrom.raw : court
  const qualifying = /qualif/i.test(courtRaw)
  const indoor = sched?.indoor === true && court === sched.court
    && (!sched.surface || sched.surface === surface)

  // ── AN ANSWER IS SHOWN ONLY UNDER ITS OWN QUESTION (FREEZE_LOG 28) ────────
  // A board tap used to auto-run before the check below finished, so a number
  // priced on the handed-over surface could land after the check had
  // corrected it and sit under the corrected surface. An answer, error or
  // game log whose matchup, surface, court or venue flags no longer match the
  // form is dropped rather than displayed.
  const askKey = JSON.stringify([pairKey, player?.tour || tour, surface, court,
                                 indoor, qualifying])
  const res = answeredFor === askKey ? resRaw : null
  const err = answeredFor === askKey ? errRaw : null
  const hist = histRaw?.asked === askKey ? histRaw : null

  useEffect(() => {
    if (sport !== 'tennis' || !checkKey) return undefined
    // Already aligned for this pair and tap (e.g. back from the NFL tab).
    if (scheduled?.key === checkKey) return undefined
    let alive = true
    fetchNextMatch(String(player.id), player.tour || tour)
      .then((nm) => {
        if (!alive) return
        // Only trust it when it is THIS matchup — the endpoint answers with the
        // player's next match, which after a withdrawal may be someone else.
        if (nm && String(nm.opponent_id || '') === String(opponent.id)) {
          const t = player.tour || tour
          const sf = nm.surface || surface
          // THE SCHEDULED MATCH'S OWN VENUE, resolved for its own surface and
          // sent AS GIVEN when the picker does not list it — the backend
          // resolves Sofascore's names itself (FREEZE_LOG 28). This kept the
          // court on screen whenever nothing resolved, so a Challenger went
          // out on the handed-over court, or as Generic. With no venue named
          // at all, a changed surface re-resolves the court on screen for the
          // new surface (cleared if nothing resolves there) — never a court
          // left over from the other surface.
          let venue = resolveCourtName(nm.tournament, tournamentConfig, t, sf)
                      || nm.tournament || ''
          let raw = nm.tournament || ''
          if (!venue) {
            venue = sf === surface ? court
              : resolveCourtName(courtRaw, tournamentConfig, t, sf)
            raw = courtRaw
          }
          setScheduled({ key: checkKey, pair: pairKey, surface: nm.surface || '',
                         tournament: nm.tournament || '', indoor: nm.indoor,
                         court: venue, start: nm.start_timestamp })
          if (sf !== surface) {
            setSurface(sf)
            clearResult()   // whatever is on screen was computed on the wrong court
          }
          setCourt(venue)
          setCourtFrom({ value: venue, raw })
        }
        setCheckedFor(checkKey)
      })
      // Leave the picker as the reader left it, but the check is over.
      .catch(() => { if (alive) setCheckedFor(checkKey) })
    return () => { alive = false }
  }, [sport, checkKey])   // eslint-disable-line react-hooks/exhaustive-deps

  const ready = !!player && !!opponent && (
    mode === 'prop' ? (!!prop && num(line))
    : mode === 'spread' ? num(spread)
    : true)

  // `manual` is the Run button (slow mode, operator 2026-10-22); the auto-run
  // below is a card's hand-off and is never held.
  const run = async (manual = false) => {
    if (!ready || busy) return
    // A tap answers a pending board hand-off too; left set, the auto-run would
    // fire again once the scheduled-match check finished (FREEZE_LOG 28).
    setAutoRun(false)
    setEditing(false)
    const asked = askKey
    setBusy(true); setErr(null); setRes(null); setHist(null)
    const ln = Number(line)
    try {
      const data = await calcProp({
        player_id: String(player.id), opponent_id: String(opponent.id),
        player_name: player.name, opponent_name: opponent.name,
        tour: player.tour || tour, surface, court,
        // The bot's two venue flags, derived above (FREEZE_LOG 28).
        qualifying,
        ...(indoor ? { indoor: true } : {}),
        // The scheduled start of THIS pair's match, as the bot sends it — the
        // backend reads it for its schedule and weather readings only.
        ...(typeof sched?.start === 'number' && sched.start
          ? { start_timestamp: sched.start } : {}),
        // Total Games is the family the match and spread answers settle on, so
        // those modes ask for it and read the match-level fields off the same
        // response rather than inventing a second call.
        prop_type: mode === 'prop' ? prop : 'Total Games',
        prop_line: mode === 'prop' ? ln : 0,
        ...(mode === 'spread' ? { spread: Number(spread) } : {}),
      }, { manual })
      setRes(data)
      setAnsweredFor(asked)
      // The game log is what turns a number into something you can argue with,
      // so it is fetched alongside rather than behind another tap.
      // Only some props have an over/under log — PROP_TYPES.history says which.
      if (mode === 'prop' && PROP_TYPES.find(p => p.key === prop)?.history) {
        fetchHistory(String(player.id), player.tour || tour, prop, surface, ln)
          .then(h => setHist({
            ...hitStrip(h, ln),
            // The per-game rows and the season counts drive the chart and the
            // window row; hitStrip alone flattens both away.
            games: Array.isArray(h?.last10) ? h.last10 : [],
            season: { over: h?.over, under: h?.under, push: h?.push,
                      n: h?.player_matches },
            asked,   // shown only beside the answer it belongs to (FREEZE_LOG 28)
          }))
          .catch(() => {})
      }
    } catch (e) {
      // A failed request costs no wait; the server's own 429 restarts it.
      if (!slowFromError(e) && manual) slowClear()
      setErr(e?.response?.data?.detail || e?.message || 'Projection failed')
      setAnsweredFor(asked)
    } finally {
      setBusy(false)
    }
  }
  const on = ready && !busy && !(slowLeft > 0)
  const runManual = () => {
    if (!ready || busy || slowRemaining() > 0) return
    slowStart()
    run(true)
  }

  const proj = typeof res?.model_projection === 'number' ? res.model_projection : null
  const ln = Number(line)
  const edge = proj != null && !isNaN(ln) ? Math.round((proj - ln) * 10) / 10 : null
  // The lean is the SIGN OF THE EDGE unless the backend states one — the
  // scenario-mixture props (Fantasy Score, Games Won, Break Points) take their
  // lean from P(over), not from mean-vs-line, and that answer wins.
  const lean = (res?.lean || (edge == null ? null : edge > 0 ? 'OVER' : edge < 0 ? 'UNDER' : null))

  // AFTER run(), NOT BEFORE IT. `run` is a const arrow function, so referencing
  // it from an effect declared above it sits in the temporal dead zone — the
  // same shape as the 'w' before initialization crash, which is why
  // no-use-before-define is enabled. It happens to work because effects run
  // after render, and that is exactly the kind of accident that breaks later.
  //
  // AND NOT BEFORE THE SCHEDULED-MATCH CHECK FOR THIS PAIR AND TAP HAS
  // FINISHED, found or not (FREEZE_LOG 28), so the number a tap opens on is
  // priced on the scheduled surface and court, as the bot prices it. `busy`
  // is watched too, so a tap that lands mid-run still runs once it ends.
  const checkDone = !!checkKey
    && (checkedFor === checkKey || scheduled?.key === checkKey)
  useEffect(() => {
    if (autoRun && ready && !busy && checkDone) { setAutoRun(false); run() }
  }, [autoRun, ready, busy, checkDone])   // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div style={{ padding: '0 0 90px' }}>
      <h1 style={{ margin: '0 0 2px', fontFamily: T.font, fontWeight: 800, fontSize: wide ? 26 : 22,
                   color: T.white, letterSpacing: -0.3 }}>Projections</h1>
      <div style={{ color: T.muted, fontSize: 13, marginBottom: 12 }}>Price any player, prop and line.</div>

      {wide ? null : (
        <GlassTabs value={sport} onChange={setSport} style={{ marginBottom: T.s2 }}
                   options={SPORT_TABS} />
      )}

      {sport === 'nfl' ? <NflProjections prefill={prefill} />
       : sport === 'nba' ? <NbaProjections prefill={prefill} /> : (
      <>
      <GlassTabs value={mode} onChange={setMode} style={{ marginBottom: T.s3 }}
                 options={[{ key: 'prop', label: 'Prop' },
                           { key: 'spread', label: 'Spread' },
                           { key: 'match', label: 'Match' }]} />

      {/* ── THE MATCHUP BUILDER ──────────────────────────────────────────
          This was eight controls stacked down the page — tour, player,
          opponent, prop, surface, court, line, button — each full width, each
          with its own section label, so setting up one projection meant
          scrolling a form. It is ONE question ("price this matchup"), so it is
          now one card: the two players side by side across a VS, and the
          settings on a single row beneath them.
          1.3: FOLDED INTO ONE BAR while an answer is on screen (QueryBar). */}
      {!editing && player && opponent && (busy || res) ? (
        <QueryBar names={[player.name, opponent.name]}
                  title={`${String(player.name).split(' ').slice(-1)[0]} vs ${String(opponent.name).split(' ').slice(-1)[0]}`}
                  sub={[mode === 'prop' ? `${prop} ${line}` : mode === 'spread' ? `Spread ${spread}` : 'Match',
                        surface, court].filter(Boolean).join(' · ')}
                  busy={busy} onEdit={() => setEditing(true)} />
      ) : (
      <Card style={{ padding: 16, background: T.card, boxShadow: 'none', marginBottom: T.s3 }}>
        <GlassTabs value={tour} style={{ marginBottom: T.s3 }}
                   onChange={switchTour}
                   options={[{ key: 'ATP', label: 'ATP' },
                             { key: 'WTA', label: 'WTA' }]} />

        <div style={{ display: 'flex', alignItems: 'stretch', gap: T.s2 }}>
          <PlayerTile label="Player" value={player}
                      active={picking === 'player'}
                      onActivate={() => setPicking('player')}
                      onClear={clearPlayer} />
          {/* The VS medallion. Two inputs with a word between them is a form;
              this is the thing a matchup actually looks like. */}
          <div style={{
            alignSelf: 'center', flexShrink: 0, width: 34, height: 34,
            borderRadius: 17, display: 'flex', alignItems: 'center',
            justifyContent: 'center', background: 'rgba(255,255,255,0.05)',
            border: `1px solid ${T.glassLine}`, fontFamily: T.cond,
            fontWeight: 800, fontSize: 12, letterSpacing: 0.6, color: T.muted,
          }}>VS</div>
          <PlayerTile label="Opponent" value={opponent}
                      active={picking === 'opponent'}
                      onActivate={() => setPicking('opponent')}
                      onClear={clearOpponent} />
        </div>

        {picking ? (
          <PlayerSearchPanel
            label={picking === 'player' ? 'Player' : 'Opponent'}
            tour={tour}
            onCancel={() => setPicking(null)}
            onPick={p => {
              if (picking === 'player') {
                setPlayer(p)
                // Not switchTour: that clears both players, and this fires
                // BECAUSE one was just chosen.
                if (p.tour && p.tour !== tour) { setTour(p.tour); setCourt('') }
              } else setOpponent(p)
              setPicking(null)
            }} />
        ) : null}

        <div style={{ height: 1, background: T.glassLine, margin: `${T.s3}px 0` }} />

        {/* ── WHAT WE ARE PRICING ────────────────────────────────────────
            One statement, not two labelled fields — and it CHANGES WITH THE
            MODE. A spread mode showing a prop dropdown, or a match mode asking
            for a line the answer never uses, is asking for input to throw
            away. */}
        {mode === 'prop' ? (
          <div style={{ display: 'flex', gap: T.s2, alignItems: 'stretch' }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <Select value={prop} onChange={setProp} inline bare
                      options={PROP_TYPES.map(p => ({ value: p.key, label: p.short }))} />
            </div>
            <NumField label="LINE" value={line} onChange={setLine}
                      placeholder="4.5" />
          </div>
        ) : mode === 'spread' ? (
          <div style={{ display: 'flex', gap: T.s3, alignItems: 'center' }}>
            <NumField label="GAMES SPREAD" value={spread} onChange={setSpread}
                      placeholder="-4.5" signed width={132} />
            <span style={{ color: T.muted2, fontSize: 11.5, lineHeight: 1.45,
                           flex: 1, minWidth: 0 }}>
              Negative lays games, positive receives — from{' '}
              {player ? player.name.split(' ').slice(-1)[0] : 'the player'}'s
              side.
            </span>
          </div>
        ) : (
          <div style={{ color: T.muted2, fontSize: 12, lineHeight: 1.5 }}>
            No line needed. This prices the match itself — who wins, how long it
            runs, and how close it should be.
          </div>
        )}

        <div style={{ marginTop: T.s3 }}>
          <div style={{ display: 'flex', gap: 6, marginBottom: T.s2,
                        flexWrap: 'wrap' }}>
            {SURFACES.map(sf => (
              <Chip key={sf} active={surface === sf}
                    onClick={() => { setSurface(sf); setCourt('') }}>{sf}</Chip>
            ))}
          </div>
          <Select value={court} onChange={setCourt} inline bare
                  options={courtOptions} />
          {/* SAY WHAT THE MATCH ACTUALLY IS. The surface drives the projection
              harder than anything else on this screen, and a chip that silently
              disagrees with the scheduled court produces a confident number for
              a match that is not being played. */}
          {sched?.surface && (
            <div style={{ marginTop: 6, fontSize: 11.5, lineHeight: 1.45,
                          color: sched.surface === surface ? T.muted2 : T.amber }}>
              {sched.surface === surface
                ? <>Scheduled: {sched.surface}{sched.tournament ? ` · ${sched.tournament}` : ''}</>
                : <>⚠ This match is scheduled on <strong>{sched.surface}</strong>
                    {sched.tournament ? ` · ${sched.tournament}` : ''} — you are
                    projecting it on {surface}.</>}
            </div>
          )}
        </div>

        <button onClick={runManual} disabled={!on} style={{
          width: '100%', minHeight: 54, borderRadius: T.r2,
          border: on ? 'none' : `1px dashed ${T.glassLine}`,
          background: on
            ? grad(G.cta) : 'transparent',
          color: on ? '#04240f' : T.muted2,
          fontFamily: T.cond, fontWeight: 800, fontSize: 17, letterSpacing: 1.2,
          textTransform: 'uppercase',
          cursor: on ? 'pointer' : 'default',
          marginTop: T.s4,
          boxShadow: on ? `0 10px 30px ${T.green}3D` : 'none',
          transition: 'background 200ms ease, box-shadow 200ms ease',
        }}>
          {busy ? 'Projecting…' : slowLeft > 0 ? `Slow mode · ${fmtWait(slowLeft)}`
            : ready ? 'Run projection' : missingLabel}
        </button>
        {!busy && <SlowNote left={slowLeft} />}
      </Card>
      )}

      {busy && (
        <Card style={{ padding: 24, textAlign: 'center' }}>
          <Spinner />
          <div style={{ color: T.muted2, fontSize: 12, marginTop: 10 }}>
            A player we have not seen today can take a minute to pull.
          </div>
        </Card>
      )}

      {err && !busy && <Empty title="Could not project" hint={String(err)} />}

      {res && !busy && player && opponent && (
        <>
          {mode === 'spread' ? (
            <SpreadVerdict res={res} spread={spread} player={player}
                           opponent={opponent} surface={surface} court={court} />
          ) : mode === 'match' ? (
            <MatchVerdict res={res} player={player} opponent={opponent}
                          surface={surface} court={court} />
          ) : (
          <>
          {/* The evidence behind the number — the same rows Discord shows —
              between the verdict and the bar chart. PROP ONLY: a serve/return
              table under a match verdict is evidence for a question that
              verdict did not answer. */}
          <TennisPropResult res={res} player={player} opponent={opponent} surface={surface} court={court}
                            prop={prop} ln={ln} proj={proj} edge={edge} lean={lean} hist={hist}>
            <StatBlock prop={prop} res={res} surface={surface}
                       playerName={player?.name || 'Player'}
                       opponentName={opponent?.name || 'Opponent'} />
          </TennisPropResult>
          </>
          )}

          {/* Ratings, market, schedule and conditions — in every mode, since
              they describe the match rather than one prop. */}
          <MatchContext ctx={res.match_context}
                        playerName={player?.name || 'Player'}
                        opponentName={opponent?.name || 'Opponent'} />

          {res.explanation && (
            <EvidenceCard title="The read" accent={G.brand}>
              <div style={{ fontSize: 13, color: T.muted, lineHeight: 1.5 }}>{res.explanation}</div>
            </EvidenceCard>
          )}

          <div style={{ fontSize: 10.5, color: T.muted2, textAlign: 'center', marginTop: 14 }}>
            Baseline · Model projections, not betting advice
          </div>
        </>
      )}

      {!res && !busy && !err && (
        <Empty title="Pick a matchup"
               hint="Choose both players, a prop and the book line." />
      )}
      </>
      )}
    </div>
  )
}
