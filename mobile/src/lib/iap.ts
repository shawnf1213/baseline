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
// THE MEMBERSHIP IS THE ACCOUNT'S, so buying needs a signed-in account (the
// same email or Discord sign-in the website uses): the purchase carries the
// account's appAccountToken, and Apple's renewal notices find it by that.
import { Platform } from 'react-native'
import { api } from './api'
import type { Me } from './auth'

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

export const isOurs = (productId?: string | null) => !!productId && IAP_SKUS.includes(productId)
