// The 60-second preview's bar (lib/preview.ts): floats over the tabs, counts
// down, and offers the way in. When the clock runs out the session falls back
// to signed-out or locked and the tabs send the visitor to that screen.
import { useEffect, useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { router } from 'expo-router'
import { useSession } from '@/lib/session'
import { tap } from '@/lib/haptics'
import { F, T } from '@/theme'

export function PreviewBar() {
  const { status, previewUntil, endPreview, me } = useSession()
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (status !== 'preview') return
    const t = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(t)
  }, [status])
  if (status !== 'preview' || previewUntil == null) return null
  const left = Math.max(0, Math.ceil((previewUntil - now) / 1000))
  const subscribe = () => {
    tap()
    endPreview()
    router.replace(me?.authenticated ? '/locked' : '/welcome')
  }
  return (
    <View pointerEvents="box-none" style={s.wrap}>
      <View style={s.bar}>
        <View style={{ flex: 1 }}>
          <Text style={s.title}>Free preview</Text>
          <Text style={s.sub}>{`0:${String(left).padStart(2, '0')} left`}</Text>
        </View>
        <Pressable onPress={subscribe} style={({ pressed }) => [s.btn, pressed && { opacity: 0.85 }]} hitSlop={6}>
          <Text style={s.btnText}>Subscribe</Text>
        </Pressable>
      </View>
    </View>
  )
}

// The way into the preview, on the welcome and locked screens. Once per
// device (the backend's clock); after it, a plain line saying so.
export function PreviewButton() {
  const { startPreview, previewEnded } = useSession()
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const go = async () => {
    tap(); setBusy(true); setMsg(null)
    const r = await startPreview()
    setBusy(false)
    if (r.ok) router.replace('/(tabs)')
    else setMsg(r.message || 'The preview is not available right now.')
  }
  return (
    <View style={{ marginTop: 12 }}>
      {previewEnded ? (
        <Text style={s.ended}>Your free preview has ended. Subscribe to keep going.</Text>
      ) : (
        <Pressable onPress={go} disabled={busy} style={({ pressed }) => [s.pv, (pressed || busy) && { opacity: 0.8 }]}>
          <Text style={s.pvText}>{busy ? 'Opening…' : 'Preview the app free · 60 seconds'}</Text>
          <Text style={s.pvSub}>The whole app, today's boards and picks, before you buy.</Text>
        </Pressable>
      )}
      {msg ? <Text style={s.msg}>{msg}</Text> : null}
    </View>
  )
}

const s = StyleSheet.create({
  pv: { borderRadius: 12, borderWidth: 1, borderColor: `${T.green}66`, backgroundColor: '#0d1a12',
        paddingVertical: 12, paddingHorizontal: 14, alignItems: 'center' },
  pvText: { fontFamily: F.condBlack, fontSize: 15, letterSpacing: 0.8, color: T.green, textTransform: 'uppercase' },
  pvSub: { fontFamily: F.body, fontSize: 12, color: T.muted, marginTop: 3, textAlign: 'center' },
  ended: { fontFamily: F.bodyMed, fontSize: 13, color: T.amber, textAlign: 'center' },
  msg: { fontFamily: F.bodyMed, fontSize: 12.5, color: T.muted, textAlign: 'center', marginTop: 8 },
  wrap: { position: 'absolute', left: 14, right: 14, bottom: 98 },
  bar: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10, paddingHorizontal: 14,
         borderRadius: 14, backgroundColor: '#0f1f15', borderWidth: 1, borderColor: `${T.green}55`,
         shadowColor: '#000', shadowOpacity: 0.5, shadowRadius: 12, shadowOffset: { width: 0, height: 4 } },
  title: { fontFamily: F.condBlack, fontSize: 14, letterSpacing: 0.6, color: T.white, textTransform: 'uppercase' },
  sub: { fontFamily: F.bodyMed, fontSize: 12.5, color: T.green, marginTop: 1 },
  btn: { backgroundColor: T.green, borderRadius: 10, paddingVertical: 9, paddingHorizontal: 16 },
  btnText: { fontFamily: F.condBlack, fontSize: 13, letterSpacing: 0.8, color: '#052e16', textTransform: 'uppercase' },
})
