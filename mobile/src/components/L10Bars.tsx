// A player's last ten against the line as ten small bars, oldest on the left —
// the website screener's Bars. Green went over the line, red under, grey
// landed on it. Plain views rather than SVG: a screen of rows draws hundreds
// of these.
import { memo } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { F, T } from '@/theme'

type Props = {
  values: number[] | null | undefined   // newest first; undefined/null = not read yet
  line: number | null
  w?: number
  h?: number
}

const GAP = 2

export const L10Bars = memo(function L10Bars({ values, line, w = 5, h = 16 }: Props) {
  if (values == null) return <View style={[s.wait, { width: w * 10 + GAP * 9 }]} />
  if (!values.length) return <Text style={s.none}>no log</Text>
  const v = values.slice(0, 10).reverse()
  const max = Math.max(...v, line ?? 0, 1)
  return (
    <View style={[s.bars, { height: h }]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      {v.map((x, i) => (
        <View key={i} style={[s.bar, {
          width: w, height: Math.max(3, (x / max) * h),
          backgroundColor: line == null ? T.muted : x > line ? T.green : x < line ? T.red : T.muted2,
        }]} />
      ))}
    </View>
  )
})

const s = StyleSheet.create({
  wait: { height: 2, borderRadius: 1, backgroundColor: T.glassLine },
  none: { fontFamily: F.body, fontSize: 11, color: T.muted2 },
  bars: { flexDirection: 'row', alignItems: 'flex-end', gap: GAP },
  bar: { borderTopLeftRadius: 2, borderTopRightRadius: 2, opacity: 0.9 },
})
