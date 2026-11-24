// The revamp's list screens (iOS 1.4; frontend/src/revamp/Screens.jsx): Pro
// (EV+, arbitrage, middles), Sheets, Insights, Players and My Picks.
import { ReactNode, useEffect, useMemo, useState } from 'react'
import { Pressable, Share, StyleSheet, Text, TextInput, View } from 'react-native'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { bookMeta, decimal, fetchProFeed, fmtAm, fmtLine, implied, leadSide, pct, startLabel } from './data'
import { insightsFor } from './logic'
import { BookDot, EmptyState, Glass, Loading, Pills, Section, SideTag } from './ui'
import { Face } from './chrome'
import { LEAN, tint, useTheme } from './sportTheme'
import { useRevamp } from './state'

function MiniRow({ row, right, sub, onPress }: { row: any; right?: ReactNode; sub: ReactNode; onPress?: () => void }) {
  return (
    <Pressable onPress={onPress} style={s.mini}>
      <Face sport={row.sport} name={row.player} size={34} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text numberOfLines={1} style={s.miniName}>{row.player}</Text>
        <Text numberOfLines={1} style={s.miniSub}>{sub}</Text>
      </View>
      {right}
    </Pressable>
  )
}

function Badge({ bg, fg, children, border }: { bg: string; fg: string; children: ReactNode; border?: string }) {
  return (
    <View style={{ paddingHorizontal: 9, paddingVertical: 5, borderRadius: 999, backgroundColor: bg,
                   borderWidth: border ? 1 : 0, borderColor: border }}>
      <Text style={{ fontFamily: F.condHeavy, fontSize: 13, color: fg }}>{children}</Text>
    </View>
  )
}

// ── PRO ──────────────────────────────────────────────────────────────────────
export function ProScreen() {
  const th = useTheme()
  const { sport, feeds, openProp } = useRevamp()
  const rows = feeds[sport]?.rows
  const [kind, setKind] = useState('ev')
  const [who, setWho] = useState('sportsbook')
  const key = `${sport}|${kind}`
  const [res, setRes] = useState<{ key: string | null; data: any; err: string | null }>({ key: null, data: null, err: null })
  const data = res.key === key ? res.data : null
  const err = res.key === key ? res.err : null
  useEffect(() => {
    const ac = new AbortController()
    fetchProFeed(sport, kind, ac.signal).then(d => setRes({ key, data: d, err: null }))
      .catch((e: any) => { if (!ac.signal.aborted) setRes({ key, data: null, err: e?.message || 'failed' }) })
    return () => ac.abort()
  }, [sport, kind, key])
  const byKey = useMemo(() => new Map((rows || []).map((r: any) => [`${r.player_key}|${r.market}`, r])), [rows])
  const open = (p: any) => { const r = byKey.get(`${p.player_key}|${p.market}`); if (r) openProp(r) }
  const list = (data?.rows || []).filter((r: any) => kind !== 'ev' || who === 'all' || (r.kind || 'sportsbook') === who)
  return (
    <View>
      <Pills value={kind} onChange={setKind} options={[{ key: 'ev', label: '+EV' }, { key: 'arb', label: 'Arbitrage' }, { key: 'middle', label: 'Middles' }]} />
      {kind === 'ev' ? (
        <View style={{ marginTop: 10 }}>
          <Pills size="sm" value={who} onChange={setWho} options={[
            { key: 'sportsbook', label: 'Sportsbooks' }, { key: 'dfs', label: 'Pick’em legs' },
            { key: 'exchange', label: 'Exchanges' }, { key: 'all', label: 'All' }]} />
        </View>
      ) : null}
      <Text style={s.hint}>
        {kind === 'ev' ? 'Prices better than the sharp books’ no-vig line at the same number. Pick’em legs are marked: they can’t be bet alone.'
          : kind === 'arb' ? 'The best OVER and the best UNDER at one line on two sportsbooks, together under 100% implied.'
            : 'An OVER on one sportsbook and a higher UNDER on another: both win when it lands between.'}
      </Text>
      {data == null && !err ? <Loading label="Scanning every book…" /> : err ? <EmptyState title="Unavailable" hint={err} />
        : !list.length ? <EmptyState title="Nothing right now" hint="The books are in line with each other. This refreshes every few minutes." /> : (
          <Glass style={{ paddingVertical: 4 }}>
            {list.slice(0, 80).map((r: any, i: number) => {
              const p = r.prop
              if (kind === 'ev') {
                return <MiniRow key={i} row={p} onPress={() => open(p)}
                  sub={<>{p.market_label} · {r.side.toUpperCase()} {fmtLine(r.line)} · <Text style={{ color: bookMeta(r.book).color }}>{bookMeta(r.book).label}</Text> {fmtAm(r.price)}
                    {r.kind === 'dfs' ? <Text style={{ color: th.secondary }}>  PICK'EM LEG</Text> : r.kind === 'exchange' ? <Text style={{ color: T.amber }}>  BEFORE FEES</Text> : null}</>}
                  right={<Badge bg={LEAN.over} fg={LEAN.onOver}>+{(r.ev * 100).toFixed(1)}%</Badge>} />
              }
              if (kind === 'arb') {
                return <MiniRow key={i} row={p} onPress={() => open(p)}
                  sub={`${p.market_label} ${fmtLine(p.line)} · O ${fmtAm(r.over.price)} ${bookMeta(r.over.book).short} / U ${fmtAm(r.under.price)} ${bookMeta(r.under.book).short}`}
                  right={<Badge bg={th.primary} fg={th.on}>{(r.margin * 100).toFixed(1)}%</Badge>} />
              }
              return <MiniRow key={i} row={p} onPress={() => open(p)}
                sub={`${p.market_label} · O ${fmtLine(r.over.line)} ${bookMeta(r.over.book).short} ${fmtAm(r.over.price)} / U ${fmtLine(r.under.line)} ${bookMeta(r.under.book).short} ${fmtAm(r.under.price)}`}
                right={<Badge bg={tint(th.primary, 0.18)} fg={T.white} border={th.primary}>{r.gap.toFixed(1)} gap</Badge>} />
            })}
          </Glass>
        )}
    </View>
  )
}

// ── SHEETS ───────────────────────────────────────────────────────────────────
const SHEETS = [
  { key: 'gaps', label: 'Line gaps', hint: 'Baseline’s projection against the consensus line — the widest first.' },
  { key: 'streaks', label: 'Streaks', hint: 'Hit 80%+ (or 20% or less) of the last 10 at tonight’s line.' },
  { key: 'shop', label: 'Line shopping', hint: 'The same prop at different numbers across books.' },
  { key: 'value', label: 'Best prices', hint: 'The best price on each side against the no-vig line.' },
]

export function SheetsList() {
  const th = useTheme()
  const { sport, feeds, openProp } = useRevamp()
  const rows = feeds[sport]?.rows || []
  const [sheet, setSheet] = useState('gaps')
  const list = useMemo(() => {
    if (sheet === 'gaps') {
      return rows.filter((r: any) => r.ours?.edge != null && r.line).map((r: any) => ({ r, v: r.ours.edge / r.line }))
        .sort((a: any, b: any) => Math.abs(b.v) - Math.abs(a.v)).slice(0, 60)
    }
    if (sheet === 'streaks') {
      return rows.filter((r: any) => r.hits?.l10?.n >= 8 && (r.hits.l10.pct >= 80 || r.hits.l10.pct <= 20))
        .map((r: any) => ({ r, v: Math.abs(r.hits.l10.pct - 50) })).sort((a: any, b: any) => b.v - a.v).slice(0, 60)
    }
    if (sheet === 'shop') {
      return rows.map((r: any) => {
        const ls = Object.values<any>(r.books || {}).map(e => e.line).filter(x => x != null)
        return { r, v: ls.length >= 2 ? Math.max(...ls) - Math.min(...ls) : 0 }
      }).filter((x: any) => x.v >= 1).sort((a: any, b: any) => b.v - a.v).slice(0, 60)
    }
    return rows.flatMap((r: any) => (['over', 'under'] as const).map(sd => {
      const b = r.best?.[sd]
      const ev = b ? r.ev?.[b.book]?.[sd]?.ev : null
      return ev != null ? { r, v: ev, side: sd, b } : null
    })).filter(Boolean).sort((a: any, b: any) => b.v - a.v).slice(0, 60)
  }, [rows, sheet])
  const meta = SHEETS.find(x => x.key === sheet)!
  return (
    <View>
      <Pills size="sm" value={sheet} onChange={setSheet} options={SHEETS} />
      <Text style={s.hint}>{meta.hint}</Text>
      {!list.length ? <EmptyState title="Nothing on this sheet yet" hint="It fills as the books post and the model prices tonight's props." /> : (
        <Glass style={{ paddingVertical: 4 }}>
          {list.map(({ r, v, side, b }: any, i: number) => {
            if (sheet === 'gaps') {
              const sd = String(r.ours.lean || (v >= 0 ? 'OVER' : 'UNDER')).toLowerCase()
              return <MiniRow key={i} row={r} onPress={() => openProp(r)}
                sub={`${r.market_label} · line ${fmtLine(r.line)} · Baseline ${fmtLine(r.ours.projection)}`}
                right={<SideTag side={sd}>{r.ours.edge >= 0 ? '+' : ''}{r.ours.edge.toFixed(1)}</SideTag>} />
            }
            if (sheet === 'streaks') {
              const over = r.hits.l10.pct >= 80
              return <MiniRow key={i} row={r} onPress={() => openProp(r)}
                sub={`${r.market_label} ${fmtLine(r.line)} · ${r.hits.l10.hit}/${r.hits.l10.n} over · L20 ${r.hits.l20?.pct ?? '—'}%`}
                right={<SideTag side={over ? 'over' : 'under'}>{over ? r.hits.l10.pct : 100 - r.hits.l10.pct}%</SideTag>} />
            }
            if (sheet === 'shop') {
              const es = Object.entries<any>(r.books).filter(([, e]) => e.line != null).sort((a, c) => a[1].line - c[1].line)
              return <MiniRow key={i} row={r} onPress={() => openProp(r)}
                sub={`${r.market_label} · ${es.map(([bk, e]) => `${bookMeta(bk).short} ${fmtLine(e.line)}`).join(' · ')}`}
                right={<Text style={{ fontFamily: F.condHeavy, fontSize: 16, color: th.primary }}>{v.toFixed(1)}</Text>} />
            }
            return <MiniRow key={i} row={r} onPress={() => openProp(r)}
              sub={`${r.market_label} · ${side.toUpperCase()} ${fmtLine(r.line)} · ${bookMeta(b.book).label} ${fmtAm(b.price)}`}
              right={<Text style={{ fontFamily: F.condHeavy, fontSize: 13, color: v >= 0 ? LEAN.over : T.muted }}>{v >= 0 ? '+' : ''}{(v * 100).toFixed(1)}%</Text>} />
          })}
        </Glass>
      )}
    </View>
  )
}

// ── INSIGHTS ─────────────────────────────────────────────────────────────────
export function InsightsList() {
  const th = useTheme()
  const { sport, feeds, openProp } = useRevamp()
  const rows = feeds[sport]?.rows || []
  const items = useMemo(() => {
    const out: any[] = []
    for (const r of rows) {
      for (const x of insightsFor(r, leadSide(r))) {
        if (x.tone === 'flat') continue
        out.push({ r, x, w: (x.tone === 'brand' ? 2 : 1) + (r.ours?.confidence || 0) / 50 })
      }
    }
    return out.sort((a, b) => b.w - a.w).slice(0, 80)
  }, [rows])
  if (!items.length) return <EmptyState title="No insights yet" hint="They are written from the hit rates, the books and our projections as the slate fills." />
  return (
    <View style={{ gap: 10 }}>
      {items.map(({ r, x }, i) => (
        <Glass key={i} style={{ padding: 12 }} onPress={() => openProp(r)}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
            <Face sport={r.sport} name={r.player} size={30} />
            <Text style={s.miniName}>{r.player}</Text>
            <Text style={{ fontFamily: F.bodySemi, fontSize: 12, color: th.primary }}>{r.market_label} {fmtLine(r.line)}</Text>
          </View>
          <View style={{ flexDirection: 'row', gap: 8, marginTop: 8 }}>
            <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 6,
                           backgroundColor: x.tone === 'good' ? LEAN.over : x.tone === 'bad' ? LEAN.under : th.primary }} />
            <Text style={{ flex: 1, fontFamily: F.body, fontSize: 14, color: T.white, lineHeight: 20 }}>{x.text}</Text>
          </View>
        </Glass>
      ))}
    </View>
  )
}

// ── PLAYERS ──────────────────────────────────────────────────────────────────
export function PlayersList() {
  const { sport, feeds, openProp } = useRevamp()
  const rows = feeds[sport]?.rows || []
  const [q, setQ] = useState('')
  const players = useMemo(() => {
    const m = new Map<string, any>()
    for (const r of rows) {
      const p = m.get(r.player_key) || { player: r.player, sport: r.sport, team: r.team, opponent: r.opponent, start: r.start, rows: [] as any[] }
      p.rows.push(r)
      m.set(r.player_key, p)
    }
    const qq = q.trim().toLowerCase()
    return [...m.values()].filter(p => !qq || p.player.toLowerCase().includes(qq) || String(p.team || '').toLowerCase().includes(qq))
      .sort((a, b) => b.rows.length - a.rows.length).slice(0, 80)
  }, [rows, q])
  return (
    <View>
      <TextInput value={q} onChangeText={setQ} placeholder="Find a player" placeholderTextColor={T.muted2} style={s.search}
                 autoCorrect={false} autoCapitalize="none" />
      <Glass style={{ paddingVertical: 4 }}>
        {players.map(p => (
          <View key={p.player} style={s.playerRow}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
              <Face sport={p.sport} name={p.player} size={36} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={s.miniName}>{p.player}</Text>
                <Text numberOfLines={1} style={s.miniSub}>{[p.team, p.opponent ? `vs ${p.opponent}` : '', startLabel(p.start)].filter(Boolean).join(' · ')}</Text>
              </View>
              <Text style={s.miniSub}>{p.rows.length} props</Text>
            </View>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
              {p.rows.map((r: any) => (
                <Pressable key={r.market} onPress={() => { tap(); openProp(r) }} style={s.propChip}>
                  <Text style={{ fontFamily: F.body, fontSize: 12, color: T.white }}>{r.market_label} <Text style={{ fontFamily: F.bodySemi }}>{fmtLine(r.line)}</Text></Text>
                </Pressable>
              ))}
            </View>
          </View>
        ))}
      </Glass>
    </View>
  )
}

// ── MY PICKS ─────────────────────────────────────────────────────────────────
export function MyPicksScreen() {
  const th = useTheme()
  const { slip, setSlip, openProp, feeds, setSport } = useRevamp()
  const priced = slip.filter(p => p.price != null)
  const parlay = priced.length >= 2 ? priced.reduce((a, p) => a * (decimal(p.price) || 1), 1) : null
  const parlayAm = parlay == null ? null : parlay >= 2 ? Math.round((parlay - 1) * 100) : Math.round(-100 / (parlay - 1))
  const hitAll = priced.length >= 2 ? priced.reduce((a, p) => a * (p.fair ?? implied(p.price) ?? 0), 1) : null
  const text = slip.map(p => `${p.player} — ${p.market_label} ${p.side.toUpperCase()} ${fmtLine(p.line)}${p.price != null ? ` (${fmtAm(p.price)} ${bookMeta(p.book || '').label})` : ''}`).join('\n')
  const share = async () => {
    try { await Share.share({ message: `My Baseline picks\n${text}` }) } catch { /* dismissed */ }
  }
  if (!slip.length) {
    return <EmptyState title="No picks yet" hint={'Tap “My Picks +” on any prop. Your picks stay on this device; share them from here.'} />
  }
  const openPick = (p: any) => {
    const r = (feeds[p.sport]?.rows || []).find((x: any) => x.player_key === p.player_key && x.market === p.market)
    setSport(p.sport)
    if (r) openProp(r)
  }
  return (
    <View>
      <Glass style={{ padding: 14 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
          <Text style={{ fontFamily: F.condHeavy, fontSize: 22, color: T.white }}>{slip.length} pick{slip.length === 1 ? '' : 's'}</Text>
          {parlayAm != null ? (
            <View style={{ alignItems: 'flex-end' }}>
              <Text style={s.k}>PARLAY ({priced.length} PRICED)</Text>
              <Text style={{ fontFamily: F.condHeavy, fontSize: 20, color: T.white }}>{fmtAm(parlayAm)}
                <Text style={{ fontSize: 13, color: T.muted }}> · all hit {pct(hitAll, 1)}</Text></Text>
            </View>
          ) : null}
        </View>
        <View style={{ flexDirection: 'row', gap: 8, marginTop: 12 }}>
          <Pressable onPress={() => { tap(); share() }} style={[s.cta, { flex: 1, backgroundColor: th.primary }]}>
            <Text style={[s.ctaText, { color: th.on }]}>Share</Text>
          </Pressable>
          <Pressable onPress={() => { tap(); setSlip([]) }} style={[s.cta, { borderWidth: 1, borderColor: T.glassLine }]}>
            <Text style={[s.ctaText, { color: T.muted }]}>Clear</Text>
          </Pressable>
        </View>
      </Glass>
      <Section title="Picks">
        <Glass style={{ paddingVertical: 4 }}>
          {slip.map((p, i) => (
            <View key={i} style={s.pickRow}>
              <Pressable style={{ flex: 1, minWidth: 0 }} onPress={() => openPick(p)}>
                <Text style={s.miniName}>{p.player}</Text>
                <Text style={s.miniSub}>{p.market_label} · {startLabel(p.start)}</Text>
              </Pressable>
              <SideTag side={p.side}>{p.side === 'under' ? 'U' : 'O'} {fmtLine(p.line)}</SideTag>
              <View style={{ width: 74, alignItems: 'flex-end', flexDirection: 'row', justifyContent: 'flex-end', gap: 4 }}>
                {p.book ? <><BookDot book={p.book} size={16} /><Text style={{ fontFamily: F.bodySemi, fontSize: 12.5, color: T.white }}>{fmtAm(p.price)}</Text></>
                  : <Text style={s.miniSub}>—</Text>}
              </View>
              <Pressable onPress={() => { tap(); setSlip(slip.filter((_, j) => j !== i)) }} hitSlop={8}>
                <Text style={{ color: T.muted2, fontSize: 20 }}>×</Text>
              </Pressable>
            </View>
          ))}
        </Glass>
      </Section>
    </View>
  )
}

const s = StyleSheet.create({
  mini: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 11, paddingHorizontal: 12,
          borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  miniName: { fontFamily: F.bodySemi, fontSize: 14.5, color: T.white },
  miniSub: { fontFamily: F.body, fontSize: 12, color: T.muted, marginTop: 1 },
  hint: { fontFamily: F.body, fontSize: 12.5, color: T.muted, marginVertical: 10, lineHeight: 18 },
  search: { backgroundColor: 'rgba(255,255,255,0.04)', borderWidth: 1, borderColor: T.glassLine, borderRadius: 12,
            paddingHorizontal: 12, paddingVertical: 10, color: T.white, fontFamily: F.body, fontSize: 14, marginBottom: 12 },
  playerRow: { paddingVertical: 10, paddingHorizontal: 12, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
  propChip: { paddingHorizontal: 9, paddingVertical: 5, borderRadius: 999, borderWidth: 1, borderColor: T.glassLine,
              backgroundColor: 'rgba(255,255,255,0.03)' },
  k: { fontFamily: F.condBold, fontSize: 10.5, color: T.muted, letterSpacing: 1 },
  cta: { paddingVertical: 11, paddingHorizontal: 14, borderRadius: 12, alignItems: 'center' },
  ctaText: { fontFamily: F.condHeavy, fontSize: 15 },
  pickRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 11, paddingHorizontal: 12,
             borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: T.glassLine },
})
