// Signed in, not entitled. Says what Baseline is and offers the way in: Apple
// In-App Purchase on every storefront (App Review 3.1.1, 2026-10-27 — see
// lib/iap.ts), and on the US storefront only, the website's Stripe checkout
// as well (ruling 2; Apple allows the link there alongside its own purchase).
import { useEffect, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'
import { Redirect, router } from 'expo-router'
import { Screen } from '@/components/Screen'
import { Button, Card, Disclaimer, Muted } from '@/components/ui'
import { useSession } from '@/lib/session'
import { isUSStorefront } from '@/lib/region'
import { availablePlans, BillingConfig, fetchBillingConfig, openCheckout, Plan } from '@/lib/billing'
import { IAP_ENABLED } from '@/lib/iap'
import { AppleSubscribe } from '@/components/AppleSubscribe'
import { PreviewButton } from '@/components/PreviewBar'
import { F, T } from '@/theme'
import { FooterLinks } from './welcome'

const PLAN_LABEL: Record<Plan, string> = { weekly: 'Weekly · free trial', monthly: 'Monthly' }

export default function Locked() {
  const { me, refresh, signOut, status } = useSession()
  const us = isUSStorefront()
  const [cfg, setCfg] = useState<BillingConfig | null>(null)
  const [buying, setBuying] = useState<Plan | null>(null)
  const [buyErr, setBuyErr] = useState<string | null>(null)
  useEffect(() => {
    if (!us) return
    let alive = true
    fetchBillingConfig().then(c => { if (alive) setCfg(c) }).catch(() => {})
    return () => { alive = false }
  }, [us])
  const plans = us ? availablePlans(cfg) : []
  const buy = async (plan: Plan) => {
    setBuying(plan); setBuyErr(null)
    try { await openCheckout(plan, me?.discord_id || '') }
    catch (e: any) { setBuyErr(e?.body?.detail || e?.message || 'Could not open checkout') }
    finally { setBuying(null) }
  }
  if (status === 'active') return <Redirect href="/(tabs)" />
  if (status === 'signed-out') return <Redirect href="/welcome" />
  const who = me?.username || me?.email || 'your account'
  const inServer = me?.reason !== 'not_in_server'
  // Signed in as an App Store purchase (no account, FREEZE_LOG 121) that has ended.
  const guest = !!me?.guest

  return (
    <Screen>
      <View style={s.brand}>
        <Text style={s.wordmark}>BASE<Text style={{ color: T.green }}>LINE</Text></Text>
      </View>

      <Card>
        <Text style={s.h}>{guest ? 'Your subscription has ended' : 'No active membership'}</Text>
        <Muted size={13}>
          {guest ? 'The App Store subscription this iPhone was using is no longer active. Subscribe again below, or sign in to an account that has a membership.'
                 : `You're signed in as ${who}, but this account doesn't have an active Baseline membership right now.`}
        </Muted>
      </Card>

      <Card style={{ marginTop: T.s3 }}>
        <Text style={s.h}>What Baseline is</Text>
        <Muted size={13}>
          Daily player-prop projections for tennis, NFL and NBA with model-ranked boards, a Pick of the Day,
          a graded public record, and on-demand projections for any player and line.
        </Muted>
      </Card>

      {!inServer && me?.invite_url ? (
        <Muted size={12} style={{ marginTop: 10 }}>Members need to be in the Baseline Discord server for the role to apply.</Muted>
      ) : null}

      <PreviewButton />

      <AppleSubscribe />

      {plans.length > 0 ? (
        <Card style={{ marginTop: T.s3 }}>
          <Text style={s.h}>{IAP_ENABLED ? 'Or subscribe on the web' : 'Subscribe'}</Text>
          <Muted size={12}>Opens secure checkout in your browser. Your membership activates here as soon as it completes.</Muted>
          {plans.map(p => (
            <Button key={p} label={PLAN_LABEL[p]} kind={IAP_ENABLED ? 'ghost' : 'primary'} onPress={() => buy(p)}
                    busy={buying === p} disabled={buying !== null} style={{ marginTop: T.s2 }} />
          ))}
          {buyErr ? <Text style={s.err}>{buyErr}</Text> : null}
        </Card>
      ) : null}

      <Button label="Check again" kind="ghost" onPress={refresh} style={{ marginTop: T.s4 }} />
      {guest ? <Button label="Sign in or create an account" kind="ghost" onPress={() => router.push('/sign-in')} /> : null}
      <Button label="Sign out" kind="quiet" onPress={async () => { await signOut(); router.replace('/welcome') }} />

      <Disclaimer />
      <FooterLinks />
    </Screen>
  )
}

const s = StyleSheet.create({
  brand: { alignItems: 'center', marginTop: T.s5, marginBottom: T.s4 },
  wordmark: { fontFamily: F.condHeavy, fontSize: 30, letterSpacing: 6, color: T.white },
  h: { fontFamily: F.condBlack, fontSize: 18, color: T.white, marginBottom: 6 },
  err: { color: T.red, fontFamily: F.bodyMed, fontSize: 12.5, marginTop: 8 },
})
