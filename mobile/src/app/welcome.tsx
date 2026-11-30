// Welcome — the first screen a brand-new download sees. Reachable with no
// session at all: what Baseline does, the public record, and the way in —
// Apple In-App Purchase on every storefront (App Review 3.1.1, 2026-10-27),
// with NO ACCOUNT NEEDED to buy (App Review 5.1.1(v), 2026-11-30; FREEZE_LOG
// 121 — see lib/iap.ts), plus, on the US storefront only, the website's
// Stripe checkout.
//
// THE RECORD IS THE PUBLIC ONE. /api/results/summary is the endpoint the
// landing page reads, deliberately public, a few hundred bytes. Pick of the
// Day and live props lead; the all-time figure is shown beneath them, smaller
// but always present, because that endpoint's own contract says quoting the
// headline without all-time is selecting a number rather than reporting one.
import { useEffect, useState } from 'react'
import { ActivityIndicator, Linking, Pressable, StyleSheet, Text, View } from 'react-native'
import { Redirect, router } from 'expo-router'
import { Screen } from '@/components/Screen'
import { Button, Card, Disclaimer, Muted } from '@/components/ui'
import { PRIVACY_URL, SUPPORT_URL } from '@/components/AccountSheet'
import { useSession } from '@/lib/session'
import { fetchSummary } from '@/lib/api'
import { isUSStorefront } from '@/lib/region'
import { availablePlans, BillingConfig, fetchBillingConfig, openCheckout, Plan } from '@/lib/billing'
import { IAP_ENABLED } from '@/lib/iap'
import { AppleSubscribe } from '@/components/AppleSubscribe'
import { PreviewButton } from '@/components/PreviewBar'
import { F, T } from '@/theme'

const PLAN_LABEL: Record<Plan, string> = { weekly: 'Weekly · free trial', monthly: 'Monthly' }

const POINTS = [
  'Daily ranked picks for tennis, NFL and NBA',
  'Projections against any sportsbook line',
  'Every pick graded in public',
  'Player stats and research',
]

type Tally = { wins: number; losses: number; total: number; win_rate: number | null }
type Summary = {
  ready?: boolean
  all_time?: Tally
  live_props?: Tally
  days_active?: number
  potd_month?: { month: string; wins: number; losses: number; tracked: number; win_rate: number | null }
}

function monthName(ym?: string) {
  if (!ym) return 'This month'
  const [y, m] = ym.split('-').map(Number)
  return new Date(Date.UTC(y, (m || 1) - 1, 1)).toLocaleDateString(undefined, { month: 'long', timeZone: 'UTC' })
}

function Stat({ label, t, sub }: { label: string; t?: Tally | null; sub?: string }) {
  const has = t && t.total > 0 && t.win_rate != null
  return (
    <View style={s.stat}>
      <Text style={s.statLabel}>{label}</Text>
      <Text style={[s.statNum, { color: has && (t!.win_rate! >= 50) ? T.green : T.white }]}>
        {has ? `${t!.win_rate!.toFixed(1)}%` : '—'}
      </Text>
      <Text style={s.statSub}>{has ? `${t!.wins}-${t!.losses}` : 'no graded plays'}{sub ? ` · ${sub}` : ''}</Text>
    </View>
  )
}

export default function Welcome() {
  const { status } = useSession()
  const us = isUSStorefront()
  const [sum, setSum] = useState<Summary | null>(null)
  const [cfg, setCfg] = useState<BillingConfig | null>(null)
  const [buying, setBuying] = useState<Plan | null>(null)
  const [buyErr, setBuyErr] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    fetchSummary().then(d => { if (alive) setSum(d) }).catch(() => { if (alive) setSum({ ready: false }) })
    if (us) fetchBillingConfig().then(c => { if (alive) setCfg(c) }).catch(() => {})
    return () => { alive = false }
  }, [us])

  if (status === 'active') return <Redirect href="/(tabs)" />
  if (status === 'locked') return <Redirect href="/locked" />

  const plans = us ? availablePlans(cfg) : []
  const buy = async (plan: Plan) => {
    setBuying(plan); setBuyErr(null)
    try { await openCheckout(plan) }
    catch (e: any) { setBuyErr(e?.body?.detail || e?.message || 'Could not open checkout') }
    finally { setBuying(null) }
  }
  const pm = sum?.potd_month
  const pmTally: Tally | null = pm ? { wins: pm.wins, losses: pm.losses, total: pm.wins + pm.losses, win_rate: pm.win_rate } : null

  return (
    <Screen>
      <View style={s.brand}>
        <Text style={s.wordmark}>BASE<Text style={{ color: T.green }}>LINE</Text></Text>
        <Muted size={13}>Player-prop projections, graded in public</Muted>
      </View>

      <Card>
        <Text style={s.h}>What Baseline does</Text>
        <Text style={s.p}>A model that prices player props and shows its work.</Text>
        {POINTS.map(p => (
          <View key={p} style={s.point}>
            <Text style={s.pointDot}>●</Text>
            <Text style={s.pointText}>{p}</Text>
          </View>
        ))}
      </Card>

      <Card style={{ marginTop: T.s3 }}>
        <Text style={s.h}>The record</Text>
        {sum == null ? (
          <View style={{ paddingVertical: 14, alignItems: 'center' }}><ActivityIndicator color={T.green} /></View>
        ) : !sum.ready ? (
          <Muted>The record is unavailable right now.</Muted>
        ) : (
          <>
            <View style={s.stats}>
              <Stat label={`${monthName(pm?.month)} ⭐`} t={pmTally} sub="Pick of the Day" />
              <Stat label="Live props" t={sum.live_props} sub="all-time" />
            </View>
            <Muted size={11}>
              All-time {sum.all_time && sum.all_time.total > 0 && sum.all_time.win_rate != null
                ? `${sum.all_time.wins}-${sum.all_time.losses} (${sum.all_time.win_rate.toFixed(1)}%)` : '—'}
              {sum.days_active ? ` · ${sum.days_active} days tracked` : ''}
            </Muted>
          </>
        )}
      </Card>

      <PreviewButton />

      <AppleSubscribe />

      {plans.length > 0 ? (
        <Card style={{ marginTop: T.s3 }}>
          <Text style={s.h}>{IAP_ENABLED ? 'Or subscribe on the web' : 'Subscribe'}</Text>
          <Muted size={12}>Checkout opens in your browser.</Muted>
          {plans.map(p => (
            <Button key={p} label={PLAN_LABEL[p]} kind={IAP_ENABLED ? 'ghost' : 'primary'} onPress={() => buy(p)}
                    busy={buying === p} disabled={buying !== null} style={{ marginTop: T.s2 }} />
          ))}
          <View style={s.note}>
            <Text style={s.noteText}>
              Then come back and sign in here with the same Discord account or
              email you used on the website. Your membership is attached to it.
            </Text>
          </View>
          {buyErr ? <Text style={s.err}>{buyErr}</Text> : null}
        </Card>
      ) : null}

      <Button label="Sign in or create an account" kind="ghost" onPress={() => router.push('/sign-in')} style={{ marginTop: T.s4 }} />

      <Disclaimer />
      <FooterLinks />
    </Screen>
  )
}

export function FooterLinks() {
  return (
    <View style={{ flexDirection: 'row', justifyContent: 'center', gap: 18, marginTop: 8 }}>
      <Pressable onPress={() => Linking.openURL(PRIVACY_URL)} hitSlop={8}><Text style={s.link}>Privacy</Text></Pressable>
      <Pressable onPress={() => Linking.openURL(SUPPORT_URL)} hitSlop={8}><Text style={s.link}>Support</Text></Pressable>
    </View>
  )
}

const s = StyleSheet.create({
  brand: { alignItems: 'center', marginTop: T.s5, marginBottom: T.s4, gap: 6 },
  wordmark: { fontFamily: F.condHeavy, fontSize: 34, letterSpacing: 6, color: T.white },
  h: { fontFamily: F.condBlack, fontSize: 18, color: T.white, marginBottom: 6 },
  p: { fontFamily: F.body, fontSize: 14, lineHeight: 21, color: T.muted },
  point: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, marginTop: 8 },
  pointDot: { fontSize: 8, color: T.green, lineHeight: 19 },
  pointText: { fontFamily: F.bodyMed, fontSize: 14, lineHeight: 19, color: T.white, flex: 1 },
  stats: { flexDirection: 'row', marginTop: 6, marginBottom: 10 },
  stat: { flex: 1, minWidth: 0, paddingRight: 8 },
  statLabel: { fontFamily: F.condBold, fontSize: 9.5, letterSpacing: 1, textTransform: 'uppercase', color: T.muted2 },
  statNum: { fontFamily: F.condHeavy, fontSize: 24, lineHeight: 28, marginTop: 2 },
  statSub: { fontFamily: F.body, fontSize: 10.5, color: T.muted2, marginTop: 1 },
  note: { marginTop: T.s3, padding: 10, borderRadius: T.r1, backgroundColor: `${T.amber}14`,
          borderWidth: 1, borderColor: `${T.amber}44` },
  noteText: { fontFamily: F.bodyMed, fontSize: 12.5, lineHeight: 18, color: T.amber },
  err: { color: T.red, fontFamily: F.bodyMed, fontSize: 12.5, marginTop: 8 },
  link: { fontFamily: F.body, fontSize: 12, color: T.muted2, textDecorationLine: 'underline' },
})
