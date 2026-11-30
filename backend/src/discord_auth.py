"""
Discord sign-in and role-based app entitlement.

THE SERVER ROLE IS THE ENTITLEMENT. A member holding the premium role in the
Discord guild has app access; when the role goes away, so does access. Discord's
own server subscriptions grant and revoke a role automatically, so checking the
role covers native subscriptions, manually granted comps and Stripe-driven
grants without needing to know which produced it.

WHY OAUTH RATHER THAN "TELL US YOUR DISCORD ID": an id typed into a form is a
claim, not proof. The OAuth code exchange happens server-to-server against
Discord with our client secret, so the id that comes back is verified. That is
what makes the owner bypass safe here — the same bypass keyed on a
caller-supplied id would be a hole.

THIS REPLACES A CLIENT-SIDE PASSWORD CHECK. The old gate compared against
VITE_APP_PASSWORD in the browser, which ships the password inside the JS bundle
for anyone who opens devtools. It gated nothing; this actually does.

ROLES ARE RE-CHECKED, NOT TRUSTED FOR THE LIFE OF A SESSION. "Premium runs out →
access ends" only holds if we look again. The session cookie proves WHO you are;
entitlement is re-read from Discord on a short cache, so a lapse takes effect in
minutes rather than whenever a long-lived token happens to expire.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Optional
from urllib.parse import urlencode

import requests

logger = logging.getLogger("baseline.discord_auth")

CLIENT_ID     = os.getenv("DISCORD_CLIENT_ID", "").strip()
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
BOT_TOKEN     = os.getenv("DISCORD_BOT_TOKEN", "").strip()
GUILD_ID      = os.getenv("DISCORD_GUILD_ID", "").strip()
REDIRECT_URI  = os.getenv("DISCORD_REDIRECT_URI", "").strip()
APP_URL       = os.getenv("APP_URL", "https://baselineev.com").strip()
# Where to send somebody who has linked Discord but is not in the server.
# CONNECTING AN ACCOUNT IS NOT JOINING A SERVER: the role sync can only grant
# to a member, and it skips a non-member silently, so without this a linked
# subscriber waits forever for a role that can never arrive.
INVITE_URL    = os.getenv("DISCORD_INVITE_URL", "").strip()
SESSION_SECRET = os.getenv("APP_SESSION_SECRET", "").strip()

PREMIUM_ROLE_IDS = {r.strip() for r in
                    os.getenv("DISCORD_PREMIUM_ROLE_IDS", "").split(",") if r.strip()}
OWNER_DISCORD_IDS = {r.strip() for r in
                     os.getenv("BILLING_OWNER_DISCORD_IDS", "").split(",") if r.strip()}

# ── THE APP STORE REVIEWER (operator ruling 3, 2026-10-05) ──────────────────
# Apple's reviewer needs every member feature with no paid membership. This is
# a SEPARATE flag from the owner bypass, on purpose: it grants `active` and
# nothing else. It never sets owner, it never reaches an admin or diagnostic
# route (those are gated on X-Admin-Token, which no session can produce), and
# it is a single designated account — one Discord id or one email, from env.
#
# An id listed as BOTH owner and reviewer is a configuration error, not a
# combination. Owner is resolved first in access_for, so such an id would get
# owner access; rather than let that pass silently it is dropped from the
# reviewer set at import and logged, so the only way to be a reviewer is to
# not be an owner.
REVIEWER_DISCORD_IDS = {r.strip() for r in
                        os.getenv("APP_REVIEWER_DISCORD_IDS", "").split(",") if r.strip()}
REVIEWER_EMAILS = {r.strip().lower() for r in
                   os.getenv("APP_REVIEWER_EMAILS", "").split(",") if r.strip()}
_overlap = REVIEWER_DISCORD_IDS & OWNER_DISCORD_IDS
if _overlap:
    logger.error("APP_REVIEWER_DISCORD_IDS overlaps BILLING_OWNER_DISCORD_IDS "
                 "(%d id(s)) — a reviewer can never be an owner; dropping them "
                 "from the reviewer set", len(_overlap))
    REVIEWER_DISCORD_IDS -= _overlap

# ── WHERE THE OAUTH CALLBACK MAY BOUNCE A FRESH SESSION ─────────────────────
# The website asks for its own origin; the iOS app asks for its custom scheme.
# Anything else is refused at /login and replaced with APP_URL at /callback, so
# a crafted login link cannot hand a victim's session to a third-party host.
# Vercel preview deployments are admitted by their project prefix so the site
# can still be tested on a preview URL.
APP_SCHEME_RETURN = "baseline://auth"
_RETURN_ORIGINS = {
    "https://baselineev.com", "https://www.baselineev.com",
    "https://baselineev.vercel.app", "https://baseline-app-three.vercel.app",
    "http://localhost:5173", "http://localhost:5174",
}


def safe_return(url: str) -> str:
    """`url` if it is an allowed bounce target, else APP_URL."""
    u = (url or "").strip()
    if not u:
        return APP_URL
    if u == APP_SCHEME_RETURN:
        return u
    try:
        from urllib.parse import urlsplit
        p = urlsplit(u)
        origin = f"{p.scheme}://{p.netloc}"
    except Exception:  # noqa: BLE001
        return APP_URL
    if origin in _RETURN_ORIGINS:
        return u
    # Vercel previews: https://baseline-<hash>-<team>.vercel.app
    if (p.scheme == "https" and p.netloc.endswith(".vercel.app")
            and p.netloc.startswith("baseline-")):
        return u
    logger.warning("refused OAuth return target %s", u[:80])
    return APP_URL

SESSION_TTL = int(os.getenv("APP_SESSION_TTL_SECONDS", str(30 * 24 * 3600)))
_ROLE_CACHE_TTL = 300          # 5 minutes — see the re-check note above
_API = "https://discord.com/api/v10"

_role_cache: dict = {}         # discord_id -> (checked_at, roles tuple)

# ── A FAILED LOOKUP USES THE LAST ANSWER (2026-11-03, operator: members "kicked
# in an out of the premium ... remove all blocks at this time") ─────────────
# A Discord 429 or timeout used to deny the member outright. The website and
# app re-ask /api/auth/me every time the tab or app comes back into view, so
# one bad lookup dropped a paying member to the paywall and the next one let
# them back in. That happened most when a board's @everyone sends everyone to
# the site at once, which is exactly when Discord rate-limits the lookups.
# Now a failed lookup answers with the last real answer: this process's expired
# cache entry first, then a durable last-known record (survives restarts and is
# shared by replicas). Only someone with no answer on record in the last 14
# days is still refused, and a Stripe subscriber is let in either way. A 429
# also pauses lookups for the Retry-After time instead of making it worse.
# ROLE_LAST_KNOWN=0 restores the plain fail-closed check.
ROLE_LAST_KNOWN = (os.getenv("ROLE_LAST_KNOWN", "1") or "1").strip().lower() not in (
    "0", "false", "no", "off")
_LAST_KNOWN_KEY = "role_last_known:{}"
_LAST_KNOWN_KEEP_S = 14 * 24 * 3600
_LAST_KNOWN_REWRITE_S = 6 * 3600       # an unchanged answer is re-stamped this often
_last_written: dict = {}               # discord_id -> (has_premium, written_at)
_rate_limited = {"until": 0.0}         # Discord's Retry-After, process-wide


def is_configured() -> bool:
    return bool(CLIENT_ID and CLIENT_SECRET and BOT_TOKEN and GUILD_ID
                and SESSION_SECRET and REDIRECT_URI)


def config_status() -> dict:
    """Presence only — never the values."""
    return {
        "client_id_set": bool(CLIENT_ID),
        "client_secret_set": bool(CLIENT_SECRET),
        "bot_token_set": bool(BOT_TOKEN),
        "guild_id_set": bool(GUILD_ID),
        "redirect_uri_set": bool(REDIRECT_URI),
        "session_secret_set": bool(SESSION_SECRET),
        "premium_roles_configured": len(PREMIUM_ROLE_IDS),
        "invite_url": INVITE_URL or None,
        "owner_ids_configured": len(OWNER_DISCORD_IDS),
        "ready": is_configured(),
    }


# ── Signed sessions (no extra dependency, no server-side session store) ──────
def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_session(discord_id: str, username: str = "", kind: str = "discord",
                 oauth: bool = False) -> str:
    """HMAC-signed token: payload.signature.

    Signed, NOT encrypted — it carries no secret, only a user id the holder
    already knows. The signature is what matters: without the server secret a
    payload cannot be altered, so nobody can re-issue themselves someone else's
    session or extend their own expiry.
    """
    # `k` says WHAT the subject is. Someone who bought without ever touching
    # Discord is identified by the email Stripe collected, and their session has
    # to carry that distinction or the entitlement check would look up an email
    # as though it were a Discord id and find nothing. Absent on tokens issued
    # before this existed, which is why every reader defaults it to "discord".
    payload = {"sub": discord_id, "u": username, "k": kind,
               "iat": int(time.time())}
    # `o` = DISCORD ITSELF VOUCHED FOR THIS ID (the OAuth callback). The free
    # trial needs it (src/trials.oauth_discord_id): a Discord-kind session can
    # also come from a paid checkout's client_reference_id, which names an id
    # nobody proved they own.
    if oauth:
        payload["o"] = 1
    raw = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(SESSION_SECRET.encode(), raw.encode(), hashlib.sha256).digest()
    return f"{raw}.{_b64e(sig)}"


def read_session(token: str) -> Optional[dict]:
    """Verify and decode a session token, or None. Constant-time comparison."""
    if not token or not SESSION_SECRET or "." not in token:
        return None
    raw, _, sig = token.partition(".")
    try:
        expect = hmac.new(SESSION_SECRET.encode(), raw.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64d(sig), expect):
            return None
        data = json.loads(_b64d(raw))
    except Exception:  # noqa: BLE001
        return None
    if int(time.time()) - int(data.get("iat", 0)) > SESSION_TTL:
        return None
    return data


# ── OAuth ────────────────────────────────────────────────────────────────────
def login_url(state: str = "", force_consent: bool = False) -> str:
    """Discord authorize URL. `identify` and `guilds.members.read` only — we ask
    for the minimum needed to know who you are and whether you hold the role,
    and never for message or email scopes we have no use for.

    force_consent: send `prompt=consent`, which makes Discord show the
    authorise screen EVEN THOUGH this user already approved the app. That
    screen is the only place Discord offers "not you? / switch account", so it
    is the one way back for somebody bound to the wrong Discord account.
    Off by default — a returning user should not re-consent on every sign-in.
    """
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "identify guilds.members.read",
        "state": state or "",
        # NO prompt=none. It means "only proceed if this user has ALREADY
        # authorised the app", which is a pleasant shortcut for returning users
        # and an outright failure for every first-time one — Discord errors
        # instead of showing the authorise button, so nobody could ever complete
        # a first login. Omitted, so Discord shows consent when it needs to.
        #
        # THE SILENT REUSE THAT OMITTING IT CAUSES IS ITS OWN TRAP, THOUGH, and
        # it is why force_consent exists. For a user who has already authorised,
        # Discord skips the consent screen — and with it the account picker. So
        # somebody who first connected the wrong Discord account (an alt, a work
        # account, a second login on a shared machine) lands on the same account
        # every single time. Signing out does not help: that clears OUR session,
        # not Discord's authorisation, so "Connect Discord" silently re-binds
        # the same id. Reported by a subscriber who held the premium role on
        # another account and had no way to reach it (2026-09-24).
    }
    if force_consent:
        params["prompt"] = "consent"
    return f"{_API}/oauth2/authorize?" + urlencode(params)


def exchange_code(code: str) -> Optional[dict]:
    """Trade an OAuth code for the user's identity. None on failure.

    Server-to-server with the client secret — this is the step that turns a
    claimed identity into a verified one.
    """
    if not is_configured():
        return None
    try:
        tok = requests.post(f"{_API}/oauth2/token", timeout=20, data={
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": REDIRECT_URI,
        }, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if tok.status_code != 200:
            logger.warning("oauth token exchange failed: %s", tok.status_code)
            return None
        access = (tok.json() or {}).get("access_token")
        if not access:
            return None
        me = requests.get(f"{_API}/users/@me", timeout=20,
                          headers={"Authorization": f"Bearer {access}"})
        if me.status_code != 200:
            return None
        u = me.json() or {}
        return {"id": str(u.get("id") or ""),
                "username": u.get("global_name") or u.get("username") or ""}
    except Exception:  # noqa: BLE001
        logger.exception("oauth exchange failed")
        return None


# ── Role lookup ──────────────────────────────────────────────────────────────
def _member_roles(discord_id: str) -> Optional[tuple]:
    """Roles this user holds in the guild. None means "could not determine".

    Read with the BOT token rather than the user's OAuth token: the bot sees the
    member object regardless of the user's own privacy settings, and it keeps
    working without the user having to re-authorise.

    None and () mean different things and callers must not conflate them: () is
    "in the guild, holds nothing", None is "we could not ask". A 404 is a real
    answer — not a member — and is returned as ().

    When Discord cannot be asked, this process's last answer is returned however
    old it is (ROLE_LAST_KNOWN), and None only when there is none.
    """
    now = time.time()
    hit = _role_cache.get(discord_id)
    if hit and now - hit[0] < _ROLE_CACHE_TTL:
        return hit[1]
    stale = hit[1] if (hit and ROLE_LAST_KNOWN) else None
    if not (BOT_TOKEN and GUILD_ID):
        return stale
    if ROLE_LAST_KNOWN and now < _rate_limited["until"]:
        return stale                        # Discord asked us to wait
    try:
        r = requests.get(f"{_API}/guilds/{GUILD_ID}/members/{discord_id}",
                         timeout=20,
                         headers={"Authorization": f"Bot {BOT_TOKEN}"})
        if r.status_code == 404:
            roles = ()                      # not in the server at all
        elif r.status_code == 200:
            roles = tuple(str(x) for x in (r.json() or {}).get("roles", []))
        else:
            if r.status_code == 429:
                _rate_limited["until"] = now + _retry_after(r)
            logger.warning("guild member lookup HTTP %s%s", r.status_code,
                           " — using the last answer" if stale is not None else "")
            return stale
        _role_cache[discord_id] = (now, roles)
        if ROLE_LAST_KNOWN:
            _write_last_known(discord_id, roles)
        return roles
    except Exception:  # noqa: BLE001
        logger.exception("guild member lookup failed")
        return stale


def _retry_after(r) -> float:
    """Seconds Discord asked us to wait on a 429, clamped to 1–60."""
    wait = 0.0
    try:
        wait = float(r.headers.get("Retry-After") or 0)
    except (TypeError, ValueError):
        pass
    if wait <= 0:
        try:
            wait = float((r.json() or {}).get("retry_after") or 0)
        except Exception:  # noqa: BLE001
            wait = 0.0
    return min(60.0, max(1.0, wait))


def _has_premium(roles) -> bool:
    return bool(PREMIUM_ROLE_IDS and (set(roles or ()) & PREMIUM_ROLE_IDS))


def _write_last_known(discord_id: str, roles: tuple) -> None:
    """Record whether this member held the premium role at a real lookup.
    Written when the answer changes, and re-stamped every few hours otherwise,
    so it costs a few writes a day per member."""
    has = _has_premium(roles)
    now = time.time()
    prev = _last_written.get(discord_id)
    if prev and prev[0] == has and now - prev[1] < _LAST_KNOWN_REWRITE_S:
        return
    try:
        from . import database as db
        if db.cache_set(_LAST_KNOWN_KEY.format(discord_id), {"premium": has, "at": int(now)},
                        ttl_seconds=_LAST_KNOWN_KEEP_S):
            _last_written[discord_id] = (has, now)
    except Exception:  # noqa: BLE001 — a missed write only weakens the fallback
        logger.warning("could not record the last role answer for a member")
    if len(_last_written) > 20000:
        _last_written.clear()


def _premium_last_known(discord_id: str) -> bool:
    """Did the last real lookup on record (any process, last 14 days) find the
    premium role? Read only when Discord cannot be asked."""
    if not ROLE_LAST_KNOWN:
        return False
    try:
        from . import database as db
        v = db.cache_get(_LAST_KNOWN_KEY.format(discord_id))
        return bool(isinstance(v, dict) and v.get("premium"))
    except Exception:  # noqa: BLE001
        return False


def _linked_discord(email: str) -> str:
    """Discord id already attached to this email's subscription, or ""."""
    try:
        from . import database as db
        return (db.find_subscription(email=email) or {}).get("discord_id") or ""
    except Exception:  # noqa: BLE001
        return ""


def access_for_email(email: str) -> dict:
    """Entitlement for a VERIFIED email — someone who subscribed without Discord.

    Only ever call this with an address proven by a completed Stripe session or
    an equivalent verification. An email typed into a form is a claim, and
    treating it as proof would let anyone who guessed a subscriber's address
    take their subscription.
    """
    # The App Store reviewer, by email. Same contract as the Discord form:
    # active, never owner. The address still had to prove itself through the
    # magic link or code before reaching here.
    if email and email.strip().lower() in REVIEWER_EMAILS:
        return {"active": True, "reason": "reviewer", "owner": False,
                "source": "reviewer", "email": email,
                "username": email.split("@")[0], "discord_linked": False}
    try:
        from . import billing
        sub = billing.has_access(email=email)
    except Exception:  # noqa: BLE001
        logger.exception("email entitlement lookup failed — denying")
        return {"active": False, "reason": "lookup_failed", "owner": False}
    apple = sub.get("provider") == "apple"
    return {
        "active": bool(sub.get("active")),
        "reason": (("apple_subscription" if apple else "stripe_subscription")
                   if sub.get("active") else "no_subscription"),
        "owner": False, "source": (("apple" if apple else "stripe") if sub.get("active") else None),
        "plan": sub.get("plan") or "", "period_end": sub.get("period_end"),
        "cancels_at_period_end": sub.get("cancels_at_period_end", False),
        "subscription_status": sub.get("status") or "none",
        # A Sign in with Apple private relay's local part is random letters
        # (src/apple_signin.py), so it is named for what it is.
        "email": email, "username": (("Apple ID" if email.lower().endswith("@privaterelay.appleid.com")
                                      else email.split("@")[0]) if email else ""),
        # Drives the in-app "connect Discord for the server role" prompt. False
        # means this subscriber is paying for a role the sync cannot grant,
        # because it skips every subscription with no Discord id.
        "discord_linked": bool(_linked_discord(email)),
    }


def access_for_purchase(original_transaction_id: str) -> dict:
    """Entitlement for an APP STORE PURCHASE SIGN-IN (session kind "iap",
    FREEZE_LOG 121): somebody who subscribed in the iPhone app without making
    an account. App Review 2026-11-30, guideline 5.1.1(v): registration must
    not be required to buy a subscription, so the purchase itself is the
    identity.

    The subject is the purchase's original transaction id, proven by an
    Apple-signed transaction at /api/iap/apple/claim (src/apple_iap.claim), and
    the subscriptions row `apple:<id>` is the whole membership. No personal
    data, never the owner, never a reviewer."""
    otx = str(original_transaction_id or "").strip()
    base = {"owner": False, "guest": True, "email": "", "username": "Apple purchase",
            "discord_linked": False}
    if not otx:
        return {**base, "active": False, "reason": "no_subscription", "source": None}
    try:
        from . import billing, database
        row = database.subscription_by_sub_id(f"apple:{otx}")
        sub = billing.row_access(row)
    except Exception:  # noqa: BLE001
        logger.exception("purchase entitlement lookup failed — denying")
        return {**base, "active": False, "reason": "lookup_failed", "source": None}
    return {
        **base,
        "active": bool(sub.get("active")),
        "reason": "apple_subscription" if sub.get("active") else "no_subscription",
        "source": "apple" if sub.get("active") else None,
        "plan": sub.get("plan") or "", "period_end": sub.get("period_end"),
        "cancels_at_period_end": sub.get("cancels_at_period_end", False),
        "subscription_status": sub.get("status") or "none",
        # Linked to a Discord account through a sign-in on some device.
        "discord_linked": bool((row or {}).get("discord_id")),
    }


def access_for_session(data: dict) -> dict:
    """The entitlement answer for a verified session payload, by its kind:
    "email", "iap" (an App Store purchase, FREEZE_LOG 121) or "discord" (the
    default: sessions issued before `k` existed are Discord ids)."""
    kind = ((data or {}).get("k") or "discord")
    sub = str((data or {}).get("sub") or "")
    if kind == "email":
        return access_for_email(sub)
    if kind == "iap":
        return access_for_purchase(sub)
    return access_for(sub, (data or {}).get("u", ""))


def access_for(discord_id: str, username: str = "") -> dict:
    """Entitlement for a VERIFIED Discord id.

    Only ever call this with an id that came from exchange_code or a signed
    session. Passing in a user-supplied id would make the owner check forgeable.

    Resolution order, first match wins:
      1. owner            — always, unconditionally
      2. premium role in the guild
      3. active Stripe subscription (for people not in the server)
      4. otherwise denied

    Owner is checked first so the owner keeps access even if Discord's API is
    unreachable or the bot has been removed from the guild — being locked out of
    your own product by someone else's outage is not acceptable.
    """
    if discord_id and discord_id in OWNER_DISCORD_IDS:
        return {"active": True, "reason": "owner", "owner": True,
                "discord_id": discord_id, "username": username}
    # The App Store reviewer: active, and explicitly NOT owner. Checked before
    # the role lookup so a reviewer account that is not in the guild still
    # resolves without a Discord round-trip. See REVIEWER_DISCORD_IDS.
    if discord_id and discord_id in REVIEWER_DISCORD_IDS:
        return {"active": True, "reason": "reviewer", "owner": False,
                "source": "reviewer", "discord_id": discord_id,
                "username": username}
    roles = _member_roles(discord_id)
    if roles is None:
        if not ROLE_LAST_KNOWN:
            # FAIL CLOSED for non-owners. An outage must not open the paywall.
            return {"active": False, "reason": "role_check_unavailable",
                    "owner": False, "discord_id": discord_id, "username": username}
        # Discord could not be asked and this process has no answer of its
        # own: the durable last-known answer decides, and failing that the
        # Stripe check below still runs. Someone with neither stays refused.
        if _premium_last_known(discord_id):
            return {"active": True, "reason": "premium_role", "owner": False,
                    "source": "discord", "role_check": "last_known",
                    "discord_id": discord_id, "username": username}
    has = _has_premium(roles)
    if has:
        return {"active": True, "reason": "premium_role", "owner": False,
                "source": "discord", "discord_id": discord_id,
                "username": username}

    # NOT IN THE SERVER, OR IN IT WITHOUT THE ROLE -> a Stripe subscription is
    # the other way in. Everyone signs in with Discord regardless, because
    # having a Discord account is not the same as being in the guild, and one
    # identity system means a subscriber who later joins the server is the same
    # person to us rather than a duplicate.
    #
    # trusted_discord=True is CORRECT AND LOAD-BEARING here: this id came from
    # an OAuth code exchange, not from a caller. Passing True with an
    # unverified id would make the owner check forgeable, which is the whole
    # reason that flag exists.
    try:
        from . import billing
        sub = billing.has_access(discord_id=discord_id, trusted_discord=True)
    except Exception:  # noqa: BLE001
        logger.exception("subscription lookup failed — denying")
        sub = {"active": False, "status": "lookup_failed"}

    if sub.get("active"):
        apple = sub.get("provider") == "apple"
        return {"active": True, "reason": "apple_subscription" if apple else "stripe_subscription",
                "owner": False,
                # roles is () for a non-member and a tuple for a member, so this
                # distinguishes "subscribed and in the server, just no role yet"
                # from "subscribed and never joined" — different problems with
                # different fixes.
                "in_guild": bool(roles),
                "source": "apple" if apple else "stripe", "plan": sub.get("plan") or "",
                "period_end": sub.get("period_end"),
                "cancels_at_period_end": sub.get("cancels_at_period_end", False),
                "discord_id": discord_id, "username": username}

    return {
        "active": False,
        # The reason drives what the paywall SAYS. Someone sitting in the server
        # without the role needs "get premium in Discord"; someone outside it
        # needs "subscribe". Telling either one the other's story is the
        # difference between a sale and a confused user.
        "reason": ("role_check_unavailable" if roles is None
                   else "in_guild_no_role" if roles else "not_in_guild"),
        "owner": False, "source": None,
        "subscription_status": sub.get("status") or "none",
        "discord_id": discord_id, "username": username,
    }


def invalidate(discord_id: str) -> None:
    """Drop a cached role result — used after a role change so the next check is
    live rather than waiting out the cache."""
    _role_cache.pop(discord_id, None)
