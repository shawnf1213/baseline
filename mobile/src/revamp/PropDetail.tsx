// The prop page (iOS 1.4; frontend/src/revamp/PropDetail.jsx): the chart
// against the line, every book's price with EV, the alternates, the line's
// movement per book, what stands out, the game log — plus My Picks and
// "Full projection →", which hands the prop to the Project screen.
import { useEffect, useMemo, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import Svg, { Line as SvgLine, Path, Text as SvgText } from 'react-native-svg'
import { HitChart } from '@/components/HitChart'
import type { PropGame } from '@/lib/propdata'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { bookMeta, fetchBooksProp, fmtAm, fmtLine, implied, leadSide, pct, pickId, startLabel } from './data'
import { chanceOf, insightsFor, orderedBooks, toPrefill } from './logic'
import { BookDot, Glass, HitBars, Pills, RevRing, Section, SideSwitch, SideTag } from './ui'
import { Face } from './chrome'
import { LEAN, tint, useTheme } from './sportTheme'
import { useRevamp } from './state'

function Movement({ history, now }: { history: Record<string, any[]>; now: number }) {
  const [w, setW] = useState(0)
  const books = Object.keys(history || {}).filter(b => (history[b] || []).length)
  if (!books.length) {
    return <Text style={s.muted}>No moves recorded yet: each change in a book's line or price is kept from the moment we first read it.</Text>
  }
  const all = books.flatMap(b => history[b])
  const t0 = Math.min(...all.map(r => r.ts)), t1 = Math.max(now || 0, ...all.map(r => r.ts))
  const lo = Math.min(...all.map(r => r.line)), hi = Math.max(...all.map(r => r.line))
  const H = 130, P = 22
  const x = (t: number) => P + ((t - t0) / Math.max(1, t1 - t0)) * (w - 2 * P)
  const y = (v: number) => (hi === lo ? H / 2 : H - P - ((v - lo) / (hi - lo)) * (H - 2 * P))
  return (
    <View>
      <View onLayout={e => setW(e.nativeEvent.layout.width)} style={{ height: H }}>
        {w > 0 ? (
          <Svg width={w} height={H}>
            {[...new Set([lo, hi])].map(v => (
              <SvgLine key={v} x1={P} x2={w - P} y1={y(v)} y2={y(v)} stroke="rgba(255,255,255,0.07)" />
            ))}
            {[...new Set([lo, hi])].map(v => (
              <SvgText key={`t${v}`} x={2} y={y(v) + 4} fill={T.muted2} fontSize={10}>{fmtLine(v)}</SvgText>
            ))}
            {books.map(b => {
              const pts = history[b]
              let d = `M ${x(pts[0].ts)} ${y(pts[0].line)}`
              for (let i = 1; i < pts.length; i++) d += ` H ${x(pts[i].ts)} V ${y(pts[i].line)}`
              d += ` H ${x(t1)}`
              return <Path key={b} d={d} fill="none" stroke={bookMeta(b).color} strokeWidth={2.2} opacity={0.9} />
            })}
          </Svg>
        ) : null}
      </View>
      <View style={{ gap: 6, marginTop: 6 }}>
        {books.map(b => {
          const pts = history[b], a = pts[0], z = pts[pts.length - 1]
          return (
            <View key={b} style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <BookDot book={b} size={18} />
              <Text style={[s.small, { width: 74, color: T.muted }]}>{bookMeta(b).label}</Text>
              <Text style={s.small}>{fmtLine(a.line)} → <Text style={{ fontFamily: F.bodySemi }}>{fmtLine(z.line)}</Text>
                <Text style={{ color: T.muted }}> ({fmtAm(z.over)}/{fmtAm(z.under)})</Text></Text>
              <Text style={[s.small, { marginLeft: 'auto', color: T.muted2 }]}>{pts.length - 1} move{pts.length === 2 ? '' : 's'}</Text>
            </View>
          )
        })}
      </View>
    </View>
  )
}

export function PropDetail({ feedRow, siblings }: { feedRow: any; siblings: any[] }) {
  const th = useTheme()
  const { closeProp, openProp, togglePick, slip, project, prefs, modelFor } = useRevamp()
  const propKey = `${feedRow.sport}|${feedRow.player_key}|${feedRow.market}`
  // The feed row draws the page at once; the prop's own read adds the
  // alternates, the last 20 games and the line's movement.
  const [st, setSt] = useState<{ key: string | null; data: any; row: any; at: number }>({ key: null, data: null, row: null, at: 0 })
  const hist = st.key === propKey ? st.data : null
  const row = st.key === propKey && st.row ? { ...feedRow, ...st.row } : feedRow
  const [sidePick, setSidePick] = useState<{ key: string; side: 'over' | 'under' | null }>({ key: propKey, side: null })
  const side = (sidePick.key === propKey && sidePick.side) || leadSide(row)
  const [win, setWin] = useState('l20')
  useEffect(() => {
    const ac = new AbortController()
    fetchBooksProp(feedRow.sport, feedRow.player, feedRow.market, ac.signal)
      .then(d => setSt({ key: propKey, data: d?.history || {}, row: d?.row || null, at: Date.now() / 1000 }))
      .catch(() => { if (!ac.signal.aborted) setSt({ key: propKey, data: {}, row: null, at: Date.now() / 1000 }) })
    return () => ac.abort()
  }, [feedRow.sport, feedRow.player, feedRow.market, propKey])

  const o = row.ours
  const books = orderedBooks(row, prefs?.books)
  const games: PropGame[] = useMemo(() => {
    const g = row.hits?.games || []
    const n = win === 'l5' ? 5 : win === 'l10' ? 10 : 20
    return g.slice(0, n).reverse().map((x: any) => ({
      value: Number(x.value), label: x.label || '', sub: `${x.home === false ? '@' : 'vs'} ${x.opponent || ''}`.trim(),
      date: x.label || '', matchup: x.opponent || '', season: '',
    }))
  }, [row.hits, win])
  const alts = useMemo(() => {
    const m = new Map<number, any>()
    for (const [b, e] of Object.entries<any>(row.books || {})) {
      const list = [...(e.alts || []), ...(e.line != null ? [{ line: e.line, over: e.over, under: e.under, kind: e.kind }] : [])]
      for (const a of list) {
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
  const confLabel = ({ conf: 'CONF', fair: 'FAIR %', book: 'NO-VIG %', form: 'FORM %' } as Record<string, string>)[chance?.src || ''] || 'FAIR %'
  const matchup = row.away && row.home ? `${row.away} @ ${row.home}` : row.opponent ? `vs ${row.opponent}` : ''
  const picked = slip.some(x => pickId(x) === pickId({ ...row, side }))
  // the classic tool for tennis / NBA / NFL; a new sport's model where it is
  // live for this market (FREEZE_LOG 108)
  const mdl = modelFor(row.sport)
  const prefill = toPrefill(row) || (mdl && mdl.markets.some(m => m.key === row.market) ? {
    sport: row.sport, player: row.player, market: row.market,
    line: String(row.ours?.line ?? row.line ?? ''), opponent: row.ours?.opponent || row.opponent || '',
    team: row.team || '' } : null)

  return (
    <View>
      <Pressable onPress={() => { tap(); closeProp() }} hitSlop={8} style={{ paddingVertical: 4, marginBottom: 8 }}>
        <Text style={{ fontFamily: F.bodySemi, color: T.muted, fontSize: 14 }}>‹ Back</Text>
      </Pressable>

      <Glass style={{ padding: 16, overflow: 'hidden' }} glow={th.primary}>
        <View style={{ flexDirection: 'row', gap: 14, alignItems: 'center' }}>
          <Face sport={row.sport} name={row.player} size={62} />
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={s.heroName}>{row.player}</Text>
            <Text style={s.heroMeta}>{[row.team, matchup, startLabel(row.start)].filter(Boolean).join(' · ')}</Text>
          </View>
          <RevRing value={conf} label={confLabel} size={68} />
        </View>
        {siblings.length > 1 ? (
          <View style={{ marginTop: 14 }}>
            <Pills size="sm" value={row.market} onChange={k => { const n = siblings.find(x => x.market === k); if (n) openProp(n) }}
                   options={siblings.map(x => ({ key: x.market, label: x.market_label }))} />
          </View>
        ) : null}
        <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 16, marginTop: 16, flexWrap: 'wrap' }}>
          <View>
            <Text style={s.k}>{String(row.market_label || '').toUpperCase()}</Text>
            <Text style={s.bigLine}>{fmtLine(row.line)}</Text>
          </View>
          {o?.projection != null ? (
            <View>
              <Text style={s.k}>BASELINE</Text>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                <Text style={[s.bigProj, { color: o.lean === 'UNDER' ? LEAN.under : LEAN.over }]}>{fmtLine(o.projection)}</Text>
                {o.lean ? <SideTag side={String(o.lean).toLowerCase()} /> : null}
              </View>
            </View>
          ) : null}
          <View style={{ marginLeft: 'auto' }}>
            {row.over_only ? (
              <View style={s.overOnly}><Text style={s.overOnlyText}>OVER ONLY</Text></View>
            ) : <SideSwitch big side={side} onChange={sd => setSidePick({ key: propKey, side: sd })} />}
          </View>
        </View>
        <View style={{ flexDirection: 'row', gap: 10, marginTop: 16, flexWrap: 'wrap' }}>
          <Pressable onPress={() => { tap(); togglePick(row, side, row.best?.[side]) }}
                     style={[s.cta, { flexGrow: 1, backgroundColor: picked ? 'rgba(255,255,255,0.06)' : th.primary }]}>
            <Text style={[s.ctaText, { color: picked ? T.white : th.on }]}>
              {picked ? '✓ In My Picks' : `Add ${side.toUpperCase()} ${fmtLine(row.line)} to My Picks`}
            </Text>
          </Pressable>
          {prefill ? (
            <Pressable onPress={() => { tap(); project(prefill) }}
                       style={[s.cta, { flexGrow: 1, borderWidth: 1, borderColor: th.primary, backgroundColor: 'transparent' }]}>
              <Text style={[s.ctaText, { color: T.white }]}>Full projection →</Text>
            </Pressable>
          ) : null}
        </View>
      </Glass>

      {row.hits ? (
        <Section title="Performance" right={<View style={{ width: 170 }}><Pills size="sm" value={win} onChange={setWin}
                 options={[{ key: 'l5', label: 'L5' }, { key: 'l10', label: 'L10' }, { key: 'l20', label: 'L20' }]} /></View>}>
          <Glass style={{ padding: 12 }}>
            {games.length ? (
              <HitChart games={games} line={row.line} proj={o?.projection ?? null}
                        projTone={side === 'under' ? LEAN.under : LEAN.over} bookName="Line" />
            ) : null}
            <View style={{ flexDirection: 'row', gap: 16, marginVertical: 10, flexWrap: 'wrap' }}>
              <Text style={s.small}>Avg L10 <Text style={s.b}>{fmtLine(row.hits.avg10)}</Text></Text>
              <Text style={s.small}>Median L10 <Text style={s.b}>{fmtLine(row.hits.median10)}</Text></Text>
              <Text style={s.small}>Season <Text style={s.b}>{fmtLine(row.hits.season_avg)}</Text></Text>
            </View>
            <HitBars hits={row.hits} side={side} />
          </Glass>
        </Section>
      ) : null}

      <Section title={`Every book · ${side}`}>
        <Glass style={{ paddingVertical: 4 }}>
          {books.map(b => {
            const e = row.books[b]
            const ev = row.ev?.[b]?.[side]?.ev ?? row.ev_book?.[b]?.[side]?.ev
            const isBest = row.best?.[side]?.book === b
            const kind = e.kind === 'standard' || e.kind === 'goblin' || e.kind === 'demon' ? `pick'em · ${e.kind}`
              : e.kind === 'main' ? 'main line'
              : e.line == null && (row.specials || []).some((x: any) => x.book === b) ? "pick'em · goblins & demons only" : e.kind || 'ladder'
            const nAlts = e.n_alts ?? (e.alts || []).length
            return (
              <View key={b} style={s.bookRow}>
                <BookDot book={b} size={26} />
                <View style={{ flex: 1, minWidth: 0 }}>
                  <Text style={s.bookName}>{bookMeta(b).label}</Text>
                  <Text style={s.small2}>{kind}{nAlts ? ` · ${nAlts} alt` : ''}</Text>
                </View>
                <Text style={s.bookLine}>{fmtLine(e.line)}</Text>
                <View style={{ width: 62, alignItems: 'flex-end' }}>
                  <Text style={[s.bookPrice, isBest && { color: th.primary }]}>{fmtAm(e[side])}</Text>
                  <Text style={s.small2}>{e[side] == null ? '' : pct(implied(e[side]))}</Text>
                </View>
                <Text style={[s.ev, { color: ev == null ? T.muted2 : ev >= 0 ? LEAN.over : T.muted }]}>
                  {ev == null ? '' : `${ev >= 0 ? '+' : ''}${(ev * 100).toFixed(1)}%`}
                </Text>
              </View>
            )
          })}
          <Text style={[s.small2, { padding: 10 }]}>
            {row.fair || !row.fair_book
              ? `EV is against the sharp books' no-vig price at the main line${row.fair ? ` (${row.fair.from.map((b: string) => bookMeta(b).label).join(', ')})` : ' — no sharp price yet'}.`
              : `No sharp book prices this line: EV is against ${row.fair_book.from.map((b: string) => bookMeta(b).label).join(', ')}'s no-vig price at the main line.`}
          </Text>
        </Glass>
      </Section>

      {(row.specials || []).length ? (
        // FREEZE_LOG 120: every PrizePicks goblin / demon line of this prop with
        // our price at its own line. Both are played More only.
        <Section title="Goblins & demons · PrizePicks">
          <Glass style={{ paddingVertical: 4 }}>
            {row.specials.map((x: any) => {
              const so = x.ours
              const oc = so?.over_chance
              const lean = so?.model_lean
              return (
                <View key={`${x.kind}${x.line}`} style={[s.altRow, x.line === row.line && { backgroundColor: tint(th.primary, 0.12) }]}>
                  <Text style={{ width: 84, fontFamily: F.bodySemi, fontSize: 12.5, color: x.kind === 'goblin' ? LEAN.over : LEAN.under }}>{x.label}</Text>
                  <Text style={[s.bookLine, { width: 52, textAlign: 'left' }]}>O {fmtLine(x.line)}</Text>
                  <Text style={[s.small, { flex: 1 }]}>
                    {so ? <>Baseline <Text style={s.b}>{fmtLine(so.projection)}</Text>{lean ? <Text style={{ color: lean === 'OVER' ? LEAN.over : LEAN.under, fontFamily: F.bodySemi }}> {lean === 'OVER' ? 'over' : 'under'}</Text> : null}</>
                      : 'not priced yet'}
                  </Text>
                  <Text style={[s.small, { textAlign: 'right' }]}>
                    {oc != null ? <>Over <Text style={[s.b, oc >= 0.5 && { color: LEAN.over }]}>{pct(oc)}</Text></> : ''}
                  </Text>
                </View>
              )
            })}
            <Text style={[s.small2, { padding: 10 }]}>
              A goblin pays less and a demon pays more than a standard line; PrizePicks takes both on the More only. Over is our chance the more hits at that line.
            </Text>
          </Glass>
        </Section>
      ) : null}

      {alts.length > 1 ? (
        <Section title="Alt lines · best price">
          <Glass style={{ paddingVertical: 4 }}>
            {alts.map(a => (
              <View key={a.line} style={[s.altRow, a.line === row.line && { backgroundColor: tint(th.primary, 0.12) }]}>
                <Text style={[s.bookLine, { width: 56, textAlign: 'left' }]}>{fmtLine(a.line)}</Text>
                <Text style={[s.small, { flex: 1 }]}>{a.over ? <>O <Text style={s.b}>{fmtAm(a.over.price)}</Text> <Text style={{ color: bookMeta(a.over.book).color }}>{bookMeta(a.over.book).short}</Text></> : '—'}</Text>
                <Text style={[s.small, { flex: 1 }]}>{a.under ? <>U <Text style={s.b}>{fmtAm(a.under.price)}</Text> <Text style={{ color: bookMeta(a.under.book).color }}>{bookMeta(a.under.book).short}</Text></> : '—'}</Text>
              </View>
            ))}
          </Glass>
        </Section>
      ) : null}

      <Section title="Line movement">
        <Glass style={{ padding: 14 }}>
          {hist == null ? <Text style={s.muted}>Loading moves…</Text> : <Movement history={hist} now={st.at} />}
        </Glass>
      </Section>

      {ins.length ? (
        <Section title="What stands out">
          <Glass style={{ padding: 14, gap: 10 }}>
            {ins.map((x, i) => (
              <View key={i} style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
                <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 6,
                               backgroundColor: x.tone === 'good' ? LEAN.over : x.tone === 'bad' ? LEAN.under : x.tone === 'brand' ? th.primary : T.muted2 }} />
                <Text style={[s.small, { flex: 1, fontSize: 14, lineHeight: 20 }]}>{x.text}</Text>
              </View>
            ))}
          </Glass>
        </Section>
      ) : null}

      {row.hits?.games?.length ? (
        <Section title="Game log">
          <Glass style={{ paddingVertical: 4 }}>
            {row.hits.games.map((g: any, i: number) => {
              const res = g.value > row.line ? 'over' : g.value < row.line ? 'under' : 'push'
              return (
                <View key={i} style={s.logRow}>
                  <Text style={[s.small, { width: 52, color: T.muted }]}>{g.label}</Text>
                  <Text style={[s.small, { flex: 1 }]} numberOfLines={1}>{g.home === false ? '@ ' : g.opponent ? 'vs ' : ''}{g.opponent}</Text>
                  <Text style={s.bookLine}>{fmtLine(g.value)}</Text>
                  <Text style={[s.res, { color: res === 'push' ? T.muted : res === side ? LEAN.over : LEAN.under }]}>
                    {res === 'push' ? 'PUSH' : res === side ? 'HIT' : 'MISS'}
                  </Text>
                </View>
              )
            })}
          </Glass>
        </Section>
      ) : null}
      <View style={{ height: 30 }} />
    </View>
  )
}

const s = StyleSheet.create({
  heroName: { fontFamily: F.condHeavy, fontSize: 22, color: T.white },
  heroMeta: { fontFamily: F.body, fontSize: 13, color: T.muted, marginTop: 3 },
  k: { fontFamily: F.condBold, fontSize: 10.5, color: T.muted, letterSpacing: 1.2 },
  bigLine: { fontFamily: F.condHeavy, fontSize: 40, color: T.white, lineHeight: 44 },
  bigProj: { fontFamily: F.condHeavy, fontSize: 30, lineHeight: 34 },
  cta: { paddingVertical: 12, paddingHorizontal: 14, borderRadius: 14, alignItems: 'center' },
  ctaText: { fontFamily: F.condHeavy, fontSize: 15 },
  muted: { fontFamily: F.body, fontSize: 13, color: T.muted, lineHeight: 19 },
  small: { fontFamily: F.body, fontSize: 12.5, color: T.white },
  small2: { fontFamily: F.body, fontSize: 11.5, color: T.muted },
  b: { fontFamily: F.bodySemi, color: T.white },
  bookRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10, paddingHorizontal: 10,
             borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  bookName: { fontFamily: F.bodySemi, fontSize: 14, color: T.white },
  bookLine: { fontFamily: F.condHeavy, fontSize: 17, color: T.white, width: 48, textAlign: 'right' },
  bookPrice: { fontFamily: F.bodySemi, fontSize: 14, color: T.white },
  ev: { width: 54, textAlign: 'right', fontFamily: F.condHeavy, fontSize: 12 },
  overOnly: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999, borderWidth: 1, borderColor: T.glassLineHi },
  overOnlyText: { fontFamily: F.condBold, fontSize: 12, color: T.muted, letterSpacing: 0.6 },
  altRow: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 8, paddingHorizontal: 10,
            borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  logRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8, paddingHorizontal: 10,
            borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  res: { width: 48, textAlign: 'right', fontFamily: F.condHeavy, fontSize: 11.5 },
})
