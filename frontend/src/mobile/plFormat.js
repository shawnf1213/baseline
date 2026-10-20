// Money and dates for the P/L tab, the slip and the chart, so all three print
// a number the same way.
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
const usd0 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD',
                                              maximumFractionDigits: 0 })

export const money = (v) => (Number.isFinite(v) ? usd.format(v) : '—')

// SIGNED, WITH A TRUE MINUS. The sign is part of the number, so a P/L never
// relies on its colour alone to say which way it went.
export function signed(v, compact = false) {
  if (!Number.isFinite(v)) return '—'
  const s = (compact && Math.abs(v) >= 1000 ? usd0 : usd).format(Math.abs(v))
  return v > 0.004 ? `+${s}` : v < -0.004 ? `−${s}` : s
}

export function pct(v) {
  if (v == null || !Number.isFinite(v)) return '—'
  const s = Math.abs(v * 100).toFixed(1)
  return `${v > 0.0004 ? '+' : v < -0.0004 ? '−' : ''}${s}%`
}

// "Oct 20" in ET, the slates' clock.
export function shortDate(iso) {
  const t = Date.parse(iso || '')
  if (!Number.isFinite(t)) return ''
  return new Date(t).toLocaleDateString('en-US',
    { month: 'short', day: 'numeric', timeZone: 'America/New_York' })
}
