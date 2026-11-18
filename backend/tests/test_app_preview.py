"""The app's free preview: an account first, one preview per account and one per
device, and no picks (operator 2026-11-17, FREEZE_LOG 100).

Pins:
  * the rule (app_preview.decide): one shared window from the earliest clock;
    refused once it has run out, naming the clock that closed it; once ever by
    default, reopened only with APP_PREVIEW_RESET_HOURS;
  * the store (database.preview_claim / preview_forget) against SQLite: a grant
    spends the account and the phone together, a refusal starts no clock, and it
    fails closed without a database;
  * the passes (gate.preview_kind): an app pass is honoured only beside the
    session it was minted for; the website's pass is unchanged;
  * the middleware: an app pass gets the empty members-only shape on the
    posted-picks routes and through everywhere else; a website pass and a member
    still get the picks;
  * the endpoint (main.preview_status): 401 without a session, a bound pass with
    one, App Review's accounts never counted, the website and the off switch on
    the old anonymous clock.

    cd backend && python -m unittest tests.test_app_preview -v

No network and no Postgres.
"""
import asyncio
import datetime as dt
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("APP_SESSION_SECRET", "test-session-secret")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from src import app_preview, database, discord_auth, gate  # noqa: E402

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 11, 17, 18, 0, tzinfo=UTC)
W = 60
DEV1 = "0f8b5a52-1c7e-4f43-9d6a-2b9c1e7a4d10"
DEV2 = "7c2d9e41-5b3a-4c8f-a1e6-9d0b3f2c8e57"


def email_session(addr="fan@example.com"):
    return discord_auth.make_session(addr, addr.split("@")[0], kind="email")


class FakeReq:
    """What the gate and the endpoint read: headers (lowercase, as Starlette
    serves them), the method and the path."""
    def __init__(self, headers=None, path="/api/board/live", method="GET"):
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.method = method
        self.url = type("U", (), {"path": path})()


def auth(sess):
    return {"authorization": f"Bearer {sess}"}


# ── the rule ─────────────────────────────────────────────────────────────────
class Decide(unittest.TestCase):
    def d(self, now_s=0, reset=0.0, **starts):
        st = {k: (None if v is None else T0 + dt.timedelta(seconds=v)) for k, v in starts.items()}
        return app_preview.decide(T0 + dt.timedelta(seconds=now_s), st, W, reset)

    def test_a_new_account_on_a_new_phone_gets_the_whole_window(self):
        out = self.d(account=None, device=None)
        self.assertEqual((out["allowed"], out["remaining"], out["started"]), (True, 60, T0))

    def test_the_clock_keeps_running_inside_the_window(self):
        out = self.d(now_s=20, account=0, device=0)
        self.assertEqual((out["allowed"], out["remaining"]), (True, 40))

    def test_an_account_that_had_its_preview_is_refused(self):
        out = self.d(now_s=61, account=0, device=None)
        self.assertEqual((out["allowed"], out["reason"]), (False, "account_used"))

    def test_a_phone_that_had_its_preview_is_refused(self):
        out = self.d(now_s=61, account=None, device=0)
        self.assertEqual((out["allowed"], out["reason"]), (False, "device_used"))

    def test_both_spent_names_the_account(self):
        self.assertEqual(self.d(now_s=3600, account=0, device=0)["reason"], "account_used")

    def test_the_earliest_clock_is_the_one_that_closed_it(self):
        out = self.d(now_s=100, account=50, device=0)
        self.assertEqual((out["allowed"], out["reason"]), (False, "device_used"))

    def test_a_second_phone_mid_preview_shares_what_is_left(self):
        out = self.d(now_s=45, account=0, device=None)
        self.assertEqual((out["allowed"], out["remaining"], out["started"]), (True, 15, T0))

    def test_once_ever_by_default(self):
        self.assertFalse(self.d(now_s=30 * 86400, account=0, device=0)["allowed"])

    def test_reset_hours_reopens_both(self):
        out = self.d(now_s=25 * 3600, reset=24, account=0, device=0)
        self.assertEqual((out["allowed"], out["remaining"]), (True, 60))
        # ...but not before it is due.
        self.assertFalse(self.d(now_s=23 * 3600, reset=24, account=0, device=0)["allowed"])

    def test_naive_times_read_as_utc(self):
        out = app_preview.decide(T0 + dt.timedelta(seconds=30),
                                 {"account": T0.replace(tzinfo=None), "device": None}, W)
        self.assertEqual((out["allowed"], out["remaining"]), (True, 30))


# ── identities and keys ──────────────────────────────────────────────────────
class Keys(unittest.TestCase):
    def test_device_id(self):
        self.assertEqual(app_preview.device_id(DEV1.upper()), DEV1)
        for bad in ("", None, "not-a-uuid", DEV1 + "0", DEV1.replace("-", "x")):
            self.assertEqual(app_preview.device_id(bad), "", bad)

    def test_subject(self):
        self.assertEqual(app_preview.subject({"sub": "Fan@Example.com", "k": "email"}),
                         "email:fan@example.com")
        self.assertEqual(app_preview.subject({"sub": "123456789"}), "discord:123456789")
        for none in (None, {}, {"sub": ""}, {"sub": "state"}, "x"):
            self.assertEqual(app_preview.subject(none), "")

    def test_keys_are_salted_hashes_that_name_no_one(self):
        a = app_preview.account_key("email:fan@example.com")
        d = app_preview.device_key(DEV1)
        self.assertTrue(a.startswith("app2a:") and d.startswith("app2d:"))
        self.assertEqual(a, app_preview.account_key("email:fan@example.com"))
        self.assertNotEqual(a, app_preview.account_key("email:other@example.com"))
        self.assertNotIn("fan", a)
        self.assertNotIn(DEV1, d)

    def test_reviewers(self):
        with mock.patch.object(discord_auth, "REVIEWER_EMAILS", {"review@example.com"}), \
             mock.patch.object(discord_auth, "REVIEWER_DISCORD_IDS", {"42"}):
            from src import magic_link
            with mock.patch.object(magic_link, "PURCHASE_REVIEW_EMAIL", "buy@example.com"):
                self.assertTrue(app_preview.is_reviewer("email:review@example.com"))
                self.assertTrue(app_preview.is_reviewer("email:buy@example.com"))
                self.assertTrue(app_preview.is_reviewer("discord:42"))
                self.assertFalse(app_preview.is_reviewer("email:fan@example.com"))
                self.assertFalse(app_preview.is_reviewer("discord:43"))
            with mock.patch.object(magic_link, "PURCHASE_REVIEW_EMAIL", ""):
                self.assertFalse(app_preview.is_reviewer("email:"))


# ── the store ────────────────────────────────────────────────────────────────
class SqliteCase(unittest.TestCase):
    """An in-memory SQLite database with every table, in place of Postgres."""

    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
        database.Base.metadata.create_all(engine)
        self._p = [mock.patch.object(database, "_engine", engine),
                   mock.patch.object(database, "_Session",
                                     sessionmaker(bind=engine, expire_on_commit=False)),
                   mock.patch.object(database, "_READY", True)]
        for p in self._p:
            p.start()

    def tearDown(self):
        for p in reversed(self._p):
            p.stop()

    @staticmethod
    def keys(acct, dev):
        return {"account": app_preview.account_key(f"email:{acct}"),
                "device": app_preview.device_key(dev)}

    def claim(self, acct, dev):
        return database.preview_claim(self.keys(acct, dev), W)

    def age_everything(self, seconds=3600):
        """Every clock started `seconds` ago: the window is long gone."""
        with database._session() as s:
            for r in s.query(database.PreviewSession).all():
                r.first_seen = dt.datetime.now(UTC) - dt.timedelta(seconds=seconds)

    def rows(self):
        with database._session() as s:
            return {r.visitor_key for r in s.query(database.PreviewSession).all()}


class Store(SqliteCase):
    """database.preview_claim / preview_forget / delete_account."""

    def test_one_preview_per_account_and_per_phone(self):
        first = self.claim("a@example.com", DEV1)
        self.assertTrue(first["ok"] and first["allowed"])
        self.assertGreaterEqual(first["remaining"], 58)
        self.assertEqual(self.rows(), set(self.keys("a@example.com", DEV1).values()))
        self.age_everything()
        # The same account on the same phone, a new account on that phone, and
        # that account on a new phone: all refused, each naming its reason.
        self.assertEqual(self.claim("a@example.com", DEV1)["reason"], "account_used")
        self.assertEqual(self.claim("b@example.com", DEV1)["reason"], "device_used")
        self.assertEqual(self.claim("a@example.com", DEV2)["reason"], "account_used")
        # A refusal starts no clock: b and the second phone are both still fresh.
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue(self.claim("b@example.com", DEV2)["allowed"])

    def test_inside_the_window_a_second_ask_gets_what_is_left(self):
        self.assertTrue(self.claim("a@example.com", DEV1)["allowed"])
        again = self.claim("a@example.com", DEV1)
        self.assertTrue(again["allowed"])
        self.assertLessEqual(again["remaining"], W)
        # A second phone signing in to the same account mid-preview shares it,
        # and that phone is spent with it.
        self.assertTrue(self.claim("a@example.com", DEV2)["allowed"])
        self.age_everything()
        self.assertEqual(self.claim("c@example.com", DEV2)["reason"], "device_used")

    def test_forget_reopens(self):
        self.claim("a@example.com", DEV1)
        self.age_everything()
        self.assertEqual(database.preview_forget(list(self.keys("a@example.com", DEV1).values())), 2)
        self.assertTrue(self.claim("a@example.com", DEV1)["allowed"])

    def test_account_deletion_takes_the_account_clock_only(self):
        self.claim("a@example.com", DEV1)
        out = database.delete_account(email="a@example.com")
        self.assertEqual(out.get("preview_clocks"), 1)
        self.assertEqual(self.rows(), {app_preview.device_key(DEV1)})

    def test_fails_closed_without_a_database(self):
        with mock.patch.object(database, "_READY", False):
            out = self.claim("a@example.com", DEV1)
        self.assertEqual((out["ok"], out["allowed"], out["reason"]), (False, False, "unavailable"))


# ── the passes ───────────────────────────────────────────────────────────────
class Passes(unittest.TestCase):
    def app_pass(self, subj="email:fan@example.com", left=50):
        return gate.preview_pass_app(int(time.time()) + left, app_preview.bind_tag(subj))

    def kind(self, pass_, sess=None):
        h = {"x-preview-pass": pass_}
        if sess:
            h.update(auth(sess))
        return gate.preview_kind(FakeReq(h))

    def test_an_app_pass_is_the_accounts_own(self):
        p = self.app_pass()
        self.assertEqual(self.kind(p, email_session()), "app")
        self.assertEqual(self.kind(p, email_session("other@example.com")), "")
        self.assertEqual(self.kind(p), "")
        self.assertFalse(gate.preview_pass_ok(FakeReq({"x-preview-pass": p, **auth(email_session())})))

    def test_expired_early_or_altered_passes_are_nothing(self):
        sess = email_session()
        self.assertEqual(self.kind(self.app_pass(left=-1), sess), "")
        self.assertEqual(self.kind(self.app_pass(left=gate.PREVIEW_MAX_S + 30), sess), "")
        exp, tag, sig = self.app_pass().split(".")
        self.assertEqual(self.kind(f"{exp}.{tag}.{'0' * len(sig)}", sess), "")
        self.assertEqual(self.kind(f"{int(exp) + 1}.{tag}.{sig}", sess), "")
        self.assertEqual(self.kind("", sess), "")
        self.assertEqual(self.kind("garbage", sess), "")

    def test_the_website_pass_is_unchanged(self):
        p = gate.preview_pass(int(time.time()) + 50)
        self.assertEqual(self.kind(p), "web")
        self.assertTrue(gate.preview_pass_ok(FakeReq({"x-preview-pass": p})))


# ── the middleware ───────────────────────────────────────────────────────────
class Middleware(unittest.TestCase):
    def run_gate(self, path, headers, active=False, authed=True):
        seen = []

        async def call_next(req):
            seen.append(req.url.path)
            return "through"

        with mock.patch.object(gate, "enforce_on", lambda: True), \
             mock.patch.object(gate, "member_active", lambda req: (authed, active)):
            out = asyncio.run(gate.middleware(FakeReq(headers, path=path), call_next))
        return out, seen

    def app_headers(self):
        sess = email_session()
        p = gate.preview_pass_app(int(time.time()) + 50, app_preview.bind_tag("email:fan@example.com"))
        return {"x-preview-pass": p, **auth(sess)}

    def test_an_app_pass_never_reaches_the_picks(self):
        for path in sorted(app_preview.PICKS_PATHS):
            out, seen = self.run_gate(path, self.app_headers())
            self.assertEqual(seen, [], path)
            body = json.loads(out.body)
            self.assertTrue(body["members_only"], path)
            self.assertEqual(out.status_code, 200, path)
            self.assertEqual(body.get("picks", body.get("updates")), [], path)
        rec = json.loads(self.run_gate("/api/results/record", self.app_headers())[0].body)
        self.assertEqual(rec["underdog"]["picks"], [])

    def test_an_app_pass_opens_everything_else(self):
        for path in ("/api/board/live", "/api/nba/board", "/api/prop/calculate", "/api/search"):
            self.assertEqual(self.run_gate(path, self.app_headers()), ("through", [path]))

    def test_the_website_pass_and_members_still_get_the_picks(self):
        web = {"x-preview-pass": gate.preview_pass(int(time.time()) + 50)}
        self.assertEqual(self.run_gate("/api/results/record", web, authed=False)[0], "through")
        self.assertEqual(self.run_gate("/api/results/record", auth(email_session()), active=True)[0],
                         "through")

    def test_no_pass_is_refused_as_before(self):
        out, seen = self.run_gate("/api/results/record", auth(email_session()))
        self.assertEqual((out.status_code, seen), (403, []))
        out, _ = self.run_gate("/api/board/live", {}, authed=False)
        self.assertEqual(out.status_code, 401)


# ── the endpoint ─────────────────────────────────────────────────────────────
try:
    import main as _main
except Exception:  # noqa: BLE001
    _main = None


@unittest.skipIf(_main is None, "main.py did not import here")
class Endpoint(SqliteCase):
    def status(self, headers):
        return asyncio.run(_main.preview_status(FakeReq(headers, path="/api/preview/status")))

    def test_no_session_no_preview(self):
        out = self.status({"x-app-device": DEV1})
        self.assertEqual(out.status_code, 401)
        self.assertEqual(json.loads(out.body)["reason"], "sign_in_required")
        self.assertEqual(self.rows(), set())

    def test_signed_in_gets_a_pass_bound_to_the_account(self):
        sess = email_session()
        out = self.status({"x-app-device": DEV1, **auth(sess)})
        self.assertTrue(out["allowed"])
        self.assertFalse(out["picks"])
        self.assertEqual(gate.preview_kind(FakeReq({"x-preview-pass": out["pass"], **auth(sess)})), "app")
        self.age_everything()
        again = self.status({"x-app-device": DEV1, **auth(sess)})
        self.assertEqual((again["allowed"], again["reason"]), (False, "account_used"))
        other = self.status({"x-app-device": DEV1, **auth(email_session("new@example.com"))})
        self.assertEqual(other["reason"], "device_used")

    def test_app_review_is_never_counted(self):
        with mock.patch.object(discord_auth, "REVIEWER_EMAILS", {"review@example.com"}):
            h = {"x-app-device": DEV1, **auth(email_session("review@example.com"))}
            for _ in range(3):
                out = self.status(h)
                self.assertEqual((out["allowed"], out["remaining_seconds"]), (True, _main.PREVIEW_WINDOW_SECONDS))
        self.assertEqual(self.rows(), set())

    def test_the_website_follows_the_same_rules(self):
        # Operator 2026-11-17: "website should follow same format as well yes".
        sess = email_session()
        web = self.status({"x-web-device": DEV2, **auth(sess)})
        self.assertTrue(web["allowed"])
        self.assertFalse(web["picks"])
        self.assertEqual(gate.preview_kind(FakeReq({"x-preview-pass": web["pass"], **auth(sess)})), "app")
        self.age_everything()
        # The account is one account on both: spent on the website, spent on the phone.
        self.assertEqual(self.status({"x-app-device": DEV1, **auth(sess)})["reason"], "account_used")
        # And the browser is a device: a second account on it is refused.
        other = self.status({"x-web-device": DEV2, **auth(email_session("new@example.com"))})
        self.assertEqual(other["reason"], "device_used")

    def test_a_website_request_without_a_device_id_gets_nothing(self):
        out = self.status({})
        self.assertEqual((out.status_code, json.loads(out.body)["reason"]), (401, "sign_in_required"))
        out = self.status(auth(email_session()))
        self.assertEqual((out.status_code, json.loads(out.body)["reason"]), (400, "device_required"))
        self.assertEqual(self.rows(), set())

    def test_the_switches_bring_back_the_old_clocks(self):
        touched = []

        def fake_touch(key, window, reset_hours=0):
            touched.append(key)
            return {"allowed": True, "remaining": 42}

        with mock.patch.object(database, "preview_touch", fake_touch), \
             mock.patch.object(_main, "_preview_key", lambda req: "old-key"):
            with mock.patch.object(app_preview, "WEB_ON", False):
                web = self.status({})
            with mock.patch.object(app_preview, "ON", False):
                old_app = self.status({"x-app-device": DEV1})
                # The app's switch leaves the website on the new rules.
                self.assertEqual(self.status({}).status_code, 401)
        self.assertEqual(touched, ["old-key", "old-key"])
        for out in (web, old_app):
            self.assertEqual(out["remaining_seconds"], 42)
            self.assertEqual(gate.preview_kind(FakeReq({"x-preview-pass": out["pass"]})), "web")


if __name__ == "__main__":
    unittest.main()
