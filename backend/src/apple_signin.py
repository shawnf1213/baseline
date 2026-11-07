"""Sign in with Apple — the login App Review requires beside Discord.

WHY (App Review, 2026-11-07, guideline 4.8 "Login Services"): "The app uses a
third-party login service, but does not appear to offer as an equivalent login
option another login service" that limits data collection to name and email,
lets users keep their email private, and does not collect interactions for
advertising. Sign in with Apple meets all three; the app's email-code sign-in
does not (the address can't be kept private).

THE FLOW. The app shows Apple's own button. iOS returns an identity token — a
JWT Apple signs with one of the keys it publishes at appleid.apple.com/auth/keys
— and a one-time authorization code. POST /api/auth/apple trades them for the
SAME signed session the email-code sign-in mints: kind "email", keyed on the
address Apple vouches for. That address is the user's real email or, with Hide
My Email, a private relay (…@privaterelay.appleid.com) unique to this developer
team, which Apple forwards to them. Only the email scope is asked for — no name.

WHY AN EMAIL SESSION, NOT A NEW KIND. Every path that decides access already
handles kind "email": /api/auth/me, the member gate, In-App Purchase linking
(apple_iap._row_for -> app_email), push, P/L and account deletion. A new kind
would need a branch in each of them, and every one missed would lock out an
Apple user who paid — the exact path App Review tests. An Apple user whose real
address already has an account (website, email code) lands on that account,
which is correct: Apple has verified the address.

THE FIRST ADDRESS SEEN FOR AN APPLE USER IS KEPT (siwa_sub:<sub>), so a later
sign-in lands on the same account even if the token's email changes or is
missing.

TOKEN REVOCATION (guideline 5.1.1(v)): an app offering Sign in with Apple must
revoke the user's Apple tokens when they delete their account. That needs a
Sign in with Apple key from the developer portal — APPLE_SIWA_KEY_ID and
APPLE_SIWA_PRIVATE_KEY (the .p8's PEM text; literal "\\n" accepted), with
APPLE_TEAM_ID. With the key set, sign-in exchanges the authorization code for a
refresh token and keeps it (siwa_rt:<email>); account deletion revokes it and
forgets every siwa_* entry for the address. Without the key, sign-in works
the same and deletion reports that no revocation ran.

Rule 2: nothing here raises to an endpoint except NotVerified / NoEmail for a
token that must be refused.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import threading
import time

logger = logging.getLogger("baseline.apple_signin")

ISSUER = "https://appleid.apple.com"
KEYS_URL = "https://appleid.apple.com/auth/keys"
TOKEN_URL = "https://appleid.apple.com/auth/token"
REVOKE_URL = "https://appleid.apple.com/auth/revoke"
BUNDLE_ID = os.getenv("APPLE_BUNDLE_ID", "com.baselineev.app")
# Who a token may be issued to: the app's bundle id, plus any Services ID a
# future web sign-in adds (comma-separated).
AUDIENCES = tuple(a.strip() for a in (os.getenv("APPLE_SIGNIN_AUDIENCES") or BUNDLE_ID).split(",")
                  if a.strip())
TEAM_ID = (os.getenv("APPLE_TEAM_ID") or "WHD8WZRR58").strip()
LEEWAY_S = 120                 # clock skew allowed on exp / iat
KEYS_TTL_S = 24 * 3600         # Apple rotates its keys rarely
KEYS_REFRESH_MIN_S = 300       # an unknown kid refetches at most this often
USED_TTL_S = 15 * 60           # identity tokens live 10 minutes; each mints one session
CLIENT_SECRET_TTL_S = 300
RELAY_DOMAIN = "@privaterelay.appleid.com"


class NotVerified(Exception):
    """The identity token is not a valid, unexpired Apple token for this app."""


class NoEmail(Exception):
    """A verified token with no usable email address and none on record."""


def _b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _truthy(v) -> bool:
    return v is True or str(v).strip().lower() == "true"


# ── configuration ────────────────────────────────────────────────────────────
def _key_id() -> str:
    return (os.getenv("APPLE_SIWA_KEY_ID") or "").strip()


def _private_key_pem() -> str:
    # Pasted on one line ("\n" written out) or piped from a Windows shell (CRLF).
    return (os.getenv("APPLE_SIWA_PRIVATE_KEY") or "").strip().replace("\\n", "\n").replace("\r", "")


def revocation_configured() -> bool:
    return bool(TEAM_ID and _key_id() and _private_key_pem().startswith("-----BEGIN"))


def config_status() -> dict:
    """Presence only — never a value."""
    return {"audiences": list(AUDIENCES), "team_id_set": bool(TEAM_ID),
            "key_id_set": bool(_key_id()),
            "private_key_set": _private_key_pem().startswith("-----BEGIN"),
            "revocation_ready": revocation_configured()}


# ── Apple's public keys ──────────────────────────────────────────────────────
_keys = {"at": 0.0, "keys": {}}
_keys_lock = threading.Lock()


def _apple_keys(force: bool = False) -> dict:
    """{kid: JWK} for Apple's identity-token signing keys, cached."""
    now = time.time()
    with _keys_lock:
        have, age = _keys["keys"], now - _keys["at"]
        if have and (age < KEYS_TTL_S if not force else age < KEYS_REFRESH_MIN_S):
            return have
    import requests
    try:
        r = requests.get(KEYS_URL, timeout=10)
        r.raise_for_status()
        keys = {k["kid"]: k for k in (r.json() or {}).get("keys") or []
                if k.get("kty") == "RSA" and k.get("kid")}
    except Exception as exc:  # noqa: BLE001 — Rule 2: the cached keys stand
        logger.warning("apple signin: could not fetch Apple's keys: %s", str(exc)[:160])
        return have
    if keys:
        with _keys_lock:
            _keys.update(at=now, keys=keys)
    return keys or have


# ── the identity token ───────────────────────────────────────────────────────
def verify_identity_token(token: str, nonce: str = None, now: float = None) -> dict:
    """The claims of an Apple identity token issued to this app, or NotVerified.

    RS256 against Apple's published key named by the token's kid; issuer
    appleid.apple.com; audience one of AUDIENCES; unexpired (LEEWAY_S skew);
    a subject; and, when the caller sent a nonce, the token's nonce claim equal
    to it or to its SHA-256 hex (iOS passes the request's nonce through as set).
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    try:
        h64, p64, s64 = str(token or "").split(".")
        header = json.loads(_b64url(h64))
        claims = json.loads(_b64url(p64))
        sig = _b64url(s64)
    except Exception:  # noqa: BLE001
        raise NotVerified("not an identity token")
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise NotVerified("unexpected token header")
    jwk = _apple_keys().get(header["kid"]) or _apple_keys(force=True).get(header["kid"])
    if not jwk:
        raise NotVerified("token signed with a key Apple does not publish")
    try:
        pub = rsa.RSAPublicNumbers(int.from_bytes(_b64url(jwk["e"]), "big"),
                                   int.from_bytes(_b64url(jwk["n"]), "big")).public_key()
        pub.verify(sig, f"{h64}.{p64}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise NotVerified("token signature invalid")
    except Exception as exc:  # noqa: BLE001
        raise NotVerified(f"unusable Apple key: {str(exc)[:80]}")
    now = time.time() if now is None else float(now)
    if claims.get("iss") != ISSUER:
        raise NotVerified("token not issued by Apple")
    aud = claims.get("aud")
    if not any(a in AUDIENCES for a in (aud if isinstance(aud, list) else [aud])):
        raise NotVerified("token issued to another app")
    try:
        exp, iat = float(claims["exp"]), float(claims.get("iat") or 0)
    except (KeyError, TypeError, ValueError):
        raise NotVerified("token has no expiry")
    if exp + LEEWAY_S < now:
        raise NotVerified("token expired")
    if iat - LEEWAY_S > now:
        raise NotVerified("token issued in the future")
    if not claims.get("sub"):
        raise NotVerified("token names no user")
    if nonce:
        got = str(claims.get("nonce") or "")
        if got not in (nonce, hashlib.sha256(nonce.encode()).hexdigest()):
            raise NotVerified("nonce does not match")
    return claims


def email_of(claims: dict) -> str:
    """The token's address, lower-cased, when Apple marks it verified."""
    e = str(claims.get("email") or "").strip().lower()
    if not e or "@" not in e:
        return ""
    ev = claims.get("email_verified")
    return e if ev is None or _truthy(ev) else ""


# ── sign-in ──────────────────────────────────────────────────────────────────
def sign_in(identity_token: str, authorization_code: str = "", nonce: str = "") -> dict:
    """Verify the token and resolve its account: {"email", "sub", "private",
    "revocable"}. Raises NotVerified / NoEmail; never anything else."""
    from . import database as db
    claims = verify_identity_token(identity_token, nonce=nonce or None)
    sub = str(claims["sub"])
    # ONE SESSION PER TOKEN: a token that already signed someone in is refused,
    # so one lifted from a log or a proxy inside its 10 minutes is worthless.
    used = "siwa_used:" + hashlib.sha256(str(identity_token).encode()).hexdigest()[:40]
    if db.cache_get(used):
        raise NotVerified("this Apple sign-in was already used")
    db.cache_set(used, 1, ttl_seconds=USED_TTL_S)

    stored = db.cache_get(f"siwa_sub:{sub}")
    email = stored if isinstance(stored, str) and "@" in stored else email_of(claims)
    if not email:
        raise NoEmail("no email address on the token or on record")
    if not (isinstance(stored, str) and stored):
        db.cache_set(f"siwa_sub:{sub}", email)
        db.cache_set(f"siwa_email:{email}", sub)

    revocable = False
    if authorization_code and revocation_configured():
        rt = exchange_code(authorization_code)
        if rt:
            db.cache_set(f"siwa_rt:{email}", {"rt": rt, "sub": sub, "at": int(time.time())})
            revocable = True
    return {"email": email, "sub": sub,
            "private": _truthy(claims.get("is_private_email")) or email.endswith(RELAY_DOMAIN),
            "revocable": revocable}


# ── Apple's token endpoints (need the Sign in with Apple key) ────────────────
def client_secret(now: float = None) -> str:
    """The ES256 JWT Apple's /auth/token and /auth/revoke take as client_secret."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    key = serialization.load_pem_private_key(_private_key_pem().encode(), password=None)
    now = int(time.time() if now is None else now)
    h = _b64e(json.dumps({"alg": "ES256", "kid": _key_id()}, separators=(",", ":")).encode())
    p = _b64e(json.dumps({"iss": TEAM_ID, "iat": now, "exp": now + CLIENT_SECRET_TTL_S,
                          "aud": ISSUER, "sub": BUNDLE_ID}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(f"{h}.{p}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"{h}.{p}.{_b64e(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def exchange_code(code: str) -> str:
    """The refresh token for a fresh authorization code, or '' (logged)."""
    import requests
    try:
        r = requests.post(TOKEN_URL, timeout=15, data={
            "client_id": BUNDLE_ID, "client_secret": client_secret(),
            "code": code, "grant_type": "authorization_code"})
        if r.status_code != 200:
            logger.warning("apple signin: code exchange answered %s %s", r.status_code, r.text[:160])
            return ""
        return str((r.json() or {}).get("refresh_token") or "")
    except Exception as exc:  # noqa: BLE001 — Rule 2: sign-in still succeeds
        logger.warning("apple signin: code exchange failed: %s", str(exc)[:160])
        return ""


def revoke_for_email(email: str) -> dict:
    """On account deletion: revoke the Apple tokens kept for this address and
    forget every siwa_* entry for it. {"revoked": True | False | None} — None
    when no Apple token was kept (never signed in with Apple, or no key)."""
    from . import database as db
    email = str(email or "").strip().lower()
    if not email:
        return {"revoked": None}
    rec = db.cache_get(f"siwa_rt:{email}")
    sub = db.cache_get(f"siwa_email:{email}")
    if not sub and isinstance(rec, dict):
        sub = rec.get("sub")
    revoked = None
    if isinstance(rec, dict) and rec.get("rt"):
        revoked = False
        if revocation_configured():
            import requests
            try:
                r = requests.post(REVOKE_URL, timeout=15, data={
                    "client_id": BUNDLE_ID, "client_secret": client_secret(),
                    "token": rec["rt"], "token_type_hint": "refresh_token"})
                revoked = r.status_code == 200
                if not revoked:
                    logger.warning("apple signin: revoke answered %s %s", r.status_code, r.text[:160])
            except Exception as exc:  # noqa: BLE001
                logger.warning("apple signin: revoke failed: %s", str(exc)[:160])
        else:
            logger.warning("apple signin: a kept Apple token could not be revoked — no key configured")
    # The address is personal data and the account is gone: forget it either way.
    for key in (f"siwa_rt:{email}", f"siwa_email:{email}") + ((f"siwa_sub:{sub}",) if sub else ()):
        db.cache_delete(key)
    return {"revoked": revoked}
