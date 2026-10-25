"""
The free-trial gate — card first (operator, 2026-10-25).

THE RULES, in the order they are applied once the card is known:

  1. NO FINGERPRINT -> no trial. A payment method with no card fingerprint
     (card.fingerprint) and no Cash App buyer id (cashapp.buyer_id) cannot be
     recognised again, so it cannot have a "first" trial. It can still
     subscribe.
  2. RETURNING CARD -> no trial, but the first week back is $5 (then
     $10/week), or straight to $30 monthly. A card (or Cash App buyer) that
     has EVER had a trial or a subscription here. ("Block repeat-card trials,
     but instead of the plain 'already used' message, offer returning cards a
     first week for $5" — revisited after four weeks; every offer and what was
     taken is recorded in trial_decisions.)
  3. DISCORD ALREADY USED -> no trial. One trial per Discord account, ever.
  4. PREPAID CARD -> no trial; subscribing is allowed.
  5. THE OLD SIGNALS (email / sign-up address / device, 2026-09-21) -> no trial.
  6. Otherwise the 3-day trial starts on that card.

BEFORE THE CARD there is one rule: a trial needs a Discord account linked
through Discord's own sign-in (oauth_discord_id). A session minted from a
checkout's client_reference_id names a Discord id nobody proved they own.

Why card first: Stripe's hosted checkout only shows us the card AFTER the
subscription it creates, trial included. So the card is saved first (Checkout
in setup mode — no charge), the rules run here, and the backend starts the
trial or the paid subscription on that card (src/billing.py).

Field names checked against Stripe's API reference on 2026-10-25:
PaymentMethod.card.fingerprint, .card.funding (credit | debit | prepaid |
unknown), .card.wallet.type, .cashapp.buyer_id. Stripe notes that Apple Pay /
Google Pay may give the device's tokenized number instead of the card's, so a
wallet card on another phone reads as a new card — the gate catches the repeat
it can see.

Pure functions: no Stripe, no database. src/billing.py supplies the facts.
"""
import json
from urllib.parse import urlparse

TRIAL_DAYS = 3
RETURNING_COUPON_ID = "baseline-returning-5"     # $5 off the first weekly invoice
RETURNING_OFFER = "returning5"

DECISIONS = ("trial", "returning", "discord_used", "prepaid", "no_fingerprint", "prior_signup")


def oauth_discord_id(session: dict) -> str:
    """The Discord id of a session Discord's own sign-in issued, '' otherwise.

    The OAuth callback stamps "o": 1 (since 2026-10-25) and has always carried
    the Discord username; the only other Discord-kind session — minted from a
    paid checkout's client_reference_id — carries neither. An email session
    never qualifies."""
    if not isinstance(session, dict):
        return ""
    if (session.get("k") or "discord") != "discord":
        return ""
    sub = str(session.get("sub") or "").strip()
    if not sub or sub == "state":
        return ""
    if session.get("o") == 1 or str(session.get("u") or "").strip():
        return sub
    return ""


def payment_identity(pm: dict) -> dict:
    """{ident, funding, wallet, type} for a PaymentMethod (a dict-like Stripe
    object). ident is "card:<fingerprint>" / "cashapp:<buyer_id>", or "" when
    the method carries neither."""
    pm = pm or {}
    kind = pm.get("type") or ""
    if kind == "card":
        card = pm.get("card") or {}
        fp = str(card.get("fingerprint") or "").strip()
        return {"ident": f"card:{fp}" if fp else "", "type": "card",
                "funding": str(card.get("funding") or "unknown"),
                "wallet": str((card.get("wallet") or {}).get("type") or "")}
    if kind == "cashapp":
        buyer = str((pm.get("cashapp") or {}).get("buyer_id") or "").strip()
        return {"ident": f"cashapp:{buyer}" if buyer else "", "type": "cashapp",
                "funding": "", "wallet": "cashapp"}
    return {"ident": "", "type": kind, "funding": "", "wallet": ""}


def decide(*, ident: str, funding: str = "", identity_seen: bool = False,
           discord_used: bool = False, prior_signup: bool = False) -> dict:
    """The decision for a card that has just been saved. {decision, trial, offer}."""
    if not ident:
        return {"decision": "no_fingerprint", "trial": False, "offer": ""}
    if identity_seen:
        return {"decision": "returning", "trial": False, "offer": RETURNING_OFFER}
    if discord_used:
        return {"decision": "discord_used", "trial": False, "offer": ""}
    if (funding or "").lower() == "prepaid":
        return {"decision": "prepaid", "trial": False, "offer": ""}
    if prior_signup:
        return {"decision": "prior_signup", "trial": False, "offer": ""}
    return {"decision": "trial", "trial": True, "offer": ""}


# ── WHERE THEY CAME FROM ─────────────────────────────────────────────────────
# The site keeps the first tagged visit (or, failing a tag, the referring site)
# for 30 days and sends it with every checkout. Only these keys are kept, each
# clipped, so the field cannot be used to stuff arbitrary text into Stripe.
SOURCE_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_content",
               "utm_term", "ref", "referrer", "landing")
_REFERRER_SOURCE = (
    (("t.co", "x.com", "twitter.com"), "x"),
    (("discord.com", "discord.gg", "discordapp.com"), "discord"),
    (("whop.com",), "whop"),
    (("google.", "bing.com", "duckduckgo.com"), "search"),
    (("instagram.com",), "instagram"),
    (("tiktok.com",), "tiktok"),
    (("reddit.com",), "reddit"),
    (("youtube.com", "youtu.be"), "youtube"),
)


def clean_source(raw) -> dict:
    """The attribution fields the client sent, whitelisted and clipped."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k in SOURCE_KEYS:
        v = raw.get(k)
        if isinstance(v, (str, int, float)) and str(v).strip():
            out[k] = str(v).strip()[:120]
    return out


def source_label(src: dict) -> str:
    """One word for `source`: the utm_source, else ref, else what the referring
    site was (x, discord, whop, search …), else direct."""
    src = src or {}
    tag = (src.get("utm_source") or src.get("ref") or "").strip().lower()
    if tag:
        return "".join(c for c in tag if c.isalnum() or c in "-_.")[:40] or "tagged"
    ref = (src.get("referrer") or "").strip().lower()
    if ref:
        host = urlparse(ref if "//" in ref else "//" + ref).hostname or ref
        for needles, label in _REFERRER_SOURCE:
            if any(n in host for n in needles):
                return label
        return "referral"
    return "direct"


def source_json(src: dict) -> str:
    """The cleaned tags as compact JSON for Stripe metadata (500-char values):
    the least useful keys are dropped until it fits, so it always parses."""
    d = clean_source(src)
    for drop in ("landing", "utm_term", "utm_content", "referrer", "utm_medium", "utm_campaign"):
        s = json.dumps(d, separators=(",", ":"))
        if len(s) <= 480:
            return s
        d.pop(drop, None)
    return json.dumps({k: d[k] for k in ("utm_source", "ref") if k in d}, separators=(",", ":"))
