"""The member gate — who may call what (operator ruling, 2026-10-06).

Three classes of route:

  PUBLIC      no credentials: the landing/welcome data (results summary),
              billing config + checkout + webhook, auth, sports config,
              health, docs, and routes that verify a session themselves
              (billing portal/status, account delete).
  RESTRICTED  machines only: the bot's result/board ingest and resolve
              routes, and every admin/diagnostic route. Allowed with the
              service token (core/service_token) or the admin token. Never a
              member session.
  PREMIUM     everything else under /api — the member product. Allowed with
              the service token, or with a Bearer session whose membership is
              active (the same check /api/auth/me makes).

THE SWITCH. Enforcement is OFF unless PREMIUM_ENFORCE=1, and can be flipped
instantly, without a deploy, through POST /api/admin/enforce (admin token):
the override lives in the durable cache and is re-read every 20 seconds.
With enforcement off nothing changes for anyone — the gate only records.

The website sends its session on every call (utils/api.js interceptor), the
app attaches it in lib/api.ts, and every bot/publisher call carries the
service token — so turning this on is a change of posture, not of behaviour,
for every legitimate caller.
"""
import hashlib
import hmac
import logging
import os
import time

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("baseline.gate")

ENV_FLAG = "PREMIUM_ENFORCE"
OVERRIDE_KEY = "premium_enforce_override"
OVERRIDE_TTL_S = 20

PUBLIC_EXACT = {
    "/", "/health", "/api/health",
    "/api/results/summary", "/api/results/health",
    "/api/sports",
    "/api/billing/config", "/api/billing/checkout", "/api/billing/webhook",
    "/api/billing/claim", "/api/billing/trial-check", "/api/billing/status",
    # The card-first trial (2026-10-25): the caller is not a member yet, and
    # each route checks the Discord session itself.
    "/api/billing/trial/start", "/api/billing/trial/decide", "/api/billing/trial/accept",
    "/api/billing/portal",            # verifies its own session
    "/api/account/delete",            # verifies its own session
    # Apple In-App Purchase (2026-10-27): the buyer is not a member yet, and
    # the token/verify routes check the session themselves; Apple's
    # notifications are verified by their signature chain.
    "/api/iap/apple/token", "/api/iap/apple/verify", "/api/iap/apple/notifications",
    # A purchase made with no account (FREEZE_LOG 121): the caller has no
    # session yet; the transactions are verified by Apple's signature chain.
    "/api/iap/apple/claim",
    "/api/player/image",              # a picture, same-origin for the website
    "/api/player/image/credit",       # where that picture came from (attribution)
    "/api/admin/enforce",             # admin-token checked in the handler
    "/api/admin/signals",             # admin-token checked in the handler
    "/api/preview/status",            # the anonymous free-look clock (see below)
}
PUBLIC_PREFIX = ("/api/auth/", "/docs", "/openapi", "/redoc")

RESTRICTED_PREFIX = (
    "/api/results/audit", "/api/results/bias", "/api/results/exclude", "/api/results/setline",
    "/api/results/slate",             # move picks onto another day's recap (admin)
    "/api/results/log", "/api/results/update", "/api/results/resolve", "/api/results/pending",
    "/api/results/observe-line",
    "/api/nfl/results/log", "/api/nfl/results/pending", "/api/nfl/results/update",
    "/api/nba/results/log", "/api/nba/results/pending", "/api/nba/results/update",
    "/api/nba/results/exclude", "/api/nba/tracker/", "/api/nba/calibration",
    "/api/nba/recap/",                # the recap's posted mark (bot only)
    "/api/nba/rotation",              # the weekly rotation snapshot + starter flags (machines)
    "/api/billing/subscribers", "/api/billing/ip-history", "/api/billing/resync",
    "/api/search/debug", "/api/search/probe", "/api/proxy/", "/api/cache/clear",
    "/api/nba/diag", "/api/preview/", "/api/odds/", "/api/admin/", "/api/push/send",
    "/api/signals/",                  # shadow-signal evaluation feed (bot only)
)
# Method-specific restricted routes: the bot's board/profile pushes share a
# path with the member-facing GETs.
RESTRICTED_METHOD = (
    ("POST", "/api/nfl/board"), ("POST", "/api/nfl/players"), ("POST", "/api/nba/board"),
    ("POST", "/api/tennis/matchups"),     # the bot's push; GET stays a member route
    ("DELETE", "/api/results/"),
)


def classify(method: str, path: str) -> str:
    if path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX):
        return "public"
    for m, p in RESTRICTED_METHOD:
        if method == m and path.startswith(p):
            return "restricted"
    if path.startswith(RESTRICTED_PREFIX):
        return "restricted"
    if path.startswith("/api/"):
        return "premium"
    return "public"


# ── the switch ───────────────────────────────────────────────────────────────
_override = {"at": 0.0, "val": None}


def _env_on() -> bool:
    return (os.getenv(ENV_FLAG, "0") or "0").strip().lower() in ("1", "true", "yes", "on")


def enforce_on() -> bool:
    now = time.time()
    if now - _override["at"] > OVERRIDE_TTL_S:
        try:
            from . import database
            v = database.cache_get(OVERRIDE_KEY)
            _override["val"] = (v.get("on") if isinstance(v, dict) else None)
        except Exception:  # noqa: BLE001
            _override["val"] = None
        _override["at"] = now
    if isinstance(_override["val"], bool):
        return _override["val"]
    return _env_on()


def set_override(on) -> bool:
    """None clears the override (back to the env default)."""
    try:
        from . import database
        if on is None:
            database.cache_set(OVERRIDE_KEY, {"on": None}, ttl_seconds=1)
            _override["val"] = None
        else:
            database.cache_set(OVERRIDE_KEY, {"on": bool(on)})
            _override["val"] = bool(on)
        _override["at"] = time.time()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("gate: could not set override: %s", exc)
        return False


def status() -> dict:
    return {"enforcing": enforce_on(), "env_default": _env_on(),
            "override": _override["val"], "service_token_set": bool(os.getenv("BASELINE_SERVICE_TOKEN"))}


# ── credentials ──────────────────────────────────────────────────────────────
def is_service(req: Request) -> bool:
    expected = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    supplied = req.headers.get("x-service-token", "")
    return bool(expected) and hmac.compare_digest(supplied, expected)


def is_admin(req: Request) -> bool:
    for env, header in (("ADMIN_TOKEN", "x-admin-token"), ("OWNER_TOKEN", "x-owner-token")):
        expected = (os.getenv(env) or "").strip()
        supplied = req.headers.get(header, "")
        if expected and supplied and hmac.compare_digest(supplied, expected):
            return True
    return False


# Membership per session token, cached a minute: the role lookup behind it has
# its own five-minute cache, this just keeps a board scroll from re-asking.
# A refusal that only means "Discord could not be asked" is held for a few
# seconds, not a minute (2026-11-03): one rate-limited lookup used to lock a
# member out of every route for the full minute.
_members: dict = {}
MEMBER_TTL_S = 60
UNSURE_TTL_S = 5


def member_active(req: Request) -> tuple:
    """(authenticated, active) for the Bearer session on this request."""
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    if not tok:
        return (False, False)
    h = hashlib.sha256(tok.encode()).hexdigest()
    hit = _members.get(h)
    if hit and (time.time() - hit[0]) < hit[2]:
        return hit[1]
    ttl = MEMBER_TTL_S
    try:
        from . import discord_auth
        data = discord_auth.read_session(tok)
        if not data or data.get("sub") in (None, "", "state"):
            res = (False, False)
        elif (data.get("k") or "discord") == "email":
            res = (True, bool(discord_auth.access_for_email(str(data["sub"])).get("active")))
        elif data.get("k") == "iap":
            # An App Store purchase with no account (FREEZE_LOG 121).
            res = (True, bool(discord_auth.access_for_purchase(str(data["sub"])).get("active")))
        else:
            acc = discord_auth.access_for(str(data["sub"]), data.get("u", ""))
            res = (True, bool(acc.get("active")))
            if not res[1] and acc.get("reason") == "role_check_unavailable":
                ttl = UNSURE_TTL_S
    except Exception as exc:  # noqa: BLE001 — a lookup failure must not open the gate
        logger.warning("gate: membership check failed: %s", exc)
        res = (False, False)
        ttl = UNSURE_TTL_S
    # Trim occasionally so the map cannot grow without bound.
    if len(_members) > 5000:
        _members.clear()
    _members[h] = (time.time(), res, ttl)
    return res


def forget(tok: str) -> None:
    try:
        _members.pop(hashlib.sha256(tok.encode()).hexdigest(), None)
    except Exception:  # noqa: BLE001
        pass


# ── the free look ────────────────────────────────────────────────────────────
# THE FREE LOOK IS THE WHOLE APP FOR ITS WINDOW (AuthGate's "See today's
# board"). Once enforcement went on it was dead: /api/preview/status sat under
# the restricted prefix, so the visitor's own clock request was refused, and
# every member route would have refused them anyway (operator 2026-10-21: "the
# see todays board option is not bringing me to see the full board").
#
# /api/preview/status now answers anyone and, while the visitor's server-side
# window is open, hands back a pass signed with the app secret that expires
# when the window does. The website sends it on every call. It is checked here
# with no database read, and it is worthless once the window has closed.
PREVIEW_HEADER = "x-preview-pass"
PREVIEW_MAX_S = int(os.getenv("PREVIEW_WINDOW_SECONDS", "60") or "60") + 10


def _preview_sig(expires_at: int) -> str:
    secret = (os.getenv("APP_SESSION_SECRET", "") or "baseline").encode()
    return hmac.new(secret, f"preview|{expires_at}".encode(), hashlib.sha256).hexdigest()[:40]


def preview_pass(expires_at: int) -> str:
    return f"{int(expires_at)}.{_preview_sig(int(expires_at))}"


def preview_pass_ok(req: Request) -> bool:
    """A live WEBSITE pass (the anonymous free look). See preview_kind. Minted
    only while WEB_PREVIEW_ACCOUNT=0 since 2026-11-17 (FREEZE_LOG 100): the
    website's preview now gets the account-bound app pass below."""
    return preview_kind(req) == "web"


# THE APP'S PASS IS THE ACCOUNT'S (operator 2026-11-17, FREEZE_LOG 100;
# src/app_preview.py): "exp.tag.sig", where tag says whose account it was
# minted for. It is honoured only beside that account's own session, so it
# cannot be lent, and never on the routes that carry posted picks.
def _app_preview_sig(expires_at: int, tag: str) -> str:
    secret = (os.getenv("APP_SESSION_SECRET", "") or "baseline").encode()
    return hmac.new(secret, f"preview-app|{expires_at}|{tag}".encode(),
                    hashlib.sha256).hexdigest()[:40]


def preview_pass_app(expires_at: int, tag: str) -> str:
    return f"{int(expires_at)}.{tag}.{_app_preview_sig(int(expires_at), tag)}"


def session_data(req: Request):
    """The verified session payload behind the Bearer header, or None."""
    tok = req.headers.get("authorization", "").replace("Bearer ", "").strip()
    if not tok:
        return None
    try:
        from . import discord_auth
        return discord_auth.read_session(tok)
    except Exception:  # noqa: BLE001
        return None


def preview_kind(req: Request) -> str:
    """"web" for a live website pass, "app" for a live app pass that belongs to
    the session it travels with, "" for anything else."""
    parts = (req.headers.get(PREVIEW_HEADER) or "").split(".")
    if len(parts) not in (2, 3) or not parts[0].isdigit() or not parts[-1]:
        return ""
    exp = int(parts[0])
    left = exp - time.time()
    # Never longer than one window from now, so a pass cannot be minted ahead.
    if left <= 0 or left > PREVIEW_MAX_S:
        return ""
    if len(parts) == 2:
        return "web" if hmac.compare_digest(parts[1], _preview_sig(exp)) else ""
    tag, sig = parts[1], parts[2]
    if not tag or not hmac.compare_digest(sig, _app_preview_sig(exp, tag)):
        return ""
    from . import app_preview
    subj = app_preview.subject(session_data(req))
    if not subj or not hmac.compare_digest(tag, app_preview.bind_tag(subj)):
        return ""
    return "app"


# ── the middleware ───────────────────────────────────────────────────────────
async def middleware(req: Request, call_next):
    if req.method == "OPTIONS":
        return await call_next(req)
    cls = classify(req.method, req.url.path)
    if cls == "public" or is_service(req):
        return await call_next(req)
    if cls == "restricted":
        if is_admin(req):
            return await call_next(req)
        if not enforce_on():
            return await call_next(req)
        return JSONResponse({"detail": "service or admin token required"}, status_code=401)
    # premium
    if not enforce_on():
        return await call_next(req)
    authed, active = member_active(req)
    if active:
        return await call_next(req)
    kind = preview_kind(req)
    if kind == "web":
        return await call_next(req)
    if kind == "app":
        # The app's preview never shows posted picks (src/app_preview.py): the
        # empty shape of the route, so an app that still has a Picks tab draws
        # its empty state rather than an error.
        from . import app_preview
        if req.url.path in app_preview.PICKS_PATHS:
            return JSONResponse(app_preview.members_only_body(req.url.path))
        return await call_next(req)
    if not authed:
        return JSONResponse({"detail": "sign in required"}, status_code=401)
    return JSONResponse({"detail": "membership required"}, status_code=403)
