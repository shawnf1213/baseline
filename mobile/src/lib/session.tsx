// The one place the app knows whether it is signed in and whether that
// sign-in is entitled. Every screen reads this; none of them call /api/auth/me
// themselves, so there is exactly one notion of "active" in the app.
//
// Three states and nothing in between:
//   signed-out   no session token in the keychain
//   locked       a session, but /api/auth/me says active: false
//   active       a session with an active membership (or the reviewer flag)
// plus `loading` while the first check runs behind the splash, and
//   preview      the 60-second look at the app before buying (lib/preview.ts,
//                operator 2026-10-27). Signed in only, once per account and
//                once per phone, and without the Picks tab (operator
//                2026-11-17, FREEZE_LOG 100). It ends on its own clock and the
//                state falls back to locked.
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { AppState } from 'react-native'
import { fetchMe, Me, signOut as _signOut } from './auth'
import { registerForPush, unregisterPush } from './push'
import { setPreviewPass } from './api'
import { PreviewReason, previewMessage, previewSpent, requestPreview } from './preview'

type Status = 'loading' | 'signed-out' | 'locked' | 'active' | 'preview'
type Ctx = {
  status: Status
  me: Me | null
  error: string | null
  refresh: () => Promise<void>
  apply: (me: Me) => void
  signOut: () => Promise<void>
  // The preview: when it ends (ms), whether one just ended, whether the
  // backend said this account or phone has had it, start / end it.
  previewUntil: number | null
  previewEnded: boolean
  previewSpentReason: PreviewReason | null
  startPreview: () => Promise<{ ok: boolean; message?: string; reason?: PreviewReason }>
  endPreview: () => void
}

const SessionCtx = createContext<Ctx | null>(null)

function statusOf(me: Me | null): Status {
  if (!me || !me.authenticated) return 'signed-out'
  return me.active ? 'active' : 'locked'
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [error, setError] = useState<string | null>(null)
  const [previewUntil, setPreviewUntil] = useState<number | null>(null)
  const [previewEnded, setPreviewEnded] = useState(false)
  const [previewSpentReason, setPreviewSpentReason] = useState<PreviewReason | null>(null)
  const meRef = useRef<Me | null>(null)
  meRef.current = me
  const untilRef = useRef<number | null>(null)
  untilRef.current = previewUntil

  // A preview in progress keeps the 'preview' state through a re-check; an
  // active membership (bought mid-preview) ends it.
  const settle = useCallback((m: Me | null) => {
    const live = untilRef.current != null && Date.now() < untilRef.current
    if (live && !m?.active) { setStatus('preview'); return }
    if (live && m?.active) { setPreviewPass(null); setPreviewUntil(null) }
    setStatus(statusOf(m))
  }, [])

  const refresh = useCallback(async () => {
    if (untilRef.current != null && Date.now() >= untilRef.current) {
      // Ended while the app was in the background (timers pause there).
      setPreviewPass(null); setPreviewUntil(null); setPreviewEnded(true)
    }
    try {
      const m = await fetchMe()
      setMe(m); settle(m); setError(null)
    } catch {
      // Offline or backend down: keep whatever state we had rather than
      // bouncing a paying member to the sign-in screen. A never-checked
      // session falls to signed-out, which is the safe default.
      setError('Could not reach Baseline')
      setStatus(s => (s === 'loading' ? 'signed-out' : s))
    }
  }, [settle])

  const apply = useCallback((m: Me) => { setMe(m); settle(m); setError(null) }, [settle])
  // The device is forgotten by the backend BEFORE the session is cleared —
  // the unregister call needs it — so a signed-out phone gets nothing.
  const signOut = useCallback(async () => {
    try { await unregisterPush() } catch { /* best effort */ }
    setPreviewPass(null); setPreviewUntil(null); setPreviewSpentReason(null)
    await _signOut(); setMe(null); setStatus('signed-out')
  }, [])

  const endPreview = useCallback((ended = false) => {
    setPreviewPass(null); setPreviewUntil(null)
    if (ended) setPreviewEnded(true)
    setStatus(statusOf(meRef.current))
  }, [])

  // AN ACCOUNT FIRST: a signed-out tap is answered here, without asking the
  // backend, and the button sends the visitor to sign-in.
  const startPreview = useCallback(async () => {
    if (!meRef.current?.authenticated) {
      return { ok: false, reason: 'sign_in_required', message: previewMessage('sign_in_required') }
    }
    try {
      const r = await requestPreview()
      const left = Math.max(0, Math.floor(r?.remaining_seconds || 0))
      if (!r?.allowed || !r?.pass || left <= 0) {
        const reason = r?.reason || 'unavailable'
        if (previewSpent(reason)) setPreviewSpentReason(reason)
        return { ok: false, reason, message: previewMessage(reason) }
      }
      const until = Date.now() + left * 1000
      setPreviewPass({ pass: r.pass, until })
      setPreviewUntil(until); setPreviewEnded(false); setStatus('preview')
      return { ok: true }
    } catch {
      return { ok: false, reason: 'unavailable', message: previewMessage('unavailable') }
    }
  }, [])

  // The preview's own clock: back to the paywall the moment it runs out.
  useEffect(() => {
    if (previewUntil == null) return
    const t = setTimeout(() => endPreview(true), Math.max(0, previewUntil - Date.now()))
    return () => clearTimeout(t)
  }, [previewUntil, endPreview])

  useEffect(() => { refresh() }, [refresh])

  // REGISTER FOR PUSH ONCE PER LAUNCH, when (and only when) the membership is
  // active. A quiet no-op until the EAS project id exists or if permission
  // is declined — nothing here can block the app.
  const pushDone = useRef(false)
  useEffect(() => {
    if (status !== 'active' || pushDone.current) return
    pushDone.current = true
    registerForPush().catch(() => {})
  }, [status])

  // RE-CHECK ON FOREGROUND. Entitlement is a server fact that changes while
  // the app is closed — a cancelled subscription, a role removed — and the
  // website re-checks on every load. Coming back to the foreground is the
  // app's equivalent of a page load.
  useEffect(() => {
    const sub = AppState.addEventListener('change', s => { if (s === 'active') refresh() })
    return () => sub.remove()
  }, [refresh])

  const value = useMemo(() => ({ status, me, error, refresh, apply, signOut,
                                 previewUntil, previewEnded, previewSpentReason, startPreview,
                                 endPreview: () => endPreview(false) }),
                        [status, me, error, refresh, apply, signOut,
                         previewUntil, previewEnded, previewSpentReason, startPreview, endPreview])
  return <SessionCtx.Provider value={value}>{children}</SessionCtx.Provider>
}

export function useSession(): Ctx {
  const c = useContext(SessionCtx)
  if (!c) throw new Error('useSession outside SessionProvider')
  return c
}
