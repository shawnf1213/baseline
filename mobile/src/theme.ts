// Baseline design tokens.
//
// THE APP'S OWN COLOURWAY SINCE 1.3 (operator, 2026-11-21: "colorway could
// also be much more interesting and eyecatching"). It began as a 1:1 port of
// the website's theme.js (operator ruling 4); the app now has its own, still
// dark (memory: the app stays dark) and still on the brand green. The ground
// is a deep blue-black rather than neutral black, so coloured light reads
// against it. The green is paired with cyan and violet, OVER runs green →
// cyan, and UNDER runs rose → orange. Every key the screens already read is
// kept; the gradients are new (G below). The website keeps its palette until
// the operator says otherwise.
//
// Two things that cannot port literally, and what they became:
//
//   glass    the web uses a CSS linear-gradient with a 0.052 -> 0.014 white
//            alpha. React Native has no CSS gradients without a native module,
//            and the web deliberately avoids backdrop blur (it tanked scrolling
//            there and would here). A flat translucent fill at the gradient's
//            midpoint plus the same hairline border gives the same read over
//            the dark ground — the surface shows through because the fill is
//            semi-transparent, which is the whole trick on the web too.
//
//   fonts    "Barlow" and "Barlow Condensed" are loaded through
//            @expo-google-fonts in the root layout. Font FAMILY names are the
//            PostScript-style names those packages register, listed in `font`
//            below, so a screen never hardcodes a string that the loader did
//            not actually register.

export const T = {
  bg:        '#05070D',
  bgElev:    '#090D16',
  ground:    '#04060B',
  card:      '#0B1019',
  cardHi:    '#101726',
  border:    '#1A2233',
  green:     '#00E676',
  greenDim:  '#00B862',
  cyan:      '#22D3EE',
  violet:    '#8B5CF6',
  violetHi:  '#A78BFA',
  orange:    '#FF8A4C',
  red:       '#FF4D6D',
  amber:     '#FFB627',
  blue:      '#4F8CFF',
  white:     '#FFFFFF',
  muted:     '#A3ADC2',
  muted2:    '#646E84',

  // Glass, drawn with expo-linear-gradient: a cool-tinted wash over the
  // blue-black ground, with a hairline. Blur stays off for scroll performance.
  // The flat values are for surfaces that cannot host a gradient view
  // (inputs, tab chips).
  glassStops:   ['rgba(150,170,255,0.075)', 'rgba(255,255,255,0.012)'] as const,
  glassHiStops: ['rgba(150,170,255,0.11)', 'rgba(255,255,255,0.03)'] as const,
  glass:       'rgba(140,160,255,0.045)',
  glassHi:     'rgba(140,160,255,0.075)',
  glassLine:   'rgba(150,170,255,0.13)',
  glassLineHi: 'rgba(170,190,255,0.24)',

  // Spacing and radius scales — identical to the web so the two line up.
  s1: 6, s2: 10, s3: 14, s4: 20, s5: 28, s6: 40,
  r1: 10, r2: 14, r3: 18, r4: 24,
} as const

// CSS `160deg` is measured clockwise from "to top", so the gradient runs from
// the top-right-ish edge toward the bottom-left: start/end points below are the
// unit-square equivalent of that angle.
export const GLASS_DIR = { start: { x: 0.68, y: 0 }, end: { x: 0.32, y: 1 } } as const

// THE GRADIENTS (1.3). Each pair runs left → right (or top → bottom on a bar).
// `over` and `under` are a lean's colours; `brand` is the mark's own sweep;
// `cta` is the primary button; `violet` is the market and ratings, kept apart
// from the model's green.
// A gradient: at least two colours (what expo-linear-gradient asks for).
export type Grad = readonly [string, string, ...string[]]

export const G = {
  over:    ['#00E676', '#22D3EE'],
  under:   ['#FF4D6D', '#FF8A4C'],
  neutral: ['#7C869C', '#4B5468'],
  // 1.4: no sweeps outside the shell either (welcome, sign-in, locked): the
  // brand mark and the primary button are the brand green, solid.
  brand:   ['#00E676', '#00E676'],
  cta:     ['#00E676', '#00E676'],
  violet:  ['#8B5CF6', '#4F8CFF'],
  gold:    ['#FFB627', '#FF8A4C'],
} as const

// ── 1.4: THE SPORT'S COLOURS, LENT TO THE CLASSIC SCREENS ────────────────────
// The revamp shell embeds the classic Project and Picks screens. The operator
// (11/23): "everything should not be rainbow gradient, every sport and esport
// should have colors matching the sport". While the shell runs, the accent
// tokens above are repainted IN PLACE (the gradient arrays spliced, so a screen
// that captured G.over still follows): every sweep becomes one colour, OVER /
// UNDER plain green / red. Values captured in a StyleSheet at import keep their
// 1.3 colour; the gradients and inline accents follow.
const _ORIG = { T: { ...T } as Record<string, unknown>,
                G: Object.fromEntries(Object.entries(G).map(([k, v]) => [k, [...v]])) as Record<string, string[]> }
const _fill = (arr: readonly string[], ...cols: string[]) => { (arr as string[]).splice(0, arr.length, ...cols) }

export function applyAccent(theme: { primary: string; secondary: string; highlight?: string },
                            lean: { over: string; under: string }) {
  const p = theme.primary
  const h = theme.highlight || theme.secondary
  _fill(G.over, lean.over, lean.over)
  _fill(G.under, lean.under, lean.under)
  _fill(G.brand, p, p)
  _fill(G.cta, p, p)
  _fill(G.violet, p, p)
  _fill(G.gold, h, h)
  Object.assign(T as Record<string, unknown>, { violet: p, violetHi: p, cyan: h, blue: p })
}

export function resetAccent() {
  Object.assign(T as Record<string, unknown>, _ORIG.T)
  for (const [k, v] of Object.entries(_ORIG.G)) _fill((G as Record<string, readonly string[]>)[k], ...v)
}

// Registered font family names. The web stacks `"Barlow", -apple-system`; on
// iOS the fallback is the system font, which is what RN uses when a family is
// missing — so a typo here degrades to San Francisco rather than crashing.
export const F = {
  body:      'Barlow_400Regular',
  bodyMed:   'Barlow_500Medium',
  bodySemi:  'Barlow_600SemiBold',
  cond:      'BarlowCondensed_600SemiBold',
  condBold:  'BarlowCondensed_700Bold',
  condBlack: 'BarlowCondensed_800ExtraBold',
  condHeavy: 'BarlowCondensed_900Black',
} as const

// ── CONVICTION TIERS ─────────────────────────────────────────────────────────
// Copied from bits.jsx tier(): the same thresholds the website and the Discord
// board divider use (80+ elite, 72-79 strong). `weight` orders cards; `rgb` is
// the accent each tier paints with. Nothing here decides a pick — it only
// decides how a number the backend already produced is coloured.
export type Tier = { label: string; weight: number; rgb: string; tone: string }

export function tier(conf: number | null | undefined): Tier {
  const c = typeof conf === 'number' ? conf : -1
  if (c >= 80) return { label: 'ELITE',  weight: 3, rgb: '0,230,118',  tone: T.green }
  if (c >= 72) return { label: 'STRONG', weight: 2, rgb: '0,230,118',  tone: T.green }
  if (c >= 65) return { label: 'LEAN',   weight: 1, rgb: '255,182,39', tone: T.amber }
  return               { label: '',       weight: 0, rgb: '100,110,132', tone: T.muted2 }
}

// OVER / UNDER colouring, shared by every card. Green over, red under — the
// same dots the Discord board prints — plus each side's gradient (G).
export function sideTone(lean: string | null | undefined) {
  const s = (lean || '').toUpperCase()
  if (s === 'OVER')  return { side: 'OVER',  tone: T.green, rgb: '0,230,118', grad: G.over }
  if (s === 'UNDER') return { side: 'UNDER', tone: T.red,   rgb: '255,77,109', grad: G.under }
  return               { side: '',      tone: T.muted2, rgb: '100,110,132', grad: G.neutral }
}
