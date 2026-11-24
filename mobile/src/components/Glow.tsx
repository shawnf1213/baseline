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

// ONE COLOUR OF LIGHT (1.4). The 1.3 aurora (green, cyan, violet, rose) is
// gone — operator 11/23: "everything should not be rainbow gradient". The
// screens outside the revamp shell (welcome, sign-in, locked, the classic
// routes) keep one soft bloom in the brand green; inside the shell the
// ground carries the sport's own glow (revamp/chrome Ground).
export function AmbientGlow({ height = 980 }: { height?: number }) {
  const a = uid('ga'), b = uid('gb')
  return (
    <View pointerEvents="none" style={{ position: 'absolute', left: 0, right: 0, top: 0, height }}>
      <Svg width="100%" height="100%">
        <Defs>
          <RadialGradient id={a} cx="4%" cy="0%" rx="90%" ry="40%" fx="4%" fy="0%">
            <Stop offset="0" stopColor="#00E676" stopOpacity={0.2} />
            <Stop offset="1" stopColor="#00E676" stopOpacity={0} />
          </RadialGradient>
          <RadialGradient id={b} cx="100%" cy="3%" rx="75%" ry="32%" fx="100%" fy="3%">
            <Stop offset="0" stopColor="#00E676" stopOpacity={0.08} />
            <Stop offset="1" stopColor="#00E676" stopOpacity={0} />
          </RadialGradient>
        </Defs>
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${a})`} />
        <Rect x="0" y="0" width="100%" height="100%" fill={`url(#${b})`} />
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
