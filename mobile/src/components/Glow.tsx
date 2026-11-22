// Light in the dark — the landing page's mesh, on the phone.
//
// AmbientGlow sits behind a whole screen: a green bloom top-left and a cool
// blue one top-right, exactly the website's two radial gradients. CardGlow
// lights a single card from one corner in its own colour (the lean, the
// surface). Both are pure SVG, drawn once, never animated — depth without a
// per-frame cost.
import { StyleSheet, View } from 'react-native'
import Svg, { Defs, RadialGradient, Rect, Stop } from 'react-native-svg'
import { T } from '@/theme'

let seq = 0
const uid = (p: string) => `${p}${++seq}`

// THE AURORA (1.3, operator: "colorway could also be much more interesting and
// eyecatching"): green top-left, cyan top-right, violet down the right side
// and a faint rose low on the left, over the blue-black ground. Static, one
// SVG for the whole screen.
export function AmbientGlow({ height = 980 }: { height?: number }) {
  const a = uid('ga'), b = uid('gb'), c = uid('gc'), d = uid('gd')
  return (
    <View pointerEvents="none" style={{ position: 'absolute', left: 0, right: 0, top: 0, height }}>
      <Svg width="100%" height="100%">
        <Defs>
          <RadialGradient id={a} cx="4%" cy="0%" rx="90%" ry="40%" fx="4%" fy="0%">
            <Stop offset="0" stopColor={T.green} stopOpacity={0.24} />
            <Stop offset="1" stopColor={T.green} stopOpacity={0} />
          </RadialGradient>
          <RadialGradient id={b} cx="100%" cy="3%" rx="75%" ry="32%" fx="100%" fy="3%">
            <Stop offset="0" stopColor={T.cyan} stopOpacity={0.18} />
            <Stop offset="1" stopColor={T.cyan} stopOpacity={0} />
          </RadialGradient>
          <RadialGradient id={c} cx="100%" cy="42%" rx="70%" ry="30%" fx="100%" fy="42%">
            <Stop offset="0" stopColor={T.violet} stopOpacity={0.16} />
            <Stop offset="1" stopColor={T.violet} stopOpacity={0} />
          </RadialGradient>
          <RadialGradient id={d} cx="0%" cy="78%" rx="70%" ry="26%" fx="0%" fy="78%">
            <Stop offset="0" stopColor={T.red} stopOpacity={0.07} />
            <Stop offset="1" stopColor={T.red} stopOpacity={0} />
          </RadialGradient>
        </Defs>
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${a})`} />
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${b})`} />
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${c})`} />
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${d})`} />
      </Svg>
    </View>
  )
}

export function CardGlow({ color, strength = 0.22, corner = 'tl' }:
  { color: string; strength?: number; corner?: 'tl' | 'tr' | 'bl' }) {
  const id = uid('gc')
  const [cx, cy] = corner === 'tr' ? ['100%', '0%'] : corner === 'bl' ? ['0%', '100%'] : ['0%', '0%']
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      <Svg width="100%" height="100%">
        <Defs>
          <RadialGradient id={id} cx={cx} cy={cy} rx="95%" ry="110%" fx={cx} fy={cy}>
            <Stop offset="0" stopColor={color} stopOpacity={strength} />
            <Stop offset="1" stopColor={color} stopOpacity={0} />
          </RadialGradient>
        </Defs>
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${id})`} />
      </Svg>
    </View>
  )
}
