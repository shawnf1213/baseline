// The Baseline B — the app icon's B and its underline (assets/images/icon.png),
// traced to a vector so it can wear the sport's two colours as a gradient on
// every platform (operator 11/23: "the B for the baseline logo should be
// showing instead of two triangles changing colors, the B should use the color
// gradients"). A plain path + linear gradient: core react-native-svg, no masks.
import { useMemo } from 'react'
import { Text, View } from 'react-native'
import Svg, { Defs, LinearGradient, Path, Stop } from 'react-native-svg'
import { F, T } from '@/theme'
import { BRAND, SportTheme } from './sportTheme'

const B_W = 532
const B_H = 563
const B_PATH = 'M0 533 L0 547 L3 554 L9 560 L16 563 L515 563 L516 562 L519 562 L524 559 L530 552 L531 547 L532 546 L532 533 L529 526 L523 520 L516 517 L16 517 L9 520 L3 526Z M126 0 L124 1 L121 5 L121 466 L127 471 L286 471 L287 470 L297 470 L298 469 L304 469 L305 468 L315 467 L316 466 L323 465 L324 464 L338 460 L341 458 L343 458 L357 451 L359 449 L368 444 L376 437 L377 437 L392 422 L401 409 L408 395 L408 393 L410 390 L410 388 L412 384 L412 381 L413 380 L413 377 L415 372 L415 368 L416 367 L417 350 L418 349 L418 328 L417 327 L417 317 L416 316 L415 304 L414 303 L414 300 L413 299 L413 296 L412 295 L412 292 L411 291 L409 283 L400 264 L391 251 L376 235 L368 229 L368 226 L385 210 L392 200 L400 184 L400 182 L404 172 L404 169 L405 168 L406 158 L407 157 L407 150 L408 149 L408 114 L407 113 L407 106 L406 105 L405 95 L404 94 L403 87 L402 86 L399 75 L391 59 L387 53 L373 37 L372 37 L363 29 L354 23 L351 22 L349 20 L341 16 L339 16 L334 13 L332 13 L329 11 L327 11 L320 8 L317 8 L316 7 L313 7 L312 6 L309 6 L304 4 L300 4 L299 3 L286 2 L285 1 L276 1 L275 0Z M250 273 L267 273 L275 276 L285 287 L288 293 L288 295 L290 299 L290 302 L291 303 L291 309 L292 310 L292 329 L291 330 L291 335 L290 336 L290 339 L289 340 L288 345 L284 352 L277 359 L269 363 L249 363 L246 359 L246 277 L247 275Z M250 107 L259 107 L260 108 L264 108 L274 113 L280 120 L282 124 L282 126 L284 130 L284 134 L285 135 L285 156 L284 157 L284 161 L280 171 L278 174 L271 180 L267 182 L260 183 L259 184 L250 184 L248 183 L246 180 L246 111 L247 109Z'

let seq = 0

export function BMark({ th = BRAND, size = 30 }: { th?: SportTheme; size?: number }) {
  const id = useMemo(() => `bmark${++seq}`, [])
  const w = Math.round((size * B_W) / B_H)
  return (
    <Svg width={w} height={size} viewBox={`0 0 ${B_W} ${B_H}`}>
      <Defs>
        <LinearGradient id={id} x1="0" y1="0" x2="0.6" y2="1">
          <Stop offset="0.15" stopColor={th.primary} />
          <Stop offset="0.95" stopColor={th.secondary} />
        </LinearGradient>
      </Defs>
      <Path d={B_PATH} fill={`url(#${id})`} fillRule="evenodd" />
    </Svg>
  )
}

export function Logo({ th = BRAND, size = 30 }: { th?: SportTheme; size?: number }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 9 }}>
      <BMark th={th} size={size} />
      <Text style={{ fontFamily: F.condHeavy, fontSize: 22, letterSpacing: 1.4, color: T.white }}>BASELINE</Text>
    </View>
  )
}
