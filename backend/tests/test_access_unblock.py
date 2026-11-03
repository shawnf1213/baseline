"""Access is not taken away by a lookup failure or a declined charge
(operator 2026-11-03: "remove all blocks at this time").

Offline: Discord, Stripe and the durable cache are stubbed.
    python -m pytest tests/test_access_unblock.py -q
"""
import importlib
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

PREMIUM = "111"


class _Resp:
    def __init__(self, code, roles=(), retry_after=None):
        self.status_code = code
        self._roles = list(roles)
        self.headers = {"Retry-After": str(retry_after)} if retry_after else {}

    def json(self):
        return {"roles": self._roles} if self.status_code == 200 else {"retry_after": 0.5}


def _fresh(monkeypatch, last_known="1", past_due="1"):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "x")
    monkeypatch.setenv("DISCORD_GUILD_ID", "1")
    monkeypatch.setenv("DISCORD_PREMIUM_ROLE_IDS", PREMIUM)
    monkeypatch.setenv("ROLE_LAST_KNOWN", last_known)
    monkeypatch.setenv("PAST_DUE_ACCESS", past_due)
    from src import billing, database, discord_auth
    importlib.reload(database)
    importlib.reload(billing)
    importlib.reload(discord_auth)
    store = {}
    monkeypatch.setattr(database, "cache_set",
                        lambda k, v, ttl_seconds=None: store.__setitem__(k, v) or True)
    monkeypatch.setattr(database, "cache_get", lambda k: store.get(k))
    return discord_auth, billing, database, store


def _stripe(monkeypatch, billing, active=False, status="none"):
    monkeypatch.setattr(billing, "has_access",
                        lambda **kw: {"active": active, "status": status})


def test_rate_limited_member_keeps_access_from_this_process(monkeypatch):
    da, billing, _, _ = _fresh(monkeypatch)
    _stripe(monkeypatch, billing)
    calls = []
    monkeypatch.setattr(da.requests, "get",
                        lambda *a, **k: calls.append(1) or _Resp(200, [PREMIUM]))
    assert da.access_for("42")["active"] is True
    # the cache expires and Discord now rate-limits
    da._role_cache["42"] = (time.time() - 10_000, da._role_cache["42"][1])
    monkeypatch.setattr(da.requests, "get",
                        lambda *a, **k: calls.append(1) or _Resp(429, retry_after=5))
    out = da.access_for("42")
    assert out["active"] is True and out["reason"] == "premium_role"
    # inside Retry-After nothing is sent to Discord at all
    n = len(calls)
    da._role_cache["42"] = (time.time() - 10_000, da._role_cache["42"][1])
    assert da.access_for("42")["active"] is True
    assert len(calls) == n


def test_after_a_restart_the_durable_record_decides(monkeypatch):
    da, billing, _, store = _fresh(monkeypatch)
    _stripe(monkeypatch, billing)
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(200, [PREMIUM]))
    assert da.access_for("42")["active"] is True
    assert store["role_last_known:42"]["premium"] is True
    da._role_cache.clear()                                  # a new process
    da._rate_limited["until"] = 0.0
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(500))
    out = da.access_for("42")
    assert out["active"] is True and out.get("role_check") == "last_known"


def test_role_removed_for_real_is_respected(monkeypatch):
    da, billing, _, store = _fresh(monkeypatch)
    _stripe(monkeypatch, billing)
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(200, [PREMIUM]))
    assert da.access_for("42")["active"] is True
    da._role_cache.clear()
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(200, ["999"]))
    out = da.access_for("42")
    assert out["active"] is False and out["reason"] == "in_guild_no_role"
    assert store["role_last_known:42"]["premium"] is False


def test_never_seen_and_unreachable_stays_refused_unless_stripe(monkeypatch):
    da, billing, _, _ = _fresh(monkeypatch)
    _stripe(monkeypatch, billing)
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(503))
    out = da.access_for("77")
    assert out["active"] is False and out["reason"] == "role_check_unavailable"
    _stripe(monkeypatch, billing, active=True, status="active")
    out = da.access_for("77")
    assert out["active"] is True and out["reason"] == "stripe_subscription"


def test_switch_off_is_the_old_fail_closed_check(monkeypatch):
    da, billing, _, _ = _fresh(monkeypatch, last_known="0")
    _stripe(monkeypatch, billing, active=True, status="active")
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(200, [PREMIUM]))
    assert da.access_for("42")["active"] is True
    da._role_cache["42"] = (time.time() - 10_000, da._role_cache["42"][1])
    monkeypatch.setattr(da.requests, "get", lambda *a, **k: _Resp(429, retry_after=5))
    out = da.access_for("42")
    assert out["active"] is False and out["reason"] == "role_check_unavailable"


def test_past_due_keeps_access_and_the_switch_restores_strict(monkeypatch):
    end = datetime.now(timezone.utc) + timedelta(days=5)
    row = {"status": "past_due", "current_period_end": end, "plan": "weekly",
           "stripe_customer_id": "cus_x"}
    _, billing, database, _ = _fresh(monkeypatch)
    monkeypatch.setattr(database, "find_subscription", lambda **kw: row)
    assert "past_due" in database.ENTITLED_STATUSES
    assert billing.has_access(email="a@b.c")["active"] is True
    _, billing, database, _ = _fresh(monkeypatch, past_due="0")
    monkeypatch.setattr(database, "find_subscription", lambda **kw: row)
    assert "past_due" not in database.ENTITLED_STATUSES
    assert billing.has_access(email="a@b.c")["active"] is False


def test_gate_holds_an_unsure_refusal_for_seconds_not_a_minute(monkeypatch):
    da, billing, _, _ = _fresh(monkeypatch)
    from src import gate
    importlib.reload(gate)
    monkeypatch.setattr(da, "read_session", lambda tok: {"sub": "77", "u": "x"})
    monkeypatch.setattr(da, "access_for",
                        lambda did, u="": {"active": False, "reason": "role_check_unavailable"})

    class _Req:
        headers = {"authorization": "Bearer tok"}

    assert gate.member_active(_Req()) == (True, False)
    assert next(iter(gate._members.values()))[2] == gate.UNSURE_TTL_S
    monkeypatch.setattr(da, "access_for",
                        lambda did, u="": {"active": False, "reason": "not_in_guild"})
    gate._members.clear()
    gate.member_active(_Req())
    assert next(iter(gate._members.values()))[2] == gate.MEMBER_TTL_S
