// The 60-second preview — the whole app, before buying. Operator 2026-10-27:
// "there should be a preview of the app as well that lasts 60 seconds, people
// want to see what they're buying before they buy it".
//
// THE WEBSITE'S FREE LOOK, ON THE PHONE. The backend already runs it
// (/api/preview/status, src/gate.py): a server-side clock that starts on the
// first ask, and a signed pass the member routes accept until the window
// closes. The website keys the clock by address; the app sends its install id
// instead (x-app-device), because every phone behind one carrier address would
// otherwise share a single minute. The id is a random UUID in the keychain —
// it survives a reinstall, so deleting the app does not buy another minute —
// and it is sent on this call only.
import * as SecureStore from 'expo-secure-store'
import { Platform } from 'react-native'
import { api } from './api'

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

export async function installId(): Promise<string> {
  if (Platform.OS === 'web') {
    try {
      const v = globalThis.localStorage?.getItem(KEY)
      if (v) return v
      const n = uuid4(); globalThis.localStorage?.setItem(KEY, n); return n
    } catch { return uuid4() }
  }
  try {
    const v = await SecureStore.getItemAsync(KEY)
    if (v) return v
    const n = uuid4()
    await SecureStore.setItemAsync(KEY, n)
    return n
  } catch {
    return uuid4()
  }
}

export type PreviewStatus = {
  allowed: boolean
  remaining_seconds: number
  window_seconds: number
  expired?: boolean
  pass?: string
}

export async function requestPreview(): Promise<PreviewStatus> {
  const id = await installId()
  return api.get<PreviewStatus>('/api/preview/status', undefined, undefined, undefined, { 'x-app-device': id })
}
