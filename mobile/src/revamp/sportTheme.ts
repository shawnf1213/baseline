// ── EVERY SPORT IN ITS OWN COLOURS (operator 2026-11-23, iOS 1.4) ─────────────
// "everything should not be rainbow gradient, every sport and esport should
// have colors matching the sport so tennis has accents of green nba has
// accents of yellow and blue red and white because of the nba logo, nfl same
// thing accents of brown, cs2 accents of blue and orange because of the logo"
//
// The same table the website's revamp uses (frontend/src/revamp/sportTheme.js):
// `primary` leads (active pill, card stripe, ring, buttons), `secondary` /
// `highlight` support (best price, ★, the B's second colour), `on` is the text
// on a primary fill. OVER / UNDER keep their own plain green and red.
import { createContext, useContext } from 'react'

export type SportTheme = {
  primary: string; secondary: string; tertiary: string; on: string; name: string; highlight?: string
}

export const SPORT_THEME: Record<string, SportTheme> = {
  tennis: { primary: '#3DDC6B', secondary: '#D7FF3A', tertiary: '#FFFFFF', on: '#04140A', name: 'court green · ball yellow' },
  nba:    { primary: '#2F6FEB', secondary: '#E8293F', tertiary: '#FFFFFF', highlight: '#FFC72C', on: '#FFFFFF', name: 'NBA blue · red · white · yellow' },
  nfl:    { primary: '#2B5FD0', secondary: '#B9773F', tertiary: '#E23B3B', on: '#FFFFFF', name: 'NFL navy · football brown · red' },
  nhl:    { primary: '#A7C4DE', secondary: '#E8EEF5', tertiary: '#5F7D9C', on: '#06101A', name: 'ice · silver · white' },
  mlb:    { primary: '#2E5BB8', secondary: '#E0313B', tertiary: '#FFFFFF', on: '#FFFFFF', name: 'navy · red' },
  wnba:   { primary: '#FF6A13', secondary: '#2C3E8C', tertiary: '#FFFFFF', on: '#160700', name: 'WNBA orange · navy' },
  cbb:    { primary: '#1C9BE0', secondary: '#FFFFFF', tertiary: '#0B5E9E', on: '#04131D', name: 'NCAA blue' },
  cfb:    { primary: '#1C9BE0', secondary: '#B9773F', tertiary: '#FFFFFF', on: '#04131D', name: 'NCAA blue · football brown' },
  soccer: { primary: '#22A559', secondary: '#FFFFFF', tertiary: '#0E5E31', on: '#03140A', name: 'pitch green' },
  ufc:    { primary: '#E0262B', secondary: '#C9A227', tertiary: '#FFFFFF', on: '#FFFFFF', name: 'UFC red · gold' },
  cs2:    { primary: '#F0952D', secondary: '#4A84DB', tertiary: '#FFFFFF', on: '#1A0D00', name: 'CS2 orange · blue' },
  dota2:  { primary: '#E5432E', secondary: '#D9D9D9', tertiary: '#8A1C12', on: '#FFFFFF', name: 'Dota red' },
  lol:    { primary: '#C8AA6E', secondary: '#0AC8B9', tertiary: '#F0E6D2', on: '#1A1305', name: 'LoL gold · hextech teal' },
  val:    { primary: '#FF4655', secondary: '#ECE8E1', tertiary: '#BD3944', on: '#FFFFFF', name: 'Valorant red · off-white' },
}

// No sport chosen (onboarding, the brand): Baseline's own green, solid.
export const BRAND: SportTheme = { primary: '#00E676', secondary: '#FFFFFF', tertiary: '#A3ADC2', on: '#04140A', name: 'Baseline green' }

// The lean's colours, the same on every sport, never a gradient.
export const LEAN = { over: '#22D36B', under: '#FF4D6D', onOver: '#03140A', onUnder: '#FFFFFF' }

export const themeFor = (sport?: string | null): SportTheme => (sport && SPORT_THEME[sport]) || BRAND
export const hl = (th: SportTheme) => th.highlight || th.secondary

// '#RRGGBB' + alpha 0..1 -> rgba(), for tints and glows of a theme colour.
export function tint(hex: string, a: number): string {
  const h = String(hex || '#000000').replace('#', '')
  const full = h.length === 3 ? h.split('').map(c => c + c).join('') : h
  const n = parseInt(full, 16)
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`
}

export const ThemeCtx = createContext<SportTheme>(BRAND)
export const useTheme = () => useContext(ThemeCtx)
