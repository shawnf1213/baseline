"""Apple In-App Purchase subscriptions — the App Store's way in to the same
membership Stripe sells on the website.

WHY THIS EXISTS (App Review, 2026-10-27, guideline 3.1.1): "The paid digital
content, services, or subscriptions included in or accessed by the app must be
available for purchase in the app using In-App Purchase." The app's Subscribe
card opened Stripe in the browser and nothing could be bought inside the app.
On the US storefront the Stripe link may stay; Apple's purchase must be there
too. Operator 2026-10-27: same prices as the website ($10 a week with the
3-day free trial, $30 a month), and an Apple subscriber gets FULL membership —
the app, and the Discord role when the account is a Discord one.

ONE TABLE, ONE CHECK. An Apple subscription is a row in `subscriptions`, the
table Stripe's webhooks write, so billing.has_access, the member gate and the
bot's role sync need no second path:

    stripe_customer_id   "apple" (production) | "apple-sandbox"
    stripe_sub_id        "apple:<originalTransactionId>" — one row per Apple
                         subscription, however many times it renews
    plan                 weekly | monthly
    status               trialing | active | canceled
    current_period_end   the transaction's expiresDate (a billing grace
                         period extends it)
    cancel_at_period_end auto-renew switched off

NO ACCOUNT NEEDED TO BUY (App Review 2026-11-30, guideline 5.1.1(v);
FREEZE_LOG 121). claim() takes the signed transactions from a purchase or a
Restore Purchases made with no account, records them with no member link, and
names the purchase; the app signs in AS the purchase (session kind "iap",
discord_auth.access_for_purchase). Signing in to an account later is optional:
the app reports its purchases under the new session (verify_purchase), which
links the row to the account for the website and the Discord role.

TRUST. Every signed payload (a StoreKit 2 transaction the app sends, and every
App Store Server Notification) is a JWS whose x5c chain must end in Apple Root
CA - G3 — the certificate in certs/, pinned by its SHA-256 — with Apple's
leaf and intermediate marker OIDs, each certificate signed by the next, and
the payload signed by the leaf. Nothing from the client is believed unsigned.

SANDBOX. App Review and TestFlight buy in the sandbox, where a week renews
every few minutes. A sandbox purchase unlocks the account for SANDBOX_HOURS
from the purchase (or the sandbox expiry, if later) so a reviewer is not
locked out mid-review, and a sandbox row never grants the Discord role.

Rule 2: never raises to a caller; a failure is "not verified", logged.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.apple_iap")

BUNDLE_ID = os.getenv("APPLE_BUNDLE_ID", "com.baselineev.app")
PRODUCTS = {"com.baselineev.app.weekly": "weekly", "com.baselineev.app.monthly": "monthly"}
ROOT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs", "AppleRootCA-G3.cer")
ROOT_SHA256 = "63343ABFB89A6A03EBB57E9B3F5FA7BE7C4F5C756F3017B3A8C488C3653E9179"
LEAF_OID = "1.2.840.113635.100.6.11.1"
INTERMEDIATE_OID = "1.2.840.113635.100.6.2.1"
SANDBOX_HOURS = 24
ACCOUNT_TOKEN_TTL = 400 * 86400


class NotVerified(Exception):
    pass


def _b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _root():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    raw = open(ROOT_PATH, "rb").read()
    cert = x509.load_der_x509_certificate(raw)
    if cert.fingerprint(hashes.SHA256()).hex().upper() != ROOT_SHA256:
        raise NotVerified("the pinned Apple root certificate does not match its fingerprint")
    return cert


def verify_jws(token: str) -> dict:
    """The payload of an Apple-signed JWS, or NotVerified."""
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    try:
        h64, p64, s64 = str(token or "").split(".")
        header = json.loads(_b64url(h64))
    except Exception as exc:  # noqa: BLE001
        raise NotVerified(f"not a JWS: {str(exc)[:80]}")
    if header.get("alg") != "ES256" or len(header.get("x5c") or []) != 3:
        raise NotVerified("unexpected JWS header")
    try:
        leaf, inter, root = (x509.load_der_x509_certificate(base64.b64decode(c)) for c in header["x5c"])
    except Exception as exc:  # noqa: BLE001
        raise NotVerified(f"bad certificate chain: {str(exc)[:80]}")
    pinned = _root()
    if root.fingerprint(hashes.SHA256()) != pinned.fingerprint(hashes.SHA256()):
        raise NotVerified("chain does not end in Apple Root CA - G3")
    try:
        pinned.public_key().verify(inter.signature, inter.tbs_certificate_bytes,
                                   ec.ECDSA(inter.signature_hash_algorithm))
        inter.public_key().verify(leaf.signature, leaf.tbs_certificate_bytes,
                                  ec.ECDSA(leaf.signature_hash_algorithm))
    except InvalidSignature:
        raise NotVerified("certificate chain signature invalid")
    for cert, oid in ((leaf, LEAF_OID), (inter, INTERMEDIATE_OID)):
        try:
            cert.extensions.get_extension_for_oid(x509.ObjectIdentifier(oid))
        except x509.ExtensionNotFound:
            raise NotVerified("Apple marker extension missing from the chain")
    now = datetime.now(timezone.utc)
    for cert in (leaf, inter):
        if not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc):
            raise NotVerified("certificate outside its validity window")
    sig = _b64url(s64)
    if len(sig) != 64:
        raise NotVerified("bad signature length")
    der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
    try:
        leaf.public_key().verify(der, f"{h64}.{p64}".encode(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise NotVerified("payload signature invalid")
    try:
        return json.loads(_b64url(p64))
    except Exception as exc:  # noqa: BLE001
        raise NotVerified(f"payload not JSON: {str(exc)[:80]}")


def _ms(v):
    try:
        return datetime.fromtimestamp(int(v) / 1000.0, tz=timezone.utc)
    except (TypeError, ValueError):
        return None


# ── the account token: which member made this purchase ───────────────────────
# The app asks for one before buying and passes it to StoreKit as the
# purchase's appAccountToken, so a renewal notification that arrives before
# (or without) the app's own report still finds its member.
def account_token(kind: str, sub: str) -> str:
    from . import database as db
    key = f"iap_acct_for:{kind}:{sub}"
    tok = db.cache_get(key)
    if isinstance(tok, str) and tok:
        return tok
    tok = str(uuid.uuid4())
    db.cache_set(f"iap_acct:{tok}", {"kind": kind, "sub": sub}, ttl_seconds=ACCOUNT_TOKEN_TTL)
    db.cache_set(key, tok, ttl_seconds=ACCOUNT_TOKEN_TTL)
    return tok


def _who_for_token(tok: str) -> dict:
    from . import database as db
    if not tok:
        return {}
    v = db.cache_get(f"iap_acct:{str(tok).lower()}")
    return v if isinstance(v, dict) else {}


def _row_for(tx: dict, renewal: dict = None, kind: str = "", sub: str = "") -> dict:
    """The subscriptions-table record for one verified transaction."""
    sandbox = str(tx.get("environment") or "") == "Sandbox"
    expires = _ms(tx.get("expiresDate"))
    grace = _ms((renewal or {}).get("gracePeriodExpiresDate"))
    if grace and (expires is None or grace > expires):
        expires = grace
    if sandbox:
        floor = (_ms(tx.get("purchaseDate")) or datetime.now(timezone.utc)) + timedelta(hours=SANDBOX_HOURS)
        expires = max(expires, floor) if expires else floor
    revoked = bool(tx.get("revocationDate"))
    trial = (str(tx.get("offerDiscountType") or "") == "FREE_TRIAL"
             or (tx.get("offerType") == 1 and tx.get("offerDiscountType") in (None, "FREE_TRIAL")
                 and int(tx.get("price") or 0) == 0))
    status = "canceled" if revoked else ("trialing" if trial else "active")
    rec = {"stripe_customer_id": "apple-sandbox" if sandbox else "apple",
           "stripe_sub_id": f"apple:{tx.get('originalTransactionId')}",
           "status": status, "plan": PRODUCTS.get(str(tx.get("productId") or ""), ""),
           "current_period_end": (datetime.now(timezone.utc) if revoked else expires),
           # Only the renewal info says whether it will renew; without it the
           # stored answer stands (upsert skips None).
           "cancel_at_period_end": ((1 if int(renewal.get("autoRenewStatus", 1)) == 0 else 0)
                                    if renewal else None)}
    if kind == "email" and sub:
        rec["app_email"] = sub
    elif kind == "discord" and sub and not sandbox:
        rec["discord_id"] = sub
    elif kind == "discord" and sub and sandbox:
        # A sandbox purchase unlocks the Discord-signed account in the app but
        # must never reach the role sync: the row carries the id under the
        # sandbox customer, which the role queries skip.
        rec["discord_id"] = sub
    return rec


def _newest_wins(rec: dict, revoked: bool = False) -> dict:
    """Never let an OLDER transaction shorten a subscription: a restore sends
    every transaction and notifications can arrive out of order, so when the
    stored paid-through date is later than this one, only the member link is
    written. A refund or revocation always applies."""
    from . import database as db
    if revoked:
        return rec
    cur = db.subscription_by_sub_id(rec["stripe_sub_id"])
    end = (cur or {}).get("current_period_end")
    new = rec.get("current_period_end")
    if end is not None and new is not None:
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        if end > new:
            return {k: v for k, v in rec.items()
                    if k in ("stripe_sub_id", "stripe_customer_id", "discord_id", "app_email")}
    return rec


def _check(tx: dict) -> None:
    if str(tx.get("bundleId") or "") != BUNDLE_ID:
        raise NotVerified("another app's transaction")
    if str(tx.get("productId") or "") not in PRODUCTS:
        raise NotVerified(f"unknown product {tx.get('productId')}")
    if not tx.get("originalTransactionId"):
        raise NotVerified("no original transaction id")


def verify_purchase(signed: list, kind: str, sub: str) -> dict:
    """The app's report of purchases (a purchase, a renewal it saw, or a
    restore): each StoreKit 2 signed transaction verified and recorded against
    the signed-in member. {ok, recorded, errors[]}."""
    from . import database as db
    out = {"ok": False, "recorded": 0, "errors": []}
    for jws in (signed or [])[:20]:
        try:
            tx = verify_jws(jws)
            _check(tx)
            rec = _newest_wins(_row_for(tx, None, kind, sub), revoked=bool(tx.get("revocationDate")))
            if db.upsert_subscription(rec):
                out["recorded"] += 1
                logger.warning("apple iap: %s %s %s for %s:%s until %s (%s)", rec.get("plan", "-"),
                               rec.get("status", "link only"), rec["stripe_sub_id"], kind, sub[:6] + "…",
                               rec.get("current_period_end", "unchanged"), tx.get("environment"))
        except NotVerified as exc:
            out["errors"].append(str(exc)[:120])
            logger.warning("apple iap: purchase not verified: %s", exc)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append("server error")
            logger.exception("apple iap: verify failed: %s", exc)
    out["ok"] = out["recorded"] > 0
    return out


def claim(signed: list) -> dict:
    """A purchase made in the app WITHOUT AN ACCOUNT (App Review 2026-11-30,
    guideline 5.1.1(v): registration must not be required to buy a
    subscription; FREEZE_LOG 121). Each StoreKit 2 signed transaction is
    verified and recorded with no member link, and the purchase that grants
    access right now is named, so the app can sign in as it (session kind
    "iap", discord_auth.access_for_purchase).

    The same signed transactions Restore Purchases hands any device on the
    buyer's Apple ID, so a new iPhone gets the membership back with no account
    either. A row already linked to an account keeps its link (the upsert
    never blanks one).

    {ok, otx, recorded, reason, errors[]}: reason "not_verified" (nothing
    verified) or "ended" (verified, nothing active)."""
    from . import billing
    from . import database as db
    out = {"ok": False, "otx": "", "recorded": 0, "reason": "", "errors": []}
    seen = []
    for jws in (signed or [])[:20]:
        try:
            tx = verify_jws(jws)
            _check(tx)
            rec = _newest_wins(_row_for(tx, None, "iap", ""), revoked=bool(tx.get("revocationDate")))
            if db.upsert_subscription(rec):
                out["recorded"] += 1
            otx = str(tx.get("originalTransactionId"))
            if otx not in seen:
                seen.append(otx)
            logger.warning("apple iap: claim %s %s %s until %s (%s)", rec.get("plan", "-"),
                           rec.get("status", "link only"), rec["stripe_sub_id"],
                           rec.get("current_period_end", "unchanged"), tx.get("environment"))
        except NotVerified as exc:
            out["errors"].append(str(exc)[:120])
            logger.warning("apple iap: claim not verified: %s", exc)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append("server error")
            logger.exception("apple iap: claim failed: %s", exc)
    if not seen:
        out["reason"] = "not_verified"
        return out
    # The purchase that grants access now, the latest paid-through first.
    best, best_end = "", ""
    for otx in seen:
        acc = billing.row_access(db.subscription_by_sub_id(f"apple:{otx}"))
        if acc.get("active") and (not best or str(acc.get("period_end") or "") > best_end):
            best, best_end = otx, str(acc.get("period_end") or "")
    if not best:
        out["reason"] = "ended"
        return out
    out["ok"], out["otx"] = True, best
    return out


def handle_notification(signed_payload: str) -> dict:
    """An App Store Server Notification (V2): renewals, expiries, refunds,
    auto-renew changes, billing retry. {ok, type, recorded}."""
    from . import database as db
    try:
        note = verify_jws(signed_payload)
        data = note.get("data") or {}
        if str(data.get("bundleId") or BUNDLE_ID) != BUNDLE_ID:
            return {"ok": False, "why": "another app"}
        tx = verify_jws(data["signedTransactionInfo"]) if data.get("signedTransactionInfo") else None
        renewal = verify_jws(data["signedRenewalInfo"]) if data.get("signedRenewalInfo") else None
        ntype = f"{note.get('notificationType')}/{note.get('subtype') or ''}"
        if not tx:
            return {"ok": True, "type": ntype, "recorded": 0}
        _check(tx)
        who = _who_for_token(tx.get("appAccountToken") or "")
        rec = _row_for(tx, renewal, who.get("kind", ""), who.get("sub", ""))
        # An expiry ends access — except in the sandbox, where a reviewer's
        # week lasts minutes and the SANDBOX_HOURS floor is the point.
        if (note.get("notificationType") in ("EXPIRED", "GRACE_PERIOD_EXPIRED")
                and rec["stripe_customer_id"] == "apple"):
            rec["status"] = "canceled"
        revoked = note.get("notificationType") in ("REFUND", "REVOKE") or bool(tx.get("revocationDate"))
        if revoked:
            rec["status"] = "canceled"
            rec["current_period_end"] = datetime.now(timezone.utc)
        if note.get("notificationType") not in ("EXPIRED", "GRACE_PERIOD_EXPIRED"):
            rec = _newest_wins(rec, revoked=revoked)
        ok = bool(db.upsert_subscription(rec))
        logger.warning("apple iap notification %s: %s %s %s until %s", ntype, rec["stripe_sub_id"],
                       rec.get("plan", "-"), rec.get("status", "link only"),
                       rec.get("current_period_end", "unchanged"))
        return {"ok": ok, "type": ntype, "recorded": int(ok)}
    except NotVerified as exc:
        logger.warning("apple iap: notification not verified: %s", exc)
        return {"ok": False, "why": str(exc)[:120]}
    except Exception as exc:  # noqa: BLE001
        logger.exception("apple iap: notification failed: %s", exc)
        return {"ok": False, "why": "server error"}


def is_apple(row: dict) -> bool:
    return str((row or {}).get("stripe_customer_id") or "").startswith("apple")
