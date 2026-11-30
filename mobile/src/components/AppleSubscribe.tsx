// Subscribe with Apple — the In-App Purchase card on the welcome and locked
// screens, and the app-wide listener that turns a purchase into a membership.
// See lib/iap.ts for why (App Review 3.1.1) and how the backend checks it.
//
// WHAT APPLE REQUIRES ON THIS CARD (guideline 3.1.2): each plan's title,
// length and price as the App Store states them (displayPrice, localized),
// the free trial and what it turns into, the auto-renewal terms, a way to
// restore purchases, and working links to the Terms of Use and the Privacy
// Policy. All of it comes from StoreKit — no price is typed here.
//
// StoreKit is loaded only on iOS (require inside the iOS-only components), so
// the web export the store screenshots are rendered from never touches it.
//
// NO ACCOUNT NEEDED (App Review 2026-11-30, guideline 5.1.1(v); FREEZE_LOG
// 121): signed out, Subscribe opens Apple's sheet straight away and the
// purchase signs the app in (lib/iap.ts claimPurchases); Restore Purchases
// does the same. Signing in to an account is optional and can come later.
import { useEffect, useRef, useState } from 'react'
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native'
import { Button, Card, Muted } from '@/components/ui'
import { PRIVACY_URL } from '@/components/AccountSheet'
import { useSession } from '@/lib/session'
import { accountToken, claimPurchases, IAP_ENABLED, IAP_MONTHLY, IAP_SKUS, IAP_WEEKLY, isOurs,
         reportPurchases, TERMS_URL } from '@/lib/iap'
import { F, T } from '@/theme'

const PERIOD: Record<string, string> = { day: 'day', week: 'week', month: 'month', year: 'year' }

// THE BILLING PERIOD FROM THE UNIT AND ITS COUNT. StoreKit reports a weekly
// plan as SEVEN DAYS — build 12 printed the unit alone and showed the weekly
// plan as "$10.00 / day" (2026-10-27). Seven days reads as a week; any other
// count is spelled out ("3 months").
function periodText(unit?: string | null, count?: string | number | null, fallback = 'month'): string {
  let u = PERIOD[String(unit || '')] || ''
  let n = Number(count || 1) || 1
  if (!u) return fallback
  if (u === 'day' && n % 7 === 0) { u = 'week'; n = n / 7 }
  return n === 1 ? u : `${n} ${u}s`
}

function planLines(p: any): { title: string; price: string; trial: string | null } {
  const unit = periodText(p?.subscriptionPeriodUnitIOS, p?.subscriptionPeriodNumberIOS,
                          p?.id === IAP_WEEKLY ? 'week' : 'month')
  const price = `${p?.displayPrice ?? ''} / ${unit}`
  let trial: string | null = null
  const intro = (p?.subscriptionOffers || []).find((o: any) => o?.type === 'introductory' && o?.paymentMode === 'free-trial')
  if (intro || p?.introductoryPricePaymentModeIOS === 'free-trial') {
    // The offer's own length (3 days, as App Store Connect has it); the
    // plain "Free trial" wording only if StoreKit gives no period.
    const n = Number(intro?.period?.value || 0) * Number(intro?.periodCount || 1)
    const u = PERIOD[intro?.period?.unit] || ''
    trial = `${n && u ? `${n}-${u} free trial` : 'Free trial'}, then ${price}`
  }
  return { title: p?.id === IAP_WEEKLY ? 'Weekly' : p?.id === IAP_MONTHLY ? 'Monthly' : (p?.title || 'Membership'), price, trial }
}

export function AppleSubscribe() {
  if (!IAP_ENABLED) return null
  return <AppleSubscribeIOS />
}

function AppleSubscribeIOS() {
  const { useIAP, isUserCancelledError, getAvailablePurchases, requestPurchase } = require('expo-iap')
  const { status, apply, me } = useSession()
  // By the account, not the screen state: a preview runs signed in or out.
  const signedIn = !!me?.authenticated
  // Signed in AS a purchase (no account): a purchase or restore re-claims, so
  // a new subscription replaces an ended one (FREEZE_LOG 121).
  const account = signedIn && !me?.guest
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const { connected, subscriptions, fetchProducts, restorePurchases } = useIAP({
    onPurchaseError: (e: any) => {
      if (!isUserCancelledError(e)) setErr('The purchase did not go through. You have not been charged.')
      setBusy(null)
    },
    onError: () => setErr('The App Store is not reachable right now. Try again in a moment.'),
  })

  useEffect(() => {
    if (connected) fetchProducts({ skus: IAP_SKUS, type: 'subs' }).catch(() => {})
  }, [connected])

  // The purchase itself is turned into a membership by AppleSync (below, app-wide);
  // this screen leaves on its own once the session turns active.
  useEffect(() => {
    if (status === 'active') setBusy(null)
  }, [status])

  const plans = IAP_SKUS.map(id => (subscriptions || []).find((p: any) => p.id === id)).filter(Boolean)

  // Signed out, straight to Apple's sheet: no account is asked for. Signed
  // in, the purchase carries the account's token, so renewals find it.
  const buy = async (sku: string) => {
    setErr(null); setNote(null)
    setBusy(sku)
    try {
      const tok = account ? await accountToken() : null
      // The module's requestPurchase (not this hook's): the success listener
      // that records the purchase is AppleSync's, mounted app-wide.
      await requestPurchase({ request: { apple: { sku, ...(tok ? { appAccountToken: tok } : {}) } }, type: 'subs' })
    } catch (e: any) {
      if (!isUserCancelledError(e)) setErr('The purchase did not go through. You have not been charged.')
      setBusy(null)
    }
  }

  // Signed out, a restore signs in as the purchase (no account); signed in,
  // it is recorded against the account.
  const restore = async () => {
    setErr(null); setNote(null)
    setBusy('restore')
    try {
      await restorePurchases()
      const owned = ((await getAvailablePurchases()) || []).filter((p: any) => isOurs(p?.productId))
      if (!owned.length) { setNote('No Baseline subscription was found on this Apple ID.'); return }
      const tokens = owned.map((p: any) => p.purchaseToken)
      const me = account ? await reportPurchases(tokens) : (await claimPurchases(tokens)).me
      if (me) apply(me)
      if (!me?.active) setNote('This Apple ID\'s Baseline subscription has ended.')
    } catch {
      setErr('Could not restore purchases right now. Try again in a moment.')
    } finally { setBusy(null) }
  }

  return (
    <Card style={{ marginTop: 12 }}>
      <Text style={s.h}>Subscribe</Text>
      <Muted size={12}>
        {account ? 'Billed through your Apple ID. Unlocks the app on this account right away.'
                  : 'Billed through your Apple ID. No account needed: the app unlocks on this iPhone as soon as you subscribe. You can create an account later to use your membership on the website and in Discord.'}
      </Muted>
      {!connected || plans.length === 0 ? (
        <Muted size={12} style={{ marginTop: 10 }}>{connected ? 'Loading plans…' : 'Connecting to the App Store…'}</Muted>
      ) : plans.map((p: any) => {
        const l = planLines(p)
        return (
          <View key={p.id} style={s.plan}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' }}>
              <Text style={s.planTitle}>{l.title}</Text>
              <Text style={s.planPrice}>{l.price}</Text>
            </View>
            {l.trial ? <Text style={s.trial}>{l.trial}</Text> : null}
            <Button label={l.trial ? 'Start free trial' : `Subscribe ${l.title.toLowerCase()}`}
                    onPress={() => buy(p.id)} busy={busy === p.id} disabled={busy !== null} style={{ marginTop: 8 }} />
          </View>
        )
      })}
      <Button label="Restore purchases" kind="quiet" onPress={restore} busy={busy === 'restore'} disabled={busy !== null}
              style={{ marginTop: 6 }} />
      {err ? <Text style={s.err}>{err}</Text> : null}
      {note ? <Text style={s.note}>{note}</Text> : null}
      <Text style={s.legal}>
        Payment is charged to your Apple ID at confirmation of purchase. The subscription renews automatically at the
        price shown unless it is cancelled at least 24 hours before the end of the current period; renewal is charged
        within the 24 hours before the period ends. A free trial converts to a paid subscription when it ends unless
        cancelled before then. Manage or cancel any time in your App Store account settings.
      </Text>
      <View style={s.links}>
        <Pressable onPress={() => Linking.openURL(TERMS_URL)} hitSlop={8}><Text style={s.link}>Terms of Use</Text></Pressable>
        <Pressable onPress={() => Linking.openURL(PRIVACY_URL)} hitSlop={8}><Text style={s.link}>Privacy Policy</Text></Pressable>
      </View>
    </Card>
  )
}

// APP-WIDE: every Apple purchase update (a purchase from the card above, a
// renewal StoreKit delivers, an interrupted purchase finishing later) is sent
// to the backend, and the transaction is finished only once the backend has
// it — an unfinished one is delivered again at the next launch. Once per
// launch, a signed-in account also reports what this Apple ID owns, which
// keeps renewals current and restores a reinstall without a tap.
export function AppleSync() {
  if (!IAP_ENABLED) return null
  return <AppleSyncIOS />
}

function AppleSyncIOS() {
  const { useIAP, getAvailablePurchases } = require('expo-iap')
  const { status, apply, me } = useSession()
  const authed = !!me?.authenticated
  // An account (not a purchase sign-in): purchases are recorded against it.
  // Signed out or signed in as a purchase: they are claimed (FREEZE_LOG 121).
  const account = authed && !me?.guest
  const accountRef = useRef(account)
  accountRef.current = account
  const { finishTransaction } = useIAP({
    onPurchaseSuccess: async (purchase: any) => {
      if (!isOurs(purchase?.productId) || !purchase?.purchaseToken) return
      try {
        // Signed in: recorded against the account. Signed out: the purchase
        // signs the app in by itself, with no account (FREEZE_LOG 121).
        const me = accountRef.current
          ? await reportPurchases([purchase.purchaseToken])
          : (await claimPurchases([purchase.purchaseToken])).me
        if (me) apply(me)
        await finishTransaction({ purchase, isConsumable: false })
      } catch { /* not finished: StoreKit delivers it again next launch */ }
    },
  })
  // Once per launch AND per sign-in: what this Apple ID owns is reported under
  // the session, which keeps renewals current, restores a reinstall without a
  // tap, and links a purchase to an account signed in to later.
  const done = useRef('')
  const who = authed ? `${me?.guest ? 'iap' : ''}|${me?.discord_id || ''}|${me?.email || ''}` : ''
  useEffect(() => {
    if (status === 'loading' || !authed || done.current === who) return
    done.current = who
    ;(async () => {
      try {
        const owned = ((await getAvailablePurchases()) || []).filter((p: any) => isOurs(p?.productId))
        if (!owned.length) return
        const tokens = owned.map((p: any) => p.purchaseToken)
        const me = account ? await reportPurchases(tokens) : (await claimPurchases(tokens)).me
        if (me) apply(me)
      } catch { /* best effort */ }
    })()
  }, [status, authed, who])  // eslint-disable-line react-hooks/exhaustive-deps
  return null
}

const s = StyleSheet.create({
  h: { fontFamily: F.condBlack, fontSize: 18, color: T.white, marginBottom: 6 },
  plan: { marginTop: 12, paddingTop: 10, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.border },
  planTitle: { fontFamily: F.condBlack, fontSize: 16, color: T.white },
  planPrice: { fontFamily: F.condBold, fontSize: 15, color: T.green },
  trial: { fontFamily: F.bodyMed, fontSize: 12.5, color: T.muted, marginTop: 2 },
  err: { color: T.red, fontFamily: F.bodyMed, fontSize: 12.5, marginTop: 8 },
  note: { color: T.muted, fontFamily: F.bodyMed, fontSize: 12.5, marginTop: 8 },
  legal: { fontFamily: F.body, fontSize: 10.5, lineHeight: 15, color: T.muted2, marginTop: 12 },
  links: { flexDirection: 'row', gap: 18, marginTop: 8 },
  link: { fontFamily: F.bodyMed, fontSize: 12, color: T.muted, textDecorationLine: 'underline' },
})
