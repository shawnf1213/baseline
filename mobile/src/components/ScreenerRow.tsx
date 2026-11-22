// One prop, one row — the website's phone screener row (Screener.jsx,
// 2026-10-21). Who and what on the left with his last ten against the line,
// our number on the right:
//
//   [face]  Name ⭐ TEAM · POS                      24.8
//           O 24.5 Points · Tue 7:30 PM             +0.3
//           ▂▅▃▇▂▆▅▃▆▇  L10 70% · L5 80%           conf 74
//
// The rows sit in one panel; `first` and `last` round its corners. A tap
// opens the prop page on this exact prop and line.
import { memo } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { LinearGradient } from 'expo-linear-gradient'
import { PlayerAvatar } from './Avatar'
import { L10Bars } from './L10Bars'
import { F, T, sideTone } from '@/theme'
import { BoardRow, gameTime, shortPropLabel, startMs } from '@/lib/board'
import { hitRate } from '@/lib/rowHistory'
import { PickRow, fmtLine, fmtSigned, resultMeta } from '@/lib/picks'
import { tap } from '@/lib/haptics'

type Props = { r: BoardRow; values: number[] | null | undefined; first: boolean; last: boolean;
               onOpen: (r: PickRow) => void }

// Hit rates: green at 60% and up, red at 40% and down.
const pctTone = (p: number | null | undefined) => (p == null ? T.muted2 : p >= 60 ? T.green : p <= 40 ? T.red : T.white)

export const ScreenerRow = memo(function ScreenerRow({ r, values, first, last, onOpen }: Props) {
  const priced = r.projection != null && (r.state === 'done' || r.state === 'started')
  const lean = priced ? r.lean : ''
  const side = sideTone(lean)
  const lt = side.tone
  const l10 = hitRate(values, r.line, 10)
  const l5 = hitRate(values, r.line, 5)
  // The ⭐ is the record's flag (NBA is_star, NFL is_potd), never tennis.
  const star = r.sport !== 'tennis' && r.isPotd === true
  // A tour the slate never confirmed is a guess, and the row does not print it.
  const tag = r.sport === 'tennis' ? (r.tourInferred ? '' : r.tour) : [r.team, r.position].filter(Boolean).join(' · ')
  const doubt = r.sport === 'nba' && r.availability === 'questionable'
  const res = resultMeta(r.result)
  const graded = res.tone !== 'pending'
  const resTone = res.tone === 'win' ? T.green : res.tone === 'loss' ? T.red : T.muted2
  const when = r.state === 'started' ? 'started' : gameTime(startMs(r))
  const dim = r.state === 'started' || r.state === 'nodata' || res.tone === 'void'
  const edgeTone = !priced || r.edge == null || r.edge === 0 ? T.muted2 : r.edge > 0 ? T.green : T.red
  const prop = shortPropLabel(r.sport, r.propType)
  const proj = r.state === 'pending' ? '···' : priced ? r.projection!.toFixed(1) : '—'

  const a11y = [r.player, star ? 'Pick of the Day' : '', `${lean || 'line'} ${fmtLine(r.line)} ${prop}`,
                priced ? `projection ${proj}` : r.state === 'pending' ? 'pricing' : 'no projection',
                priced && r.edge != null ? `edge ${fmtSigned(r.edge)}` : '',
                priced && r.confidence != null ? `confidence ${Math.round(r.confidence)}` : '',
                l10 ? `over in ${l10.o} of last ${l10.n}` : ''].filter(Boolean).join(', ')

  return (
    <Pressable onPress={() => { tap(); onOpen(r) }} accessibilityRole="button" accessibilityLabel={a11y}
               style={({ pressed }) => [s.row, first && s.first, last ? s.last : s.rule,
                                        pressed && { backgroundColor: T.cardHi }]}>
      {/* THE LEAN AT A GLANCE (1.3): a stripe down the row's edge and a ring
          round the face, in the lean's gradient and colour. */}
      {lean && !dim ? (
        <LinearGradient colors={[...side.grad]} start={{ x: 0, y: 0 }} end={{ x: 0, y: 1 }} style={s.stripe} />
      ) : null}
      <View style={[s.inner, dim && { opacity: 0.55 }]}>
        <PlayerAvatar sport={r.sport} name={r.player} size={40} team={r.team} ring={lean && !dim ? lt : null} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={s.nameRow}>
            <Text style={s.name} numberOfLines={1}>{r.player}</Text>
            {star ? <Text style={s.star}>⭐</Text> : null}
            {tag ? <Text style={s.tag} numberOfLines={1}>{tag}</Text> : null}
            {doubt ? <Text style={s.doubt} numberOfLines={1}>❓ questionable</Text> : null}
          </View>
          <Text style={s.call} numberOfLines={1}>
            <Text style={[s.lean, { color: lt }]}>{lean ? lean[0] : '·'}</Text>
            {' '}<Text style={s.line}>{fmtLine(r.line)}</Text> {prop}
            {graded ? (
              <Text style={{ color: resTone, fontFamily: F.bodySemi }}>
                {' · '}{res.label}{res.tone !== 'void' && r.resultValue != null ? ` ${fmtLine(r.resultValue)}` : ''}
              </Text>
            ) : when ? <Text style={{ color: T.muted2 }}> · {when}</Text> : null}
          </Text>
          <View style={s.formRow}>
            <L10Bars values={values} line={r.line} />
            <Text style={s.rates} numberOfLines={1}>
              L10 <Text style={[s.pct, { color: pctTone(l10?.pct) }]}>{l10 ? `${l10.pct}%` : '—'}</Text>
              {' · '}L5 <Text style={[s.pct, { color: pctTone(l5?.pct) }]}>{l5 ? `${l5.pct}%` : '—'}</Text>
            </Text>
          </View>
        </View>
        <View style={s.right}>
          <Text style={[s.proj, !priced && { color: T.muted2 }]}>{proj}</Text>
          <Text style={[s.edge, { color: edgeTone }]}>{priced && r.edge != null ? fmtSigned(r.edge) : '—'}</Text>
          {priced && r.confidence != null ? (
            <Text style={s.conf}>
              conf <Text style={[s.confNum, { color: r.confidence >= 72 ? T.green : T.white }]}>{Math.round(r.confidence)}</Text>
            </Text>
          ) : null}
        </View>
      </View>
    </Pressable>
  )
})

const s = StyleSheet.create({
  row: { marginHorizontal: 16, backgroundColor: T.card, borderLeftWidth: 1, borderRightWidth: 1,
         borderColor: T.glassLine },
  first: { borderTopWidth: 1, borderTopLeftRadius: 14, borderTopRightRadius: 14 },
  last: { borderBottomWidth: 1, borderBottomLeftRadius: 14, borderBottomRightRadius: 14 },
  rule: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(150,170,255,0.09)' },
  stripe: { position: 'absolute', left: 0, top: 10, bottom: 10, width: 3, borderTopRightRadius: 2, borderBottomRightRadius: 2 },
  inner: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10, paddingLeft: 12, paddingRight: 12 },
  nameRow: { flexDirection: 'row', alignItems: 'baseline', gap: 5, minWidth: 0 },
  name: { fontFamily: F.condBlack, fontSize: 16, color: T.white, letterSpacing: 0.2, flexShrink: 1 },
  star: { fontSize: 11 },
  tag: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, flexShrink: 0 },
  doubt: { fontFamily: F.bodySemi, fontSize: 10.5, color: T.amber, flexShrink: 0 },
  call: { fontFamily: F.body, fontSize: 12.5, color: T.muted, marginTop: 1 },
  lean: { fontFamily: F.condHeavy, fontSize: 13.5 },
  line: { fontFamily: F.bodySemi, color: T.white },
  formRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 5, minHeight: 16 },
  rates: { fontFamily: F.body, fontSize: 11, color: T.muted2, flexShrink: 1 },
  pct: { fontFamily: F.bodySemi },
  right: { minWidth: 58, alignItems: 'flex-end' },
  proj: { fontFamily: F.condHeavy, fontSize: 19, color: T.white, fontVariant: ['tabular-nums'] },
  edge: { fontFamily: F.condBold, fontSize: 13.5, fontVariant: ['tabular-nums'], marginTop: 1 },
  conf: { fontFamily: F.body, fontSize: 11, color: T.muted2, marginTop: 1 },
  confNum: { fontFamily: F.bodySemi },
})
