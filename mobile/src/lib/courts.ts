// The tournament list, fetched once from /api/courts (the backend owns it so
// this picker, the website's and the bot's cannot drift apart). Shape:
// tour → surface → [{ name, cpr }].
import { useEffect, useState } from 'react'
import { fetchCourts } from './api'

export type Court = { name: string; cpr?: number }
export type Courts = Record<string, Record<string, Court[]>>

let cache: Courts | null = null
let inflight: Promise<Courts | null> | null = null

function load() {
  if (!inflight) {
    inflight = fetchCourts()
      .then(d => {
        const tours = d?.tours
        if (!tours || !Object.keys(tours).length) return null
        cache = tours
        return tours
      })
      .catch(() => null)
  }
  return inflight
}

export function useCourts(): Courts {
  const [cfg, setCfg] = useState<Courts>(cache || {})
  useEffect(() => {
    if (cache) return
    let alive = true
    load().then(t => { if (t && alive) setCfg(t) })
    return () => { alive = false }
  }, [])
  return cfg
}

// Lowercase, accent-folded, punctuation dropped, tour tags removed — the same
// normalisation the backend's resolve_court_name applies, so the two agree on
// what "the same venue" means (website ProjectionsTab.jsx::normCourt).
const normCourt = (s: string) => String(s || '')
  .normalize('NFKD').replace(/[̀-ͯ]/g, '')
  .toLowerCase().replace(/\b(atp|wta)\b/g, ' ')
  .replace(/[^a-z0-9 ]/g, ' ').trim().split(/\s+/).filter(Boolean)

// The slate names a tournament the way a broadcast does ("Guadalajara,
// Mexico"); the picker speaks COURT_CPR keys ("Guadalajara WTA"). '' when no
// picker name matches — see venueFor for what to SEND in that case.
export function resolveCourtName(tournament: string, cfg: Courts, tour: string, surface: string) {
  const list = cfg?.[tour]?.[surface] || []
  if (!tournament) return ''
  const exact = list.find(c => c.name === tournament)
  if (exact) return exact.name
  const city = tournament.split(',')[0].trim().toLowerCase()
  if (!city) return ''
  const hit = list.find(c => c.name.toLowerCase().startsWith(city))
  if (hit) return hit.name
  // THE CITY ANYWHERE IN THE NAME, as a whole phrase. The list spells Beijing
  // "China Open Beijing", so a prefix match found nothing, the hand-off sent
  // an empty court and the backend priced on the generic pace — 5.0 OVER on
  // the website against 4.0 UNDER in Discord (2026-10-09).
  const cityT = normCourt(city)
  if (!cityT.length) return ''
  const phrase = list.find(c => {
    const t = normCourt(c.name)
    return t.some((_, i) => cityT.every((w, j) => t[i + j] === w))
  })
  return phrase ? phrase.name : ''
}

// THE VENUE TO SEND: the picker's name when one matches, else the slate's own
// string AS GIVEN — never "no specific venue" for a named event (website port
// 2026-10-27, J4). The backend resolves Sofascore's spelling to its pace index
// and recognises the player's matches at that event from it; an empty court
// throws both away, which is how a Challenger priced on the generic pace here
// while Discord priced the real one.
export const venueFor = (tournament: string, cfg: Courts, tour: string, surface: string) =>
  resolveCourtName(tournament, cfg, tour, surface) || tournament || ''
