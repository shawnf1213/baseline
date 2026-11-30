// Apple In-App Purchase — the App Store's way in to the same membership the
// website sells through Stripe (App Review, 2026-10-27, guideline 3.1.1: "The
// paid digital content, services, or subscriptions included in or accessed by
// the app must be available for purchase in the app using In-App Purchase").
//
// Operator 2026-10-27: same prices as the website ($10 a week with the 3-day
// free trial, $30 a month) and full membership for an Apple subscriber. The
// products live in App Store Connect (group "Baseline Membership"); the
// backend verifies every StoreKit 2 signed transaction against Apple's root
// certificate and writes it to the same subscriptions table Stripe does
// (backend/src/apple_iap.py), so the member gate and /api/auth/me need no
// second path.
//
// NO ACCOUNT NEEDED TO BUY (App Review 2026-11-30, guideline 5.1.1(v):
// "revise the app to not require users to register before purchasing In-App
// Purchase products that are not account based"; FREEZE_LOG 121). Signed out,
// the purchase goes straight to Apple's sheet, and the app signs in AS the
// purchase (claimPurchases: the backend's session kind "iap", no personal
// data). Restore Purchases does the same on any iPhone with the Apple ID.
// Signing in to an account stays optional, any time: the app then reports its
// purchases under the account (syncOwned), which links the membership to it
// for the website and the Discord role. Signed in, a purchase carries the
// account's appAccountToken as before.
import { Platform } from 'react-native'
import { api } from './api'
import { setSession, type Me } from './auth'

export const IAP_WEEKLY = 'com.baselineev.app.weekly'
export const IAP_MONTHLY = 'com.baselineev.app.monthly'
export const IAP_SKUS = [IAP_MONTHLY, IAP_WEEKLY]

// iOS only: the web export (store screenshots) and Android never load StoreKit.
export const IAP_ENABLED = Platform.OS === 'ios'

export const TERMS_URL = 'https://baselineev.com/terms'
export const APPLE_SUBSCRIPTIONS_URL = 'https://apps.apple.com/account/subscriptions'

export async function accountToken(): Promise<string | null> {
  try {
    const r = await api.post<{ token?: string }>('/api/iap/apple/token')
    return r?.token || null
  } catch {
    return null
  }
}

// Hand the signed transactions (StoreKit 2 JWS) to the backend; it verifies
// them and answers with the fresh /api/auth/me so the app can unlock at once.
export async function reportPurchases(jws: string[]): Promise<Me | null> {
  const list = jws.filter(Boolean)
  if (!list.length) return null
  const r = await api.post<{ me?: Me; verified?: { ok?: boolean; errors?: string[] } }>(
    '/api/iap/apple/verify', { transactions: list })
  return r?.me ?? null
}

// SIGNED OUT: the purchase is the sign-in. The backend verifies the signed
// transactions and, when one is active, answers with a session for the
// purchase itself, kept in the keychain like any other. `ended`: verified,
// nothing active on this Apple ID; `not_verified`: nothing Apple-signed.
export async function claimPurchases(jws: string[]): Promise<{ me: Me | null; reason?: string }> {
  const list = jws.filter(Boolean)
  if (!list.length) return { me: null, reason: 'not_verified' }
  const r = await api.post<{ session?: string | null; me?: Me & { reason?: string } }>(
    '/api/iap/apple/claim', { transactions: list })
  if (!r?.session) return { me: null, reason: r?.me?.reason || 'not_verified' }
  await setSession(r.session)
  return { me: r.me ?? null }
}

// What this Apple ID owns of ours, as signed transactions. StoreKit is loaded
// lazily (iOS only), and the connection is the one AppleSync keeps open.
export async function ownedPurchaseTokens(): Promise<string[]> {
  if (!IAP_ENABLED) return []
  const { getAvailablePurchases } = require('expo-iap')
  const owned = ((await getAvailablePurchases()) || []).filter((p: any) => isOurs(p?.productId))
  return owned.map((p: any) => p.purchaseToken).filter(Boolean)
}

// SIGNED IN (after signing in from a purchase sign-in, or once per launch):
// report what this Apple ID owns under the account, which links the purchase
// to it. Null when there is nothing to report or StoreKit is unavailable.
export async function syncOwned(): Promise<Me | null> {
  try {
    const tokens = await ownedPurchaseTokens()
    return tokens.length ? await reportPurchases(tokens) : null
  } catch {
    return null
  }
}

export const isOurs = (productId?: string | null) => !!productId && IAP_SKUS.includes(productId)
