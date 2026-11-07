// Sign in — both doors the website has, plus Sign in with Apple, which App
// Review requires beside Discord (guideline 4.8, 2026-11-07).
import { useEffect, useState } from 'react'
import { StyleSheet, Text, TextInput, View } from 'react-native'
import * as AppleAuthentication from 'expo-apple-authentication'
import { Redirect, router } from 'expo-router'
import { Screen } from '@/components/Screen'
import { Button, Card, Disclaimer, Muted } from '@/components/ui'
import { appleSignInAvailable, signInWithApple, signInWithDiscord, requestEmailCode, verifyEmailCode } from '@/lib/auth'
import { useSession } from '@/lib/session'
import { F, T } from '@/theme'
import { FooterLinks } from './welcome'

type Step = 'choose' | 'email' | 'code'

export default function SignIn() {
  const { apply, status } = useSession()
  const [step, setStep] = useState<Step>('choose')
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  // A plain password field for an account that has one (the App Store review
  // account). Reviewers looked for a password field and found only "Email me
  // a code" (2026-10-07); the code box always accepted the password, but
  // nothing said so. Same backend call either way.
  const [usePw, setUsePw] = useState(false)
  const [pw, setPw] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [appleOk, setAppleOk] = useState(false)
  useEffect(() => { appleSignInAvailable().then(setAppleOk) }, [])
  // Already a member (cold start restored a keychain session, or a deep link
  // landed here) — there is nothing to sign in to.
  if (status === 'active') return <Redirect href="/(tabs)" />
  if (status === 'locked') return <Redirect href="/locked" />

  const run = async (fn: () => Promise<void>) => {
    setBusy(true); setErr(null)
    try { await fn() } catch (e: any) {
      setErr(e?.body?.detail || e?.message || 'Something went wrong')
    } finally { setBusy(false) }
  }
  const discord = (force = false) => run(async () => {
    const me = await signInWithDiscord(force)
    apply(me)
    router.replace(me.active ? '/(tabs)' : '/locked')
  })
  const apple = () => run(async () => {
    const me = await signInWithApple()
    if (!me) return            // closed Apple's sheet
    apply(me)
    router.replace(me.active ? '/(tabs)' : '/locked')
  })
  const sendCode = () => run(async () => { await requestEmailCode(email); setStep('code') })
  const finish = async (secret: string) => {
    const me = await verifyEmailCode(email, secret)
    apply(me)
    router.replace(me.active ? '/(tabs)' : '/locked')
  }
  const checkCode = () => run(() => finish(code))
  const checkPw = () => run(() => finish(pw))
  const back = () => (router.canGoBack() ? router.back() : router.replace('/welcome'))

  return (
    <Screen>
      <View style={s.brand}>
        <Text style={s.wordmark}>BASE<Text style={{ color: T.green }}>LINE</Text></Text>
        <Muted size={13}>Sign in or create your account</Muted>
      </View>

      {step === 'choose' ? (
        <>
          {/* Apple's own button, first and the same size as the others (Human
              Interface Guidelines); white on the app's dark ground. */}
          {appleOk ? (
            <AppleAuthentication.AppleAuthenticationButton
              buttonType={AppleAuthentication.AppleAuthenticationButtonType.CONTINUE}
              buttonStyle={AppleAuthentication.AppleAuthenticationButtonStyle.WHITE}
              cornerRadius={T.r2}
              style={s.apple}
              onPress={() => { if (!busy) apple() }} />
          ) : null}
          <Button label="Continue with Discord" onPress={() => discord(false)} busy={busy} />
          <Button label="Use a different Discord account" kind="quiet" onPress={() => discord(true)} disabled={busy} />
          <View style={s.or}><View style={s.rule} /><Muted>or</Muted><View style={s.rule} /></View>
          <Button label="Continue with email" kind="ghost" onPress={() => setStep('email')} disabled={busy} />
          <Button label="Back" kind="quiet" onPress={back} disabled={busy} />
        </>
      ) : step === 'email' ? (
        <Card>
          <Text style={s.label}>Your email</Text>
          {/* Open sign-up since 2026-10-27 (operator): any address gets a
              code; a new one becomes an account with no membership yet. */}
          <Muted size={12} style={{ marginBottom: 8 }}>New here? The code creates your account.</Muted>
          <TextInput value={email} onChangeText={setEmail} autoCapitalize="none" autoCorrect={false}
                     keyboardType="email-address" textContentType="emailAddress" autoComplete="email"
                     placeholder="you@example.com" placeholderTextColor={T.muted2} style={s.input} editable={!busy} />
          {usePw ? (
            <>
              <Text style={[s.label, { marginTop: T.s3 }]}>Password</Text>
              <TextInput value={pw} onChangeText={setPw} secureTextEntry autoCapitalize="none" autoCorrect={false}
                         textContentType="password" autoComplete="password" placeholder="Your password"
                         placeholderTextColor={T.muted2} style={s.input} editable={!busy} onSubmitEditing={checkPw} />
              <Button label="Sign in" onPress={checkPw} busy={busy} disabled={!email.includes('@') || pw.length < 6} style={{ marginTop: T.s3 }} />
              <Button label="Email me a code instead" kind="quiet" onPress={() => setUsePw(false)} disabled={busy} />
            </>
          ) : (
            <>
              <Button label="Email me a code" onPress={sendCode} busy={busy} disabled={!email.includes('@')} style={{ marginTop: T.s3 }} />
              <Button label="Sign in with a password instead" kind="quiet" onPress={() => setUsePw(true)} disabled={busy} />
            </>
          )}
          <Button label="Back" kind="quiet" onPress={() => setStep('choose')} disabled={busy} />
        </Card>
      ) : (
        <Card>
          <Text style={s.label}>Check your inbox</Text>
          <Muted>A 6-digit code is on its way to {email.trim() || 'your inbox'}. It works once, for 10 minutes. If this account has a password, enter it here instead.</Muted>
          {/* Not number-pad and not capped at six: the emailed code is six
              digits, but an account's password is longer and not numeric,
              and the field accepts both. */}
          <TextInput value={code} onChangeText={v => setCode(v.replace(/\s/g, '').slice(0, 40))}
                     keyboardType="default" textContentType="oneTimeCode" autoComplete="one-time-code"
                     autoCapitalize="none" autoCorrect={false} placeholder="6-digit code or password"
                     placeholderTextColor={T.muted2} maxLength={40} style={[s.input, s.code]} editable={!busy} />
          <Button label="Sign in" onPress={checkCode} busy={busy} disabled={code.length < 6} style={{ marginTop: T.s3 }} />
          <Button label="Send a new code" kind="quiet" onPress={sendCode} disabled={busy} />
        </Card>
      )}

      {err ? <Text style={s.err}>{err}</Text> : null}
      <Disclaimer />
      <FooterLinks />
    </Screen>
  )
}

const s = StyleSheet.create({
  brand: { alignItems: 'center', marginTop: T.s6, marginBottom: T.s5, gap: 6 },
  wordmark: { fontFamily: F.condHeavy, fontSize: 34, letterSpacing: 6, color: T.white },
  apple: { width: '100%', height: 52 },
  or: { flexDirection: 'row', alignItems: 'center', gap: 12, marginVertical: T.s2 },
  rule: { flex: 1, height: StyleSheet.hairlineWidth, backgroundColor: T.glassLine },
  label: { fontFamily: F.condBold, fontSize: 11, letterSpacing: 1.3, textTransform: 'uppercase', color: T.muted, marginBottom: 8 },
  input: { backgroundColor: 'rgba(255,255,255,0.04)', borderWidth: 1, borderColor: T.glassLine, borderRadius: T.r1,
           paddingHorizontal: 14, minHeight: 50, color: T.white, fontFamily: F.body, fontSize: 16, marginTop: 8 },
  code: { fontFamily: F.condBlack, fontSize: 24, letterSpacing: 4, textAlign: 'center' },
  err: { color: T.red, fontFamily: F.bodyMed, fontSize: 13, textAlign: 'center', marginTop: T.s3 },
})
