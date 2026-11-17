// The 60-second preview — the app, before buying. Operator 2026-10-27:
// "there should be a preview of the app as well that lasts 60 seconds, people
// want to see what they're buying before they buy it".
//
// AN ACCOUNT FIRST, ONCE PER ACCOUNT AND ONCE PER DEVICE, AND NO PICKS
// (operator 2026-11-17, FREEZE_LOG 100): "we should implement an account
// needing to be made for the preview and limit it per account and device.
// also, if the device/account is accessed without a subscription, the picks
// tab should not be visible". The backend runs the clocks (/api/preview/status,
// backend src/app_preview.py): it answers only a signed-in account, spends the
// account's preview and this phone's together, and hands back a pass that is
// tied to the account and never opens the posted picks. The phone is known by
// its install id — a random UUID in the keychain, which survives a reinstall,
// so deleting the app does not buy another minute. It is sent on this call
// only.
import * as SecureStore from 'expo-secure-store'
import { Platform } from 'react-native'
import { api, ApiError } from './api'

const KEY = 'baseline.install'

function uuid4(): string {
  const h = '0123456789abcdef'
  let s = ''
  for (let i = 0; i < 36; i++) {
    if (i === 8 || i === 13 || i === 18 || i === 23) { s += '-'; continue }
    if (i === 14) { s += '4'; continue }
    const r = Math.floor(Math.random() * 16)
    s += h[i === 19 ? (r & 0x3) | 0x8 : r]
  }
  return s
}

// If the keychain cannot be read, one id for this launch rather than a new one
// per ask. The account's own clock still holds either way.
let _fallback: string | null = null
const fallback = () => (_fallback ??= uuid4())

export async function installId(): Promise<string> {
  if (Platform.OS === 'web') {
    try {
      const v = globalThis.localStorage?.getItem(KEY)
      if (v) return v
      const n = uuid4(); globalThis.localStorage?.setItem(KEY, n); return n
    } catch { return fallback() }
  }
  try {
    const v = await SecureStore.getItemAsync(KEY)
    if (v) return v
    const n = uuid4()
    await SecureStore.setItemAsync(KEY, n)
    return n
  } catch {
    return fallback()
  }
}

// Why a preview was refused (backend _app_preview_status):
//   sign_in_required  no account yet
//   account_used      this account has had its preview
//   device_used       this phone has had its preview (on any account)
//   unavailable       the backend could not read the clocks; try again
export type PreviewReason = 'sign_in_required' | 'account_used' | 'device_used' | 'unavailable' | string

export type PreviewStatus = {
  allowed: boolean
  remaining_seconds: number
  window_seconds: number
  expired?: boolean
  pass?: string
  reason?: PreviewReason
}

export async function requestPreview(): Promise<PreviewStatus> {
  const id = await installId()
  try {
    return await api.get<PreviewStatus>('/api/preview/status', undefined, undefined, undefined, { 'x-app-device': id })
  } catch (e) {
    // The refusals that arrive as an error status carry their reason in the body.
    const reason = e instanceof ApiError ? (e.body as any)?.reason : null
    if (reason) return { allowed: false, remaining_seconds: 0, window_seconds: 60, reason }
    throw e
  }
}

// A refusal that will not change by asking again (the clock is spent).
export const previewSpent = (reason?: PreviewReason | null) =>
  reason === 'account_used' || reason === 'device_used'

export function previewMessage(reason?: PreviewReason | null): string {
  switch (reason) {
    case 'sign_in_required': return 'Sign in or create a free account to start your preview.'
    case 'account_used': return 'This account has already had its free preview. Subscribe to keep going.'
    case 'device_used': return 'This iPhone has already had its free preview. Subscribe to keep going.'
    default: return 'The preview is not available right now. Try again in a moment.'
  }
}
