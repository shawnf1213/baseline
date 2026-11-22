import { useState, useEffect } from 'react'
// Mobile design tokens — the exact Baseline system the app surface uses.
//
// THE iOS APP'S 1.3 COLOURWAY, ON THE WEBSITE (operator, 2026-11-22: "the
// website still looks the same", after the app's redesign: "colorway could
// also be much more interesting and eyecatching"). Still dark (memory: the app
// stays dark) and still the brand green, now on a deep blue-black ground. The
// green is paired with cyan and violet; OVER runs green → cyan and UNDER runs
// rose → orange (G below). Values match mobile/src/theme.ts.
export const T = {
  bg:       '#05070D',
  bgElev:   '#090D16',
  card:     '#0B1019',
  cardHi:   '#101726',
  border:   '#1A2233',
  green:    '#00E676',
  greenDim: '#00B862',
  cyan:     '#22D3EE',
  violet:   '#8B5CF6',
  violetHi: '#A78BFA',
  orange:   '#FF8A4C',
  red:      '#FF4D6D',
  amber:    '#FFB627',
  white:    '#FFFFFF',
  muted:    '#A3ADC2',
  muted2:   '#646E84',
  font:     '"Barlow", -apple-system, BlinkMacSystemFont, sans-serif',
  cond:     '"Barlow Condensed", sans-serif',

  // ── THE LANDING PAGE'S LANGUAGE, BROUGHT INSIDE ────────────────────────────
  // The app and its own front door looked like two products. These are the
  // pieces that make them one: the same dark ground, the same translucent
  // surfaces, the same accents. Landing.jsx still carries its own copies
  // because it must render before any of this loads.
  ground:   '#04060B',
  blue:     '#4F8CFF',

  // GLASS WITHOUT backdrop-filter. index.css records why: blurring every card
  // forced a full-screen composite per card per frame and tanked scrolling. A
  // translucent gradient over the mesh ground gives the same read for free —
  // the background shows through because the fill is semi-transparent, not
  // because the GPU resampled it. Cool-tinted since the 1.3 colourway.
  glass:     'linear-gradient(160deg, rgba(150,170,255,0.075), rgba(255,255,255,0.012))',
  glassHi:   'linear-gradient(160deg, rgba(150,170,255,0.11), rgba(255,255,255,0.03))',
  glassLine: 'rgba(150,170,255,0.13)',
  glassLineHi: 'rgba(170,190,255,0.24)',

  // Spacing scale. The app grew on ad-hoc 8/10/11/12/14px values, which is why
  // nothing lined up between screens.
  s1: 6, s2: 10, s3: 14, s4: 20, s5: 28, s6: 40,
  r1: 10, r2: 14, r3: 18, r4: 24,
}

// The gradient the landing page uses on its headline. Applied as text fill, so
// a page title on the board reads as the same product as the one on the hero.
export const HEADLINE_FILL = {
  background: 'linear-gradient(100deg, #FFFFFF 12%, #C9F5DC 58%, #7BE3A8)',
  WebkitBackgroundClip: 'text', backgroundClip: 'text',
  WebkitTextFillColor: 'transparent',
}

// The revamp's flat panel (2026-10-21): the screener's surface, shared by the
// prop page and every screen drawn in its format.
export const FLAT_PANEL = { padding: 14, marginBottom: T.s2, background: T.card,
                            border: `1px solid ${T.glassLine}`, borderRadius: 14, boxShadow: 'none' }

// THE GRADIENTS (the app's 1.3 set). `over` and `under` are a lean's colours,
// `brand` the mark's sweep, `cta` the primary button, `violet` the market and
// ratings (kept apart from the model's green), `gold` the schedule.
export const G = {
  over:    ['#00E676', '#22D3EE'],
  under:   ['#FF4D6D', '#FF8A4C'],
  neutral: ['#7C869C', '#4B5468'],
  brand:   ['#00E676', '#22D3EE', '#8B5CF6'],
  cta:     ['#00E676', '#2DE2C4'],
  violet:  ['#8B5CF6', '#4F8CFF'],
  gold:    ['#FFB627', '#FF8A4C'],
  sky:     ['#22D3EE', '#4F8CFF'],
}
// A CSS linear-gradient from one of the sets above.
export const grad = (colors, deg = 135) => `linear-gradient(${deg}deg, ${colors.join(', ')})`

// Surface accent colors (shared with desktop constants).
export const SURFACE_TINT = { Hard: '#42A5F5', Clay: '#EF6C00', Grass: '#2E7D32' }

// Safe-area insets for notched phones (used by the bottom nav + sheets).
export const SAFE_BOTTOM = 'env(safe-area-inset-bottom, 0px)'
export const SAFE_TOP = 'env(safe-area-inset-top, 0px)'


// ── DESKTOP BREAKPOINT ───────────────────────────────────────────────────────
// 1024 rather than 900: between the two a laptop window is wide enough to trip
// a desktop layout but not wide enough to hold a sidebar AND two columns of
// cards without either being cramped.
export const WIDE_PX = 1024

export function useIsWide() {
  // matchMedia rather than a resize listener. It fires for anything that
  // actually changes which layout applies — a window drag, a rotation, a
  // browser zoom, a DPI change — whereas 'resize' misses some of those, and it
  // costs one listener instead of running a comparison on every resize frame.
  const query = `(min-width: ${WIDE_PX}px)`
  const get = () => typeof window !== 'undefined'
    && !!window.matchMedia && window.matchMedia(query).matches
  const [wide, setWide] = useState(get)
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const mq = window.matchMedia(query)
    const on = (e) => setWide(e.matches)
    // addListener is the Safari < 14 spelling; still worth keeping since this
    // is a phone-first app and an old iOS device would otherwise never update.
    if (mq.addEventListener) mq.addEventListener('change', on)
    else mq.addListener(on)
    setWide(mq.matches)          // re-sync in case it changed before we attached
    return () => {
      if (mq.removeEventListener) mq.removeEventListener('change', on)
      else mq.removeListener(on)
    }
  }, [query])
  return wide
}
