// ── WHERE A VISITOR CAME FROM (operator, 2026-10-25) ─────────────────────────
// "Add UTM parameters to all checkout links and store source on each
// trial/subscription." The first TAGGED visit wins and is kept 30 days; until
// one arrives, the referring site (t.co, discord.com, whop.com …) stands in,
// and a later tagged visit replaces that untagged guess. Sent with every
// checkout; the backend whitelists and clips it (src/trials.clean_source) and
// stores it on the Stripe subscription and in our own table.
//
// localStorage only, wrapped: private mode or blocked storage just means no
// source, never an error on the page.
const KEY = 'baseline_src'
const TTL = 30 * 24 * 3600 * 1000
const TAGS = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term', 'ref']

function read() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || 'null')
    return s && Date.now() - (s.at || 0) < TTL ? s : null
  } catch { return null }
}

function referrerHost() {
  try {
    const r = document.referrer ? new URL(document.referrer) : null
    return r && r.host !== window.location.host ? r.host : ''
  } catch { return '' }
}

export function captureSource() {
  try {
    const url = new URL(window.location.href)
    const tags = {}
    for (const k of TAGS) {
      const v = url.searchParams.get(k)
      if (v) tags[k] = v.slice(0, 120)
    }
    const prev = read()
    const tagged = Object.keys(tags).length > 0
    if (prev && (prev.tagged || !tagged)) return
    const ref = referrerHost()
    if (!tagged && !ref && prev) return
    localStorage.setItem(KEY, JSON.stringify({
      ...tags, referrer: ref, landing: url.pathname.slice(0, 80), tagged, at: Date.now(),
    }))
  } catch { /* storage unavailable — no source, no harm */ }
}

// What checkout sends: the stored first touch, without our own bookkeeping.
export function currentSource() {
  const s = read()
  if (!s) return null
  const { at, tagged, ...rest } = s   // eslint-disable-line no-unused-vars
  return rest
}
