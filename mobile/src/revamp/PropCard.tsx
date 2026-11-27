// One prop, every book (iOS 1.4; frontend/src/revamp/PropCard.jsx): who and
// when, our number against the line where the model priced it, each book's
// line and price for the side we lead with, the best price, L5 / L10 / L20 /
// H2H / SZN. In the sport's own colours; OVER / UNDER in plain green / red.
import { memo, useState } from 'react'
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { F, T } from '@/theme'
import { tap } from '@/lib/haptics'
import { bookMeta, fmtAm, fmtLine, leadSide, pct, startLabel } from './data'
import { evOf, orderedBooks, sortMetric } from './logic'
import { BookChip, Glass, HitBars, RevRing, SideSwitch, SideTag } from './ui'
import { Face } from './chrome'
import { LEAN, tint, useTheme } from './sportTheme'

// `sort`: the Board's active sort — the ring shows the number it ranks by
// (FREEZE_LOG 106); elsewhere (Popular) the ring shows the chance.
function PropCardInner({ row, onOpen, onPick, picked, prefBooks, sort }:
  { row: any; onOpen: (r: any) => void; onPick: (r: any, side: 'over' | 'under', best: any) => void;
    picked: boolean; prefBooks?: string[]; sort?: string }) {
  const th = useTheme()
  const [sideOverride, setSideOverride] = useState<'over' | 'under' | null>(null)
  const side = sideOverride || leadSide(row)
  const o = row.ours
  const best = row.best?.[side]
  const books = orderedBooks(row, prefBooks)
  const better: string[] = row.better?.[side] || []
  const evBest = evOf(row, side)?.ev ?? null
  const matchup = row.away && row.home ? `${row.away} @ ${row.home}`
    : row.team && row.opponent ? `${row.team} vs ${row.opponent}` : (row.opponent ? `vs ${row.opponent}` : '')
  const metric = sortMetric(row, sort && sort !== 'time' ? sort : 'chance', side)
  const toned = sort === 'edge' || sort === 'ev'
  const ringColor = !metric || !toned ? undefined : metric.tone === 'good' ? LEAN.over : metric.tone === 'bad' ? LEAN.under : undefined
  // beside the line: our projection; else a no-vig price (sharp, else a
  // sportsbook's); else the last-10 average the Edge sort reads
  const fair = row.fair || row.fair_book
  const right = o?.projection != null ? null
    : fair ? { k: row.fair ? 'NO-VIG FAIR' : `${(row.fair_book.from || []).map((b: string) => bookMeta(b).label.toUpperCase()).join('/')} NO-VIG`,
               v: pct(fair[side], 1) }
    : row.hits?.avg10 != null ? { k: 'L10 AVG', v: fmtLine(row.hits.avg10) } : null

  return (
    <Glass style={s.card} glow={th.primary}>
      <View style={[s.stripe, { backgroundColor: th.primary }]} />
      <View style={[s.stripeFoot, { backgroundColor: th.secondary }]} />

      <Pressable onPress={() => onOpen(row)} style={s.who}>
        <Face sport={row.sport} name={row.player} size={44} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <Text numberOfLines={1} style={s.name}>{row.player}</Text>
            {row.team ? <Text style={s.team}>{row.team}</Text> : null}
          </View>
          <Text numberOfLines={1} style={s.meta}>
            <Text style={{ color: th.primary, fontFamily: F.bodySemi }}>{row.market_label}</Text>
            {matchup ? ` · ${matchup}` : ''}{row.start ? ` · ${startLabel(row.start)}` : ''}
          </Text>
        </View>
        {metric ? <RevRing value={metric.fill} label={metric.label} text={metric.text} color={ringColor} /> : null}
      </Pressable>

      <View style={s.lineRow}>
        <Text style={s.line}>{fmtLine(row.line)}</Text>
        {row.over_only ? (
          <View style={s.overOnly}><Text style={s.overOnlyText}>OVER ONLY</Text></View>
        ) : <SideSwitch side={side} onChange={setSideOverride} />}
        {o?.projection != null ? (
          <View style={{ marginLeft: 'auto', alignItems: 'flex-end' }}>
            <Text style={s.k}>BASELINE</Text>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Text style={s.proj}>{fmtLine(o.projection)}</Text>
              {o.lean ? <SideTag side={String(o.lean).toLowerCase()} /> : null}
            </View>
          </View>
        ) : right ? (
          <View style={{ marginLeft: 'auto', alignItems: 'flex-end' }}>
            <Text style={s.k}>{right.k}</Text>
            <Text style={s.proj}>{right.v}</Text>
          </View>
        ) : null}
      </View>

      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginTop: 12 }}
                  contentContainerStyle={{ gap: 8 }}>
        {books.map(b => (
          <BookChip key={b} book={b} entry={row.books[b]} side={side}
                    best={best?.book === b} better={better.includes(b)} />
        ))}
      </ScrollView>

      {row.hits ? <View style={{ marginTop: 14 }}><HitBars hits={row.hits} side={side} compact focus={sort} /></View> : null}

      <View style={s.foot}>
        <View style={{ flex: 1, minWidth: 0 }}>
          {best ? (
            <>
              <Text numberOfLines={1} style={s.best}>
                Best <Text style={{ color: T.white, fontFamily: F.bodySemi }}>{side === 'under' ? 'U' : 'O'} {fmtAm(best.price)}</Text>{' '}
                <Text style={{ color: bookMeta(best.book).color, fontFamily: F.bodySemi }}>{bookMeta(best.book).label}</Text>
              </Text>
              {evBest != null ? (
                <View style={[s.ev, { backgroundColor: evBest >= 0 ? LEAN.over : 'rgba(255,255,255,0.05)' }]}>
                  <Text style={{ fontFamily: F.condHeavy, fontSize: 11, color: evBest >= 0 ? LEAN.onOver : T.muted }}>
                    EV {evBest >= 0 ? '+' : ''}{(evBest * 100).toFixed(1)}%
                  </Text>
                </View>
              ) : null}
            </>
          ) : <Text style={s.best}>{row.n_books} book{row.n_books === 1 ? '' : 's'}</Text>}
        </View>
        <Pressable onPress={() => { tap(); onPick(row, side, best) }}
                   style={[s.btn, { borderColor: picked ? th.primary : T.glassLineHi,
                                    backgroundColor: picked ? tint(th.primary, 0.18) : 'rgba(255,255,255,0.03)' }]}>
          <Text style={s.btnText}>{picked ? '✓ In My Picks' : 'My Picks +'}</Text>
        </Pressable>
        <Pressable onPress={() => { tap(); onOpen(row) }} style={[s.btn, { borderColor: th.primary, backgroundColor: th.primary }]}>
          <Text style={[s.btnText, { color: th.on }]}>Open</Text>
        </Pressable>
      </View>
    </Glass>
  )
}

export const PropCard = memo(PropCardInner)

const s = StyleSheet.create({
  card: { padding: 14, overflow: 'hidden' },
  stripe: { position: 'absolute', left: 0, top: 0, bottom: 0, width: 3 },
  stripeFoot: { position: 'absolute', left: 0, bottom: 0, height: 28, width: 3 },
  who: { flexDirection: 'row', gap: 12, alignItems: 'center' },
  name: { fontFamily: F.bodySemi, fontSize: 16.5, color: T.white, flexShrink: 1 },
  team: { fontFamily: F.condBold, fontSize: 11, color: T.muted },
  meta: { fontFamily: F.body, fontSize: 12.5, color: T.muted, marginTop: 2 },
  lineRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 12, flexWrap: 'wrap' },
  line: { fontFamily: F.condHeavy, fontSize: 26, color: T.white },
  k: { fontFamily: F.condBold, fontSize: 10, color: T.muted, letterSpacing: 1 },
  proj: { fontFamily: F.condHeavy, fontSize: 20, color: T.white },
  foot: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 14 },
  best: { fontFamily: F.body, fontSize: 12.5, color: T.muted },
  ev: { alignSelf: 'flex-start', paddingHorizontal: 7, paddingVertical: 1, borderRadius: 999, marginTop: 2 },
  btn: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: 12, borderWidth: 1 },
  btnText: { fontFamily: F.condHeavy, fontSize: 13, color: T.white },
  overOnly: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, borderWidth: 1, borderColor: T.glassLineHi },
  overOnlyText: { fontFamily: F.condBold, fontSize: 11, color: T.muted, letterSpacing: 0.6 },
})
