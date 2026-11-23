import { useState, useEffect, useCallback, useRef } from 'react'
import PasswordGate from './PasswordGate.jsx'
import Landing from './Landing.jsx'
import { AccessContext } from './access'
import { api, setPreviewPass, fetchPreviewStatus } from '../utils/api'
import { currentSource } from '../utils/attribution'

// ── AUTH GATE ────────────────────────────────────────────────────────────────
// The first thing anyone sees: what Baseline is, and the two ways in — connect
// Discord, or subscribe.
//
// TWO DOORS BECAUSE THERE ARE TWO KINDS OF PERSON. Someone already in the
// server has premium and needs to prove it, not buy it again; someone who has
// never heard of the Discord needs to buy. Showing a single "subscribe" button
// would charge existing members twice, and showing only "connect Discord" would
// dead-end everyone else.
//
// ENTITLEMENT IS DECIDED SERVER-SIDE. Nothing here grants access; this reads
// /api/auth/me and renders what it is told. A gate that decides in the browser
// is the one this replaces — it compared a password that shipped inside the JS
// bundle.
//
// FALLS BACK TO THE OLD PASSWORD GATE WHILE DISCORD AUTH IS UNCONFIGURED, so
// deploying this cannot lock the owner out of a live app before the env vars
// are set. The moment /api/auth/config reports ready, the real gate takes over.

const BG = '/baseline-bg.png'
const LOGO = '/baseline-logo.png'
const SESSION_KEY = 'baseline_session'

const Shell = ({ children }) => (
  <div style={{
    minHeight: '100dvh', width: '100%', boxSizing: 'border-box',
    background: `linear-gradient(rgba(6,6,6,0.86), rgba(6,6,6,0.94)), url(${BG}) center/cover no-repeat`,
    display: 'flex', flexDirection: 'column', alignItems: 'center',
    justifyContent: 'center', padding: '32px 22px',
    fontFamily: '"Barlow", -apple-system, BlinkMacSystemFont, sans-serif',
  }}>
    <div style={{ width: '100%', maxWidth: 420 }}>{children}</div>
  </div>
)

const Btn = ({ onClick, children, primary, disabled }) => (
  <button onClick={onClick} disabled={disabled} style={{
    width: '100%', minHeight: 54, borderRadius: 14, border: primary ? 'none' : '1px solid #2a2a2a',
    background: disabled ? '#141414' : primary ? '#00E676' : '#141414',
    color: disabled ? '#555' : primary ? '#052e16' : '#fff',
    fontFamily: '"Barlow Condensed", sans-serif', fontWeight: 800, fontSize: 17,
    letterSpacing: 1.1, textTransform: 'uppercase', cursor: disabled ? 'default' : 'pointer',
    marginBottom: 10, WebkitTapHighlightColor: 'transparent',
  }}>{children}</button>
)

// ── FREE LOOK, ON THE SERVER'S CLOCK ────────────────────────────────────────
// An unentitled visitor gets a short browse before the paywall closes. The
// countdown is NOT kept here: a timer in localStorage dies with a refresh, one
// in memory dies with a new tab, and neither exists at all in a private window —
// those three are exactly the bypasses this is meant to close. The server keeps
// the clock and only ever tells us how long is left.
//
// AN ACCOUNT FIRST, ONE LOOK PER ACCOUNT AND PER DEVICE, NO PICKS (operator
// 2026-11-17, FREEZE_LOG 100: the app's rules, then "website should follow same
// format as well yes"). The server answers only a signed-in account, spends the
// account's look and this browser's together (fetchPreviewStatus sends the
// browser's id), and hands back a pass tied to the account that never opens the
// posted picks. Picks is not in the menu while previewing (BottomNav, Sidebar).
//
// Fails CLOSED to the normal gate if the check errors: an unreachable preview
// endpoint should show the paywall, not hand out unlimited access.
const SPENT = new Set(['account_used', 'device_used'])
const UNAVAILABLE = 'The free preview is not available right now. Try again in a moment.'
async function gateOrPreview(fallbackPhase, me) {
  try {
    const p = await fetchPreviewStatus()
    if (p.allowed && (p.remaining_seconds || 0) > 0) {
      // The pass the member routes accept until the window closes — without
      // it the free look opens onto an app whose every call is refused.
      setPreviewPass(p.pass)
      return { phase: 'preview', me, left: p.remaining_seconds,
               // The window length, so the countdown bar can be drawn against
               // the real one. It was divided by a hardcoded 120 while the
               // server had moved to 60, so the bar opened half-empty and never
               // reached full.
               window: p.window_seconds || 60,
               next: fallbackPhase }
    }
    // USED UP. Flagged rather than swallowed: the page has a button that asks
    // for this, and silently re-rendering the same page is what a broken
    // button looks like from the outside. The reason says whose look it was.
    if (SPENT.has(p.reason)) return { phase: fallbackPhase, me, previewSpent: p.reason }
    if (p.reason === 'sign_in_required') return { phase: 'signin', me }
    return { phase: fallbackPhase, me,
             previewNote: p.reason === 'device_required'
               ? 'Reload the page to start your free preview.' : UNAVAILABLE }
  } catch { /* fall through to the gate */ }
  return { phase: fallbackPhase, me, previewNote: UNAVAILABLE }
}

const SPENT_TEXT = {
  account_used: 'This account has already had its free preview. Subscribe to keep going.',
  device_used: 'This device has already had its free preview. Subscribe to keep going.',
  ended: 'Your free preview has ended. Subscribe to keep going.',
}

// THE LOOK ASKED FOR BEFORE SIGNING IN. A signed-out "See today's board" goes
// to sign-in, and the preview starts by itself when they come back signed in —
// from Discord's redirect or the emailed link. In localStorage rather than
// sessionStorage because the emailed link can open in a new tab. Ten minutes,
// then forgotten.
const PREVIEW_AFTER_SIGNIN = 'baseline_preview_after_signin'
const PREVIEW_INTENT_MS = 10 * 60 * 1000
function setPreviewIntent(on) {
  try {
    if (on) localStorage.setItem(PREVIEW_AFTER_SIGNIN, String(Date.now()))
    else localStorage.removeItem(PREVIEW_AFTER_SIGNIN)
  } catch { /* storage unavailable — they press the button again */ }
}
function takePreviewIntent() {
  try {
    const at = Number(localStorage.getItem(PREVIEW_AFTER_SIGNIN) || 0)
    localStorage.removeItem(PREVIEW_AFTER_SIGNIN)
    return at > 0 && Date.now() - at < PREVIEW_INTENT_MS
  } catch { return false }
}

// ── THE FREE TRIAL, CARD FIRST (operator, 2026-10-25) ────────────────────────
// The weekly button saves a card on Stripe (nothing charged) and comes back
// here with ?trial_setup=…; the backend reads the card and either starts the
// 3-day trial or says why not. Every "why not" gets its own plain message and a
// one-tap way in on the card just saved — a returning card's first week is $5.
// A trial needs a Discord sign-in, so a visitor without one is asked to connect
// first (and the trial picks up where it left off when they come back).
const TRIAL_AFTER_CONNECT = 'baseline_trial_after_connect'

const DECISIONS = {
  returning: {
    title: 'Welcome back',
    body: <>This card has already had a Baseline free trial, so there isn’t a
           second one — but your <b>first week back is $5</b>, then $10 a week.
           Or go straight to monthly for $30.</>,
    offer: true,
  },
  prepaid: {
    title: 'No free trial on prepaid cards',
    body: <>Free trials need a debit or credit card. You can still subscribe —
           $10 a week or $30 a month, cancel any time.</>,
  },
  no_fingerprint: {
    title: 'No free trial on this payment method',
    body: <>We couldn’t confirm this payment method for a free trial. You can
           still subscribe — $10 a week or $30 a month, cancel any time.</>,
  },
  discord_used: {
    title: 'This Discord account has had its trial',
    body: <>It’s one free trial per Discord account. You can still subscribe —
           $10 a week or $30 a month, cancel any time.</>,
  },
  prior_signup: {
    title: 'A free trial was already used here',
    body: <>A free trial has already been used on this account or device. You
           can still subscribe — $10 a week or $30 a month, cancel any time.</>,
  },
  no_discord: {
    title: 'Free trials start with Discord',
    body: <>Sign in with Discord to start your 3-day free trial — it’s one per
           Discord account. Or subscribe now without a trial.</>,
    connect: true,
  },
  error: {
    title: 'Your trial didn’t start',
    body: <>Something went wrong — nothing was charged.</>,
    retry: true,
  },
}

function TrialDecision({ d, busy, err, onAccept, onSubscribe, onConnect, onBack }) {
  const c = DECISIONS[d.decision] || DECISIONS.error
  return (
    <>
      <h1 style={{ fontFamily: '"Barlow Condensed", sans-serif', fontSize: 30,
        fontWeight: 800, color: '#fff', textAlign: 'center', margin: '0 0 12px',
        letterSpacing: 0.4, lineHeight: 1.1 }}>{c.title}</h1>
      <p style={{ color: '#a8a8a8', fontSize: 14.5, lineHeight: 1.6,
        textAlign: 'center', margin: '0 0 22px' }}>{c.body}</p>
      {d.decision === 'error' && d.message ? (
        <p style={{ color: '#FFB300', fontSize: 12.5, textAlign: 'center',
          margin: '-10px 0 18px' }}>{d.message}</p>
      ) : null}

      {c.connect ? (
        <>
          <Btn primary onClick={onConnect} disabled={busy}>Connect Discord</Btn>
          <Btn onClick={() => onSubscribe('weekly_notrial')} disabled={busy}>
            Subscribe · $10/week
          </Btn>
          <Btn onClick={() => onSubscribe('monthly')} disabled={busy}>Monthly · $30</Btn>
        </>
      ) : c.retry ? (
        <Btn primary onClick={() => onSubscribe('weekly')} disabled={busy}>Try again</Btn>
      ) : (
        <>
          <Btn primary onClick={() => onAccept('weekly')} disabled={busy}>
            {c.offer ? 'Start for $5' : 'Subscribe · $10/week'}
          </Btn>
          <Btn onClick={() => onAccept('monthly')} disabled={busy}>
            {c.offer ? 'Go monthly · $30' : 'Monthly · $30'}
          </Btn>
          <p style={{ color: '#6b6b6b', fontSize: 11.5, textAlign: 'center',
            margin: '2px 0 0', lineHeight: 1.5 }}>
            {c.offer ? 'First week $5, then $10 a week. ' : ''}
            Charged to the card you just saved. Cancel any time from your account.
          </p>
        </>
      )}

      {err ? (
        <p style={{ color: '#FF6B6B', fontSize: 13, textAlign: 'center',
          margin: '14px 0 0', lineHeight: 1.5 }}>{err}</p>
      ) : null}

      <button onClick={onBack} disabled={busy} style={{
        width: '100%', background: 'transparent', border: 'none', color: '#6b6b6b',
        fontSize: 12.5, marginTop: 14, cursor: 'pointer' }}>
        Not now
      </button>
    </>
  )
}

export default function AuthGate({ children }) {
  const [state, setState] = useState({ phase: 'loading' })
  const [busy, setBusy] = useState(false)
  // Declared ABOVE check(), which calls setInvite. Below it the reference sits
  // in the temporal dead zone — it happens to work because check only runs
  // after the component body finishes, and that is exactly the kind of accident
  // that breaks the moment someone calls it earlier.
  const [invite, setInvite] = useState('')
  const [linkDismissed, setLinkDismissed] = useState(false)
  // A checkout to start once the page has settled: the trial resuming after a
  // Discord sign-in, or a ?subscribe= link (the restart email). Set by check(),
  // run by the effect below subscribe().
  const autoPlan = useRef('')

  const check = useCallback(async () => {
    // A session arriving on the URL is the OAuth callback handing it back.
    // Stored, then stripped from the address bar so it does not sit in history
    // or get shared by copy-paste.
    const url = new URL(window.location.href)
    const fromUrl = url.searchParams.get('session')
    if (fromUrl) {
      localStorage.setItem(SESSION_KEY, fromUrl)
      url.searchParams.delete('session')
      window.history.replaceState({}, '', url.toString())
    }

    // ── ARRIVING FROM A SIGN-IN EMAIL ──────────────────────────────────────
    // Exchanged for a session immediately and stripped from the address bar, so
    // the token does not sit in history where a shared screenshot or a synced
    // browser would hand somebody else a valid login.
    const magic = url.searchParams.get('magic')
    if (magic) {
      try {
        const r = (await api.post('/api/auth/magic/verify', { token: magic })).data
        if (r?.session) localStorage.setItem(SESSION_KEY, r.session)
      } catch { /* expired or cancelled — the normal check below shows why */ }
      url.searchParams.delete('magic')
      window.history.replaceState({}, '', url.toString())
    }

    // ── JUST PAID? LOG THEM IN ─────────────────────────────────────────────
    // Stripe returns them with session_id on the URL. Handing that to the
    // backend, which verifies it against Stripe, produces an app session bound
    // to the email on the payment — so someone who subscribed without ever
    // touching Discord lands inside the app rather than back on the paywall
    // they just paid to pass.
    const stripeSid = url.searchParams.get('session_id')
    if (stripeSid) {
      try {
        const r = (await api.post('/api/billing/claim', { session_id: stripeSid })).data
        if (r?.session) localStorage.setItem(SESSION_KEY, r.session)
      } catch { /* fall through to the normal check below */ }
      url.searchParams.delete('session_id')
      window.history.replaceState({}, '', url.toString())
    }

    // ── BACK FROM SAVING A CARD FOR THE FREE TRIAL ─────────────────────────
    // Stripe saved the card and charged nothing. The backend now reads it and
    // either starts the trial or explains why not — shown on its own screen,
    // never as a silent bounce back to the paywall.
    let decision = null
    const trialSid = url.searchParams.get('trial_setup')
    if (trialSid) {
      url.searchParams.delete('trial_setup')
      window.history.replaceState({}, '', url.toString())
      try {
        const d = (await api.post('/api/billing/trial/decide', { setup_session_id: trialSid })).data || {}
        decision = { ...d, setupSid: trialSid }
      } catch (e) {
        decision = { decision: 'error', setupSid: trialSid,
                     message: e?.response?.data?.detail || '' }
      }
    }

    // ── A LINK THAT SUBSCRIBES ─────────────────────────────────────────────
    // ?subscribe=weekly|monthly (the restart email): straight to checkout at
    // full price once the page settles — these members have had their trial.
    // ?subscribe=trial: the card-first free trial (the iOS app's "Weekly · free
    // trial" opens this).
    const wants = url.searchParams.get('subscribe')
    if (wants) {
      url.searchParams.delete('subscribe')
      window.history.replaceState({}, '', url.toString())
      autoPlan.current = { weekly: 'weekly_notrial', monthly: 'monthly', trial: 'weekly' }[wants] || ''
    }
    let cfg = { ready: false }
    try {
      cfg = (await api.get('/api/auth/config')).data || {}
      if (cfg.invite_url) setInvite(cfg.invite_url)
    } catch { /* backend unreachable — handled below */ }

    if (!cfg.ready) {
      setState({ phase: 'legacy' })      // Discord auth not set up yet
      return
    }
    const tok = localStorage.getItem(SESSION_KEY) || ''
    // ── THE FRONT DOOR COMES FIRST, AND THE CLOCK IS NOT RUNNING YET ─────────
    // This used to call gateOrPreview, which asks /api/preview/status — and
    // that endpoint STARTS the free-look clock on first contact. So a visitor
    // who had never heard of Baseline was dropped into the app with sixty
    // seconds already ticking, and spent them working out what they were
    // looking at. The landing page then only appeared once the preview had
    // expired, which is a paywall, not a front door.
    //
    // Now: the landing page renders with no preview call at all, and the clock
    // starts when they press the button asking to see the board.
    if (!tok) {
      setState(decision ? { phase: 'trial_result', decision } : { phase: 'landing' })
      return
    }
    try {
      const askMe = async () => (await api.get('/api/auth/me', {
        headers: { Authorization: `Bearer ${tok}` },
      })).data || {}
      let me = await askMe()
      // The trial was just written; entitlement can trail it by a moment.
      for (let i = 0; i < 4 && decision?.decision === 'trial' && !me.active; i++) {
        await new Promise(r => setTimeout(r, 1500))
        me = await askMe()
      }
      if (decision && decision.decision !== 'trial') {
        setState({ phase: 'trial_result', me, decision })
        return
      }
      if (me.active) { setPreviewIntent(false); setState({ phase: 'in', me, welcome: decision ? 'trial' : '' }); return }
      if (me.authenticated) {
        // Back from the Discord sign-in the trial asked for: carry on with it.
        try {
          if (sessionStorage.getItem(TRIAL_AFTER_CONNECT)) {
            sessionStorage.removeItem(TRIAL_AFTER_CONNECT)
            autoPlan.current = 'weekly'
          }
        } catch { /* storage unavailable — they can press the button again */ }
        // NO LOOK ON ARRIVAL (2026-11-17). This used to start the free look for
        // every signed-in visitor without a membership, on every load. It is
        // once per account now, so it starts only when asked for: the paywall's
        // button, or a sign-in made to see it (setPreviewIntent).
        const wantsLook = takePreviewIntent() && !autoPlan.current
        setState(wantsLook ? await gateOrPreview('paywall', me) : { phase: 'paywall', me })
        return
      }
      localStorage.removeItem(SESSION_KEY)
      setState({ phase: 'landing' })
    } catch {
      setState({ phase: 'landing' })
    }
  }, [])

  useEffect(() => { check() }, [check])

  // COMING BACK FROM STRIPE MUST NOT LEAVE THE PAGE DEAD. Every checkout sets
  // busy=true and then navigates away, so the success path never clears it.
  // Press Back and the browser restores this page from its back-forward cache
  // with busy still true — every button disabled, no way to retry, nothing on
  // screen explaining why.
  //
  // pageshow.persisted fires on a bfcache restore; visibilitychange covers
  // returning to the tab without one. Both also re-check entitlement, so
  // somebody who actually completed the purchase is let straight in rather than
  // being shown the paywall they just paid to get past.
  useEffect(() => {
    const revive = () => { setBusy(false); check() }
    const onShow = (e) => { if (e.persisted) revive() }
    const onVis = () => { if (document.visibilityState === 'visible') revive() }
    window.addEventListener('pageshow', onShow)
    document.addEventListener('visibilitychange', onVis)
    return () => {
      window.removeEventListener('pageshow', onShow)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [check])

  // PREVIEW COUNTDOWN. Ticks locally once a second so the number moves, but
  // RE-ASKS THE SERVER every 10s and takes its answer as final — the local tick
  // is display only. Without the re-ask, pausing JS in devtools or putting the
  // machine to sleep would stretch the window; with it, the deadline is the
  // server's and the browser cannot argue.
  useEffect(() => {
    if (state.phase !== 'preview') return
    let alive = true
    const tick = setInterval(() => {
      if (!alive) return
      setState(s => (s.phase === 'preview'
        ? { ...s, left: Math.max(0, (s.left || 0) - 1) } : s))
    }, 1000)
    const poll = setInterval(async () => {
      try {
        const p = await fetchPreviewStatus()
        if (!alive) return
        if (!p.allowed || (p.remaining_seconds || 0) <= 0) {
          setState(s => ({ phase: s.next || 'landing', me: s.me, previewSpent: 'ended' }))
        } else {
          if (p.pass) setPreviewPass(p.pass)
          setState(s => (s.phase === 'preview'
            ? { ...s, left: p.remaining_seconds } : s))
        }
      } catch { /* keep the local countdown; it still expires on its own */ }
    }, 10000)
    return () => { alive = false; clearInterval(tick); clearInterval(poll) }
  }, [state.phase])

  // Local countdown reaching zero closes the window even if a poll is in flight.
  useEffect(() => {
    if (state.phase === 'preview' && (state.left || 0) <= 0) {
      setState(s => ({ phase: s.next || 'landing', me: s.me, previewSpent: 'ended' }))
    }
  }, [state.phase, state.left])

  // The pass leaves with the window, whichever way the window closed.
  useEffect(() => {
    if (state.phase !== 'preview') setPreviewPass('')
  }, [state.phase])

  // Starts the free look ON REQUEST. gateOrPreview is what touches the server's
  // clock, so nothing calls it until the visitor has actually asked to see the
  // board. AN ACCOUNT FIRST: a signed-out visitor is shown the sign-in step,
  // and the look starts by itself once they are back signed in. If the window
  // is already used up this lands on the paywall with the reason, rather than
  // an error — the pricing is still the right screen for someone who cannot
  // browse.
  const startPreview = async () => {
    const me = state.me || {}
    if (!me.authenticated) {
      setPreviewIntent(true)
      setState(s => ({ phase: 'signin', me: s.me }))
      return
    }
    setBusy(true)
    try { setState(await gateOrPreview('paywall', me)) } finally { setBusy(false) }
  }

  // force = true asks the backend for prompt=consent, which is the ONLY way to
  // reach Discord's account picker once this app has already been authorised.
  // Discord otherwise reuses the existing authorisation silently, so someone
  // who connected the wrong account lands back on it every time — and signing
  // out does not help, because that clears OUR session, not Discord's grant.
  const connectDiscord = async (force = false) => {
    setBusy(true)
    try {
      // Pass the current session when there is one. If it is an EMAIL session
      // the backend attaches the Discord id to that subscription, which is what
      // turns a website purchase into a server role. (Harmless to send on a
      // Discord session — the backend only reads it when it is an email one.)
      const existing = localStorage.getItem(SESSION_KEY) || ''
      const r = (await api.get('/api/auth/login', {
        params: {
          redirect: window.location.origin,
          link_session: existing,
          ...(force ? { force: 1 } : {}),
        },
      })).data
      if (r?.url) window.location.href = r.url
    } catch { setBusy(false) }
  }

  // Roles cache for 5 minutes. That is right in steady state and wrong at the
  // exact moment it matters — you have just been given premium in Discord and
  // the site says you have not. This flushes it and asks again, live.
  const [recheckMsg, setRecheckMsg] = useState('')
  const recheckRole = async () => {
    setBusy(true)
    setRecheckMsg('')
    try {
      const tok = localStorage.getItem(SESSION_KEY) || ''
      const me = (await api.post('/api/auth/recheck', {}, {
        headers: { Authorization: `Bearer ${tok}` },
      })).data || {}
      if (me.active) { setState({ phase: 'in', me }); return }
      setRecheckMsg('Still no premium role on this account.')
      setState(s => ({ ...s, me }))
    } catch {
      setRecheckMsg('Could not reach Discord — try again in a moment.')
    }
    setBusy(false)
  }

  const [emailMode, setEmailMode] = useState(false)
  const [email, setEmail] = useState('')
  const [emailSent, setEmailSent] = useState(false)

  const requestMagic = async () => {
    setBusy(true)
    try {
      await api.post('/api/auth/magic/request', { email })
      // Shown whatever the answer was. The backend deliberately does not say
      // whether that address has a subscription, and echoing a difference here
      // would undo that.
      setEmailSent(true)
    } catch { /* only a malformed address reaches here */ }
    setBusy(false)
  }

  // plan: 'weekly' = the free trial (card first), 'weekly_notrial' = $10/week
  // now, 'monthly' = $30/month now.
  const subscribe = async (plan) => {
    const tok = localStorage.getItem(SESSION_KEY) || ''
    const me = state.me || {}
    const source = currentSource()
    setBusy(true)
    try {
      if (plan === 'weekly') {
        const t = (await api.post('/api/billing/trial/start', { source })).data || {}
        if (t.url) { window.location.href = t.url; return }
        if (t.blocked === 'no_discord') {
          setState(s => ({ ...s, phase: 'trial_result', decision: { decision: 'no_discord' } }))
          setBusy(false)
          return
        }
        // Trials switched off: the weekly plan at full price, as before.
      }
      // Full price. No Discord required: a buyer with a connected account gets
      // their id attached so the role syncs too; everyone else is identified by
      // the email Stripe collects, and the session id on the way back logs them
      // straight in (see the claim step in check()).
      const r = (await api.post('/api/billing/checkout', {
        plan: plan === 'monthly' ? 'monthly' : 'weekly', discord_id: me.discord_id || '', source,
        full_price: true,
      }, { headers: tok ? { Authorization: `Bearer ${tok}` } : {} })).data
      if (r?.url) window.location.href = r.url
      else setBusy(false)
    } catch (e) {
      if (plan === 'weekly') {
        setState(s => ({ ...s, phase: 'trial_result',
                         decision: { decision: 'error', message: e?.response?.data?.detail || '' } }))
      }
      setBusy(false)
    }
  }

  // The decision screen's buttons: a paid plan on the card the trial checkout
  // just saved — one tap, no second checkout. pay_url is Stripe's invoice page
  // when the card needs authenticating or was declined.
  const [offerErr, setOfferErr] = useState('')
  const acceptOffer = async (plan) => {
    const sid = state.decision?.setupSid
    if (!sid) { subscribe(plan === 'monthly' ? 'monthly' : 'weekly_notrial'); return }
    setBusy(true)
    setOfferErr('')
    try {
      const r = (await api.post('/api/billing/trial/accept', { setup_session_id: sid, plan })).data || {}
      if (r.pay_url) { window.location.href = r.pay_url; return }
      await check()
    } catch (e) {
      setOfferErr(e?.response?.data?.detail || 'That didn’t go through — try again.')
    }
    setBusy(false)
  }

  // The trial needs Discord: connect, then carry on with the trial on return.
  const connectForTrial = () => {
    try { sessionStorage.setItem(TRIAL_AFTER_CONNECT, '1') } catch { /* see check() */ }
    connectDiscord()
  }

  // Run the checkout check() queued once the page has settled.
  useEffect(() => {
    if (!autoPlan.current || state.phase === 'loading') return
    const p = autoPlan.current
    autoPlan.current = ''
    subscribe(p)
  }, [state.phase])   // eslint-disable-line react-hooks/exhaustive-deps

  // Safety net: if navigation to Stripe has not happened within a few seconds,
  // release the buttons. A disabled screen with no explanation is the worst
  // possible outcome of a slow or blocked redirect.
  useEffect(() => {
    if (!busy) return
    const t = setTimeout(() => setBusy(false), 8000)
    return () => clearTimeout(t)
  }, [busy])

  if (state.phase === 'loading') {
    return <Shell><div style={{ color: '#666', textAlign: 'center' }}>Loading…</div></Shell>
  }

  // Discord auth not configured yet — keep the app usable behind the old gate
  // rather than locking everyone out mid-setup.
  if (state.phase === 'legacy') return <PasswordGate>{children}</PasswordGate>

  // What the trial gate decided about the card just saved, and the way in.
  if (state.phase === 'trial_result') {
    return (
      <Shell>
        <img src={LOGO} alt="Baseline" style={{ width: 112, display: 'block',
          margin: '0 auto 22px', filter: 'drop-shadow(0 4px 18px rgba(0,230,118,0.25))' }} />
        <TrialDecision d={state.decision || {}} busy={busy} err={offerErr}
                       onAccept={acceptOffer} onSubscribe={subscribe}
                       onConnect={connectForTrial}
                       onBack={() => { setOfferErr('')
                         setState(s => ({ phase: s.me?.authenticated ? 'paywall' : 'landing',
                                          me: s.me })) }} />
      </Shell>
    )
  }

  // THE SIGN-IN THE FREE LOOK NEEDS (operator 2026-11-17, FREEZE_LOG 100). Both
  // ways in the site already has: Discord, or a link to any email address (open
  // sign-up, backend magic_link). The look starts by itself on the way back.
  if (state.phase === 'signin') {
    return (
      <Shell>
        <img src={LOGO} alt="Baseline" style={{ width: 112, display: 'block',
          margin: '0 auto 22px', filter: 'drop-shadow(0 4px 18px rgba(0,230,118,0.25))' }} />
        <h1 style={{ fontFamily: '"Barlow Condensed", sans-serif', fontSize: 30,
          fontWeight: 800, color: '#fff', textAlign: 'center', margin: '0 0 12px',
          letterSpacing: 0.4, lineHeight: 1.1 }}>Create your free account</h1>
        <p style={{ color: '#a8a8a8', fontSize: 14.5, lineHeight: 1.6,
          textAlign: 'center', margin: '0 0 22px' }}>
          Sign in to see today’s board free for 60 seconds. No card needed. It’s
          one free preview per account and per device, and Picks are for members.
        </p>
        <Btn primary onClick={() => connectDiscord(false)} disabled={busy}>Continue with Discord</Btn>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, margin: '6px 0 12px' }}>
          <div style={{ flex: 1, height: 1, background: '#242424' }} />
          <span style={{ color: '#555', fontSize: 11, letterSpacing: 1 }}>OR</span>
          <div style={{ flex: 1, height: 1, background: '#242424' }} />
        </div>
        {emailSent ? (
          <div style={{ color: '#00E676', fontSize: 13, textAlign: 'center', lineHeight: 1.55 }}>
            Check your inbox: a sign-in link is on its way to {email.trim() || 'you'}. It
            expires in 15 minutes. Open it on this device and your preview starts by itself.
          </div>
        ) : (
          <>
            <input
              value={email}
              onChange={e => setEmail(e.target.value)}
              type="email" inputMode="email" autoComplete="email"
              placeholder="you@example.com"
              style={{
                width: '100%', boxSizing: 'border-box', minHeight: 48,
                padding: '0 14px', background: '#111',
                border: '1px solid #2a2a2a', borderRadius: 12, color: '#fff',
                fontSize: 16, outline: 'none', marginBottom: 8,
              }}
            />
            <Btn onClick={requestMagic} disabled={busy || !email.includes('@')}>
              Email me a sign-in link
            </Btn>
          </>
        )}
        <button onClick={() => { setPreviewIntent(false); setEmailSent(false)
                                 setState(s => ({ phase: 'landing', me: s.me })) }}
          disabled={busy} style={{
            width: '100%', background: 'transparent', border: 'none', color: '#6b6b6b',
            fontSize: 12.5, marginTop: 14, cursor: 'pointer' }}>
          Back
        </button>
      </Shell>
    )
  }

  // FREE LOOK: the whole app, with a bar counting down to the paywall. Showing
  // the real product beats a screenshot tour — but it ends on the server's
  // clock, not on anything this page can be talked out of.
  if (state.phase === 'preview') {
    const left = Math.max(0, state.left || 0)
    const mm = String(Math.floor(left / 60)).padStart(1, '0')
    const ss = String(left % 60).padStart(2, '0')
    // Against the window the SERVER reports. Hardcoding 120 here meant that
    // once the window moved to 60 the bar opened half-empty and drained to the
    // middle — reading as "already half gone" the moment the preview started.
    const pct = Math.max(0, Math.min(100, (left / (state.window || 60)) * 100))
    // NOT STICKY ANY MORE (2026-10-21): pinned at the top it slid over the
    // app's own sticky header and hid it. It scrolls away now, and the header's
    // Free trial button carries the same countdown.
    return (
      <div style={{ minHeight: '100vh' }}>
        <div style={{
          position: 'relative', zIndex: 2000,
          background: 'linear-gradient(90deg,#0d1a0d,#0a0a0a)',
          borderBottom: '1px solid #1e1e1e', padding: '8px 14px',
          display: 'flex', alignItems: 'center', gap: 12,
        }}>
          <div style={{
            fontFamily: "'Barlow Condensed', sans-serif", fontWeight: 800, fontSize: 12,
            letterSpacing: 1.2, textTransform: 'uppercase', color: '#00E676',
            whiteSpace: 'nowrap',
          }}>
            Free preview · {mm}:{ss}
          </div>
          <div style={{ flex: 1, height: 4, background: '#1e1e1e', borderRadius: 999 }}>
            <div style={{
              width: `${pct}%`, height: '100%', borderRadius: 999,
              background: left <= 30 ? '#FF4444' : '#00E676',
              transition: 'width 1s linear',
            }} />
          </div>
          <button
            onClick={() => setState(s => ({ phase: s.next || 'landing', me: s.me }))}
            style={{
              background: '#00E676', color: '#052e16', border: 'none',
              borderRadius: 999, padding: '7px 14px', fontWeight: 800,
              fontSize: 12, letterSpacing: 0.8, textTransform: 'uppercase',
              cursor: 'pointer', whiteSpace: 'nowrap',
            }}>
            Subscribe
          </button>
        </div>
        <AccessContext.Provider value={{ member: false, previewLeft: left, busy,
                                         startTrial: () => subscribe('weekly') }}>
          {children}
        </AccessContext.Provider>
      </div>
    )
  }

  if (state.phase === 'in') {
    const m = state.me || {}
    // PER-ACCOUNT SWITCHES (FREEZE_LOG 104). /api/auth/me names the unreleased
    // work this account may see (`features`, from the server's REVAMP_ACCOUNTS);
    // everyone else gets []. The browser never decides it.
    const memberKids = (
      <AccessContext.Provider value={{ member: true, previewLeft: null, startTrial: null, busy: false,
                                       features: Array.isArray(m.features) ? m.features : [] }}>
        {children}
      </AccessContext.Provider>
    )
    // ── PAYING FOR A ROLE THEY CANNOT RECEIVE ──────────────────────────────
    // Someone who subscribed on the website without Discord has a subscription
    // keyed on their email, and the role sync skips any subscription with no
    // Discord id. Without this they would pay for server access that silently
    // never arrives. Dismissible, because it must not nag anyone who does not
    // want the Discord at all.
    // Two different problems with two different fixes:
    //   needsLink — bought on the website, no Discord attached at all
    //   needsJoin — Discord attached, but never joined the server, so the sync
    //               has nobody to grant the role to
    const needsLink = m.email && m.discord_linked === false
    const needsJoin = m.source === 'stripe' && m.in_guild === false && invite
    // The free trial just started on the card they saved: say so once.
    if (state.welcome === 'trial' && !linkDismissed) {
      return (
        <>
          <div style={{
            background: 'linear-gradient(90deg, rgba(0,230,118,0.14), rgba(0,230,118,0.04))',
            borderBottom: '1px solid rgba(0,230,118,0.35)', padding: '11px 14px',
            display: 'flex', alignItems: 'center', gap: 12, fontFamily: '"Barlow", sans-serif',
          }}>
            <div style={{ flex: 1, minWidth: 0, fontSize: 13, color: '#d7ffe9', lineHeight: 1.45 }}>
              <b>Your 3-day free trial is on.</b> After it, $10 a week — cancel any
              time from your account.
              {needsJoin ? <> <a href={invite} target="_blank" rel="noreferrer"
                style={{ color: '#00E676', fontWeight: 700 }}>Join the Discord</a> for
                the premium role.</> : null}
            </div>
            <button onClick={() => setLinkDismissed(true)} style={{
              flex: '0 0 auto', background: 'transparent', border: 'none',
              color: '#8fbfa3', fontSize: 19, cursor: 'pointer', padding: '0 4px',
            }}>×</button>
          </div>
          {memberKids}
        </>
      )
    }
    if (linkDismissed || (!needsLink && !needsJoin)) return memberKids
    return (
      <>
        <div style={{
          background: 'linear-gradient(90deg, rgba(88,101,242,0.16), rgba(88,101,242,0.05))',
          borderBottom: '1px solid rgba(88,101,242,0.35)',
          padding: '11px 14px', display: 'flex', alignItems: 'center', gap: 12,
          fontFamily: '"Barlow", sans-serif',
        }}>
          <div style={{ flex: 1, minWidth: 0, fontSize: 13, color: '#dcdcff',
                        lineHeight: 1.45 }}>
            {needsJoin
              ? <>Your subscription is active. <b>Join the Discord</b> to pick up
                  your premium role — the role can only be granted to a member.</>
              : <>Your subscription is active. <b>Connect Discord</b> to get the
                  premium role in the server too.</>}
          </div>
          {needsJoin ? (
            <a href={invite} target="_blank" rel="noreferrer" style={{
              flex: '0 0 auto', padding: '9px 14px', borderRadius: 10,
              background: '#5865F2', color: '#fff', fontWeight: 800, fontSize: 12.5,
              letterSpacing: 0.5, textDecoration: 'none',
            }}>Join</a>
          ) : (
            <button onClick={connectDiscord} disabled={busy} style={{
              flex: '0 0 auto', padding: '9px 14px', borderRadius: 10, border: 'none',
              background: '#5865F2', color: '#fff', fontWeight: 800, fontSize: 12.5,
              letterSpacing: 0.5, cursor: 'pointer',
            }}>Connect</button>
          )}
          <button onClick={() => setLinkDismissed(true)} style={{
            flex: '0 0 auto', background: 'transparent', border: 'none',
            color: '#9a9ac0', fontSize: 19, cursor: 'pointer', padding: '0 4px',
          }}>×</button>
        </div>
        {memberKids}
      </>
    )
  }

  const me = state.me || {}
  // The paywall copy is chosen by WHY they were denied. A member sitting in the
  // server without the role needs to be told to get premium there; someone
  // outside needs to subscribe. Giving either one the other's instructions is
  // the difference between a sale and a dead end.
  const inGuildNoRole = me.reason === 'in_guild_no_role'

  // ── TWO DIFFERENT PAGES FOR TWO DIFFERENT PEOPLE ───────────────────────────
  // A first-time visitor has never been told what this is, so they get the full
  // landing page — the pitch, the live record, the pricing. Someone at the
  // PAYWALL has already seen all of that, is signed in, and was stopped for a
  // specific reason; making them scroll a marketing page to find out why would
  // be answering a question they did not ask.
  if (state.phase === 'landing') {
    return (
      <Landing onConnectDiscord={connectDiscord} onSubscribe={subscribe}
               onPreview={startPreview} previewSpent={state.previewSpent}
               busy={busy} invite={invite} />
    )
  }

  return (
    <Shell>
      <img src={LOGO} alt="Baseline" style={{ width: 128, display: 'block',
        margin: '0 auto 20px', filter: 'drop-shadow(0 4px 18px rgba(0,230,118,0.25))' }} />

      <h1 style={{ fontFamily: '"Barlow Condensed", sans-serif', fontSize: 34,
        fontWeight: 800, color: '#fff', textAlign: 'center', margin: '0 0 10px',
        letterSpacing: 0.5, lineHeight: 1.05 }}>
        MODEL-BACKED TENNIS PROPS
      </h1>

      <p style={{ color: '#9a9a9a', fontSize: 14.5, lineHeight: 1.6,
        textAlign: 'center', margin: '0 0 22px' }}>
        Baseline prices every ATP and WTA prop on the PrizePicks and Underdog
        boards — aces, break points, games won, fantasy score — from surface
        splits, hold and return rates, court speed and match-length modelling.
        You get the projection, the edge against the line, and the last ten
        results behind it.
      </p>

      <div style={{ display: 'flex', gap: 8, justifyContent: 'center',
        marginBottom: 24, flexWrap: 'wrap' }}>
        {['Daily boards', 'Live line moves', 'Tracked record'].map(t => (
          <span key={t} style={{ fontSize: 11, color: '#00E676', fontWeight: 700,
            border: '1px solid rgba(0,230,118,0.28)', background: 'rgba(0,230,118,0.07)',
            borderRadius: 999, padding: '6px 11px', letterSpacing: 0.4 }}>{t}</span>
        ))}
      </div>

      {state.phase === 'paywall' && (
        <div style={{ background: 'rgba(255,179,0,0.08)', border: '1px solid rgba(255,179,0,0.3)',
          borderRadius: 12, padding: '11px 13px', marginBottom: 16, color: '#FFB300',
          fontSize: 13, lineHeight: 1.45 }}>
          {inGuildNoRole
            ? <>Signed in as <b>{me.username || 'this Discord account'}</b>. You’re in the Discord but don’t have the premium role yet — get premium there and it unlocks here automatically.</>
            : me.reason === 'not_in_guild' && invite
            ? <>Signed in as <b>{me.username || 'this Discord account'}</b>. No subscription on this account — subscribe below, or <a href={invite} target="_blank" rel="noreferrer" style={{ color: '#FFB300', fontWeight: 700 }}>join the Discord</a> if you have premium there.</>
            : <>Signed in as <b>{me.username || 'this Discord account'}</b>. No active subscription on this account.</>}

          {/* THE WAY OUT OF A WRONG-ACCOUNT LOCKOUT.
              Someone holding the premium role on a DIFFERENT Discord account
              had no route to it: Discord reuses an existing authorisation
              without showing the account picker, and signing out only clears
              our session, not Discord's grant. These two cover both real
              causes — the role is new and we cached "no", or the session is
              bound to the wrong account entirely. */}
          <div style={{ display: 'flex', gap: 14, marginTop: 10, flexWrap: 'wrap' }}>
            <button onClick={recheckRole} disabled={busy} style={{
              background: 'none', border: 'none', padding: 0, cursor: 'pointer',
              color: '#FFB300', fontWeight: 700, fontSize: 12.5,
              textDecoration: 'underline', opacity: busy ? 0.5 : 1 }}>
              Re-check my role
            </button>
            <button onClick={() => connectDiscord(true)} disabled={busy} style={{
              background: 'none', border: 'none', padding: 0, cursor: 'pointer',
              color: '#FFB300', fontWeight: 700, fontSize: 12.5,
              textDecoration: 'underline', opacity: busy ? 0.5 : 1 }}>
              Use a different Discord account
            </button>
          </div>
          {recheckMsg && (
            <div style={{ marginTop: 8, fontSize: 12, color: '#c9a227' }}>
              {recheckMsg}
            </div>
          )}
        </div>
      )}

      {/* THE FREE LOOK, ON REQUEST, for a signed-in account without a
          membership: once per account and per device (FREEZE_LOG 100). It no
          longer starts by itself on arrival. */}
      {state.phase === 'paywall' && (
        state.previewSpent ? (
          <p style={{ color: '#FFB300', fontSize: 13, textAlign: 'center',
                      lineHeight: 1.5, margin: '0 0 16px' }}>
            {SPENT_TEXT[state.previewSpent] || SPENT_TEXT.ended}
          </p>
        ) : (
          <>
            <Btn onClick={startPreview} disabled={busy}>
              See today’s board · free 60-second preview
            </Btn>
            <p style={{ color: '#6b6b6b', fontSize: 12, textAlign: 'center',
                        margin: '0 0 16px', lineHeight: 1.5 }}>
              One free preview per account and per device. Picks are for members.
            </p>
          </>
        )
      )}
      {state.phase === 'paywall' && state.previewNote ? (
        <p style={{ color: '#8a8a8a', fontSize: 12.5, textAlign: 'center',
                    margin: '0 0 16px', lineHeight: 1.5 }}>{state.previewNote}</p>
      ) : null}

      {state.phase === 'landing' && (
        <>
          <Btn primary onClick={connectDiscord} disabled={busy}>
            Connect Discord
          </Btn>
          <p style={{ color: '#6b6b6b', fontSize: 12, textAlign: 'center',
            margin: '0 0 18px', lineHeight: 1.5 }}>
            Already have premium in the Baseline Discord? Connect and you’re in —
            no payment needed.
          </p>
        </>
      )}

      <div style={{ display: 'flex', alignItems: 'center', gap: 10, margin: '4px 0 14px' }}>
        <div style={{ flex: 1, height: 1, background: '#242424' }} />
        <span style={{ color: '#555', fontSize: 11, letterSpacing: 1 }}>
          {state.phase === 'landing' ? 'OR SUBSCRIBE' : 'SUBSCRIBE'}
        </span>
        <div style={{ flex: 1, height: 1, background: '#242424' }} />
      </div>

      <Btn onClick={() => subscribe('weekly')} disabled={busy}>
        Weekly · 3-day free trial
      </Btn>
      <Btn onClick={() => subscribe('monthly')} disabled={busy}>Monthly · $30</Btn>

      <p style={{ color: '#6b6b6b', fontSize: 11.5, textAlign: 'center',
                  margin: '2px 0 0', lineHeight: 1.5 }}>
        The free trial starts from your Discord sign-in and a card — nothing is
        charged for 3 days, then $10 a week. Monthly needs no Discord.
      </p>

      {state.phase === 'paywall' && (
        <button onClick={() => { localStorage.removeItem(SESSION_KEY); check() }}
          style={{ width: '100%', background: 'transparent', border: 'none',
            color: '#6b6b6b', fontSize: 12.5, marginTop: 8, cursor: 'pointer' }}>
          Sign out
        </button>
      )}

      {/* ── ALREADY PAID, NEW DEVICE ────────────────────────────────────────
          A subscriber who cleared their browser or picked up a different phone
          has a live subscription and no way in. This is that way in. */}
      <div style={{ marginTop: 16, paddingTop: 16, borderTop: '1px solid #1e1e1e' }}>
        {!emailMode ? (
          <button onClick={() => setEmailMode(true)} style={{
            width: '100%', background: 'transparent', border: 'none',
            color: '#8a8a8a', fontSize: 13, cursor: 'pointer', padding: 6,
          }}>
            Already subscribed? <span style={{ color: '#00E676' }}>Sign in with email</span>
          </button>
        ) : emailSent ? (
          <div style={{ color: '#00E676', fontSize: 13, textAlign: 'center',
                        lineHeight: 1.55 }}>
            Check your inbox — if that address has a subscription, a sign-in
            link is on its way. It expires in 15 minutes.
          </div>
        ) : (
          <>
            <input
              value={email}
              onChange={e => setEmail(e.target.value)}
              type="email" inputMode="email" autoComplete="email"
              placeholder="The email you paid with"
              style={{
                width: '100%', boxSizing: 'border-box', minHeight: 48,
                padding: '0 14px', background: '#111',
                border: '1px solid #2a2a2a', borderRadius: 12, color: '#fff',
                fontSize: 16, outline: 'none', marginBottom: 8,
              }}
            />
            <Btn onClick={requestMagic} disabled={busy || !email.includes('@')}>
              Email me a link
            </Btn>
          </>
        )}
      </div>

      <p style={{ color: '#4a4a4a', fontSize: 10.5, textAlign: 'center',
        marginTop: 20, lineHeight: 1.5 }}>
        Model projections, not betting advice. Payments handled by Stripe —
        card details never touch Baseline.
      </p>
    </Shell>
  )
}
