"""THE APP'S FREE PREVIEW: AN ACCOUNT FIRST, ONE PER ACCOUNT AND ONE PER DEVICE,
AND NO PICKS (operator, 2026-11-17, FREEZE_LOG 100):

  "the free preview on the app app doesnt seem to have a limit per device, we
  should implement an account needing to be made for the preview and limit it
  per account and device. also, if the device/account is accessed without a
  subscription, the picks tab should not be visible"

WHAT IT WAS. The iOS app's 60-second look (operator 2026-10-27) ran on an
anonymous clock keyed by the install id the app keeps in the keychain
(x-app-device), and PREVIEW_RESET_HOURS=24 on Railway reopened that clock a day
after it started. Every phone had a fresh minute every day, signed in or not,
and the pass it carried opened every member route, the posted picks included.

WHAT IT IS NOW, for the app (a request carrying x-app-device), and since the
same evening for the website too (below):
  * A SIGNED-IN ACCOUNT IS REQUIRED. No Bearer session, no preview.
  * ONE PREVIEW PER ACCOUNT AND ONE PER DEVICE. The account's clock and the
    device's clock are claimed together and share one window: the preview runs
    only while both are inside it. A second account on a phone that has had its
    preview gets nothing, and so does an account that has had its preview, on a
    second phone. Once ever by default; APP_PREVIEW_RESET_HOURS > 0 reopens both
    clocks that long after they started, if once ever turns out to be too strict.
  * NO PICKS. The pass handed back is bound to the account (src/gate.py) and is
    refused on PICKS_PATHS, the routes that carry Baseline's posted picks. The
    app hides its Picks tab while previewing; the server would not fill it.
  * APP REVIEW'S ACCOUNTS are not counted, so every reviewer, on every review
    device, gets the same 60 seconds a new member gets.

THE WEBSITE FOLLOWS THE SAME RULES (operator, 2026-11-17: "website should
follow same format as well yes"). Its device is the browser: a random id the
site keeps in localStorage and sends as x-web-device. It's weaker than the
iPhone's keychain id (clearing the site's data makes a new one), but a new
browser id still needs a new, verified account. A website request with no
device id gets no preview: the old anonymous, address-keyed look is gone.
APP_PREVIEW_ACCOUNT=0 puts the iPhone app back on its anonymous per-install
clock, and WEB_PREVIEW_ACCOUNT=0 puts the website back on its anonymous
per-address clock (src/gate.py, main.preview_status).

The clock rows live in preview_sessions beside the website's, under keys that
are salted hashes ("app2a:" account, "app2d:" device): the table recognises a
returning account or phone and never names one.
"""
import datetime as dt
import hashlib
import os

def _flag(name: str) -> bool:
    return (os.getenv(name, "1") or "1").strip().lower() in ("1", "true", "yes", "on")


ON = _flag("APP_PREVIEW_ACCOUNT")          # the iPhone app (x-app-device)
WEB_ON = _flag("WEB_PREVIEW_ACCOUNT")      # the website (x-web-device, or nothing)
RESET_HOURS = float(os.getenv("APP_PREVIEW_RESET_HOURS", "0") or "0")

# The routes that carry Baseline's posted picks: the three records (tennis,
# NFL, NBA — the Picks tab, and the ⭐ the NFL/NBA board merges in) and the NBA
# status-updates feed, which is written about the plays Baseline posted.
PICKS_PATHS = frozenset({
    "/api/results/record",
    "/api/nfl/results/record",
    "/api/nba/results/record",
    "/api/nba/updates",
})

# What a preview pass gets on those routes instead of the picks: the empty
# shape each one normally returns, so an app that still shows a Picks tab (1.1)
# draws its empty state rather than an error. `members_only` says why.
_MEMBERS_ONLY = {"members_only": True, "detail": "Picks are for members."}


def members_only_body(path: str) -> dict:
    if path == "/api/nba/updates":
        return {"updates": [], **_MEMBERS_ONLY}
    if path == "/api/results/record":
        return {"picks": [], "underdog": {"picks": []}, "ready": True, **_MEMBERS_ONLY}
    return {"picks": [], "ready": True, **_MEMBERS_ONLY}


def _secret() -> str:
    return os.getenv("APP_SESSION_SECRET", "") or "baseline"


def _h(*parts: str) -> str:
    return hashlib.sha256("|".join((_secret(), "appv2") + parts).encode()).hexdigest()


def device_id(raw) -> str:
    """The app's install id (a random UUID in the keychain), or "" if absent or
    malformed. Same test main._preview_key has always applied."""
    dev = (raw or "").strip().lower()
    if len(dev) == 36 and dev.count("-") == 4 and all(c in "0123456789abcdef-" for c in dev):
        return dev
    return ""


def subject(session) -> str:
    """"email:<address>" or "discord:<id>" for a verified session payload
    (discord_auth.read_session), "" for none. The same two kinds every other
    reader of the session distinguishes (gate.member_active)."""
    if not isinstance(session, dict):
        return ""
    sub = str(session.get("sub") or "").strip()
    if not sub or sub == "state":
        return ""
    if (session.get("k") or "discord") == "email":
        return f"email:{sub.lower()}"
    if session.get("k") == "iap":   # an App Store purchase with no account (FREEZE_LOG 121)
        return f"iap:{sub}"
    return f"discord:{sub}"


def account_key(subj: str) -> str:
    return f"app2a:{_h('acct', subj)}"


def device_key(dev: str) -> str:
    return f"app2d:{_h('dev', dev)}"


def bind_tag(subj: str) -> str:
    """What a preview pass carries to say whose it is (src/gate.py)."""
    return _h("bind", subj)[:16]


def is_reviewer(subj: str) -> bool:
    """App Review's sign-ins: the member account (APP_REVIEWER_EMAILS / _DISCORD_IDS)
    and the purchase account (APP_REVIEWER_PURCHASE_EMAIL). Reviewers share
    accounts and devices across reviews; counting them would leave the next
    reviewer a preview button that says it has been used."""
    try:
        from . import discord_auth, magic_link
    except Exception:  # noqa: BLE001
        return False
    if subj.startswith("email:"):
        mail = subj[len("email:"):]
        return mail in discord_auth.REVIEWER_EMAILS or (
            bool(magic_link.PURCHASE_REVIEW_EMAIL) and mail == magic_link.PURCHASE_REVIEW_EMAIL)
    if subj.startswith("discord:"):
        return subj[len("discord:"):] in discord_auth.REVIEWER_DISCORD_IDS
    return False


def decide(now: dt.datetime, starts: dict, window_seconds: int, reset_hours: float = 0.0) -> dict:
    """The rule, with no database: `starts` maps each clock ("account",
    "device") to when it started, or None for a clock never started.

    The clocks share ONE window, from the earliest start among them. A clock
    older than reset_hours (only when > 0) counts as never started: reopened.
    Refused once the shared window has run out, naming the clock that closed it
    (the account first when both did).
    """
    live = {}
    for name, t in (starts or {}).items():
        if t is None:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.timezone.utc)
        if reset_hours > 0 and (now - t).total_seconds() > reset_hours * 3600.0:
            continue
        live[name] = t
    started = min(live.values()) if live else now
    remaining = int(max(0.0, window_seconds - (now - started).total_seconds()))
    if remaining <= 0:
        closed = [n for n in ("account", "device") if live.get(n) == started] or sorted(live)
        return {"allowed": False, "remaining": 0, "started": started,
                "reason": f"{closed[0]}_used" if closed else "used"}
    return {"allowed": True, "remaining": remaining, "started": started, "reason": ""}
