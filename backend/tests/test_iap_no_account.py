"""Subscribing in the iPhone app with NO ACCOUNT (App Review 2026-11-30,
guideline 5.1.1(v): "revise the app to not require users to register before
purchasing In-App Purchase products that are not account based";
FREEZE_LOG 121).

Pins:
  * apple_iap.claim: Apple-signed transactions are recorded with no member
    link and the purchase that grants access is named; an ended purchase is
    "ended", nothing verified is "not_verified"; a row already linked to an
    account keeps its link; of two purchases the active one is named;
  * discord_auth.access_for_purchase / access_for_session: the purchase's row
    is the whole membership, flagged guest, never the owner;
  * the gate lets an active purchase sign-in through and stops an ended one;
  * POST /api/iap/apple/claim: a session of kind "iap" and /api/auth/me's
    answer for it; no session when nothing is active; 429 past the limit;
  * signing in later links the purchase to the account (/api/iap/apple/verify
    under an email session), so the website and Discord see the membership;
  * account deletion for a purchase sign-in drops its push devices, keeps
    Apple's billing row and says the App Store subscription is not cancelled;
  * the billing portal sends a purchase sign-in to the App Store;
  * P/L and the preview key a purchase sign-in as "iap:<id>".

    cd backend && python -m unittest tests.test_iap_no_account -v

No network, no Postgres: the signature check is stubbed (verify_jws), the
database is in-memory SQLite.
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("APP_SESSION_SECRET", "test-session-secret")

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from src import app_preview, apple_iap, database, discord_auth, gate, pl  # noqa: E402

try:
    from fastapi import HTTPException
    import main as _main
except Exception:  # noqa: BLE001
    _main = None

NOW = datetime.now(timezone.utc)


def ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def tx(otx="2000000111", product="com.baselineev.app.weekly", ends_in_h=72, env="Production", **kw):
    """A decoded StoreKit 2 transaction, as verify_jws returns it."""
    t = {"bundleId": apple_iap.BUNDLE_ID, "productId": product, "originalTransactionId": otx,
         "transactionId": otx + "9", "purchaseDate": ms(NOW - timedelta(hours=1)),
         "expiresDate": ms(NOW + timedelta(hours=ends_in_h)), "environment": env,
         "price": 9990, "offerType": None}
    t.update(kw)
    return t


class FakeReq:
    def __init__(self, headers=None, ip="203.0.113.7"):
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.headers.setdefault("x-forwarded-for", ip)
        self.client = None
        self.method = "POST"
        self.url = type("U", (), {"path": "/api/iap/apple/claim"})()


def bearer(sess):
    return {"authorization": f"Bearer {sess}"}


class Sqlite(unittest.TestCase):
    """In-memory SQLite with every table; verify_jws reads a dict of fakes."""

    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
        database.Base.metadata.create_all(engine)
        self.signed = {}
        self._p = [mock.patch.object(database, "_engine", engine),
                   mock.patch.object(database, "_Session",
                                     sessionmaker(bind=engine, expire_on_commit=False)),
                   mock.patch.object(database, "_READY", True),
                   mock.patch.object(apple_iap, "verify_jws", self._verify)]
        for p in self._p:
            p.start()
        gate._members.clear()
        if _main is not None:
            _main._CLAIM_HITS.clear()

    def tearDown(self):
        for p in reversed(self._p):
            p.stop()

    def _verify(self, jws):
        if jws not in self.signed:
            raise apple_iap.NotVerified("bad signature")
        return dict(self.signed[jws])

    def sign(self, name, t):
        self.signed[name] = t
        return name


class Claim(Sqlite):
    def test_records_with_no_link_and_names_the_purchase(self):
        res = apple_iap.claim([self.sign("a", tx("111"))])
        self.assertEqual((res["ok"], res["otx"], res["recorded"]), (True, "111", 1))
        row = database.subscription_by_sub_id("apple:111")
        self.assertEqual((row["discord_id"], row["app_email"], row["plan"]), ("", "", "weekly"))

    def test_ended_and_not_verified(self):
        res = apple_iap.claim([self.sign("old", tx("222", ends_in_h=-5))])
        self.assertEqual((res["ok"], res["reason"], res["otx"]), (False, "ended", ""))
        res = apple_iap.claim(["forged"])
        self.assertEqual((res["ok"], res["reason"]), (False, "not_verified"))
        self.assertEqual(apple_iap.claim([])["reason"], "not_verified")

    def test_a_linked_row_keeps_its_account(self):
        database.upsert_subscription({"stripe_customer_id": "apple", "stripe_sub_id": "apple:333",
                                      "status": "active", "plan": "monthly", "app_email": "fan@example.com",
                                      "current_period_end": NOW + timedelta(days=20)})
        res = apple_iap.claim([self.sign("m", tx("333", product="com.baselineev.app.monthly", ends_in_h=480))])
        self.assertTrue(res["ok"])
        self.assertEqual(database.subscription_by_sub_id("apple:333")["app_email"], "fan@example.com")

    def test_the_active_purchase_is_named(self):
        res = apple_iap.claim([self.sign("x", tx("444", ends_in_h=-48)), self.sign("y", tx("555"))])
        self.assertEqual(res["otx"], "555")


class Access(Sqlite):
    def test_purchase_access_is_the_row(self):
        apple_iap.claim([self.sign("a", tx("111"))])
        acc = discord_auth.access_for_purchase("111")
        self.assertTrue(acc["active"])
        self.assertEqual((acc["guest"], acc["owner"], acc["source"], acc["reason"]),
                         (True, False, "apple", "apple_subscription"))
        self.assertFalse(discord_auth.access_for_purchase("999")["active"])
        self.assertFalse(discord_auth.access_for_purchase("")["active"])

    def test_session_dispatch(self):
        apple_iap.claim([self.sign("a", tx("111"))])
        self.assertTrue(discord_auth.access_for_session({"sub": "111", "k": "iap"})["active"])
        with mock.patch.object(discord_auth, "access_for_email", lambda e: {"active": "email:" + e}), \
             mock.patch.object(discord_auth, "access_for", lambda d, u="": {"active": "discord:" + d}):
            self.assertEqual(discord_auth.access_for_session({"sub": "a@b.c", "k": "email"})["active"], "email:a@b.c")
            self.assertEqual(discord_auth.access_for_session({"sub": "42"})["active"], "discord:42")

    def test_the_gate(self):
        apple_iap.claim([self.sign("a", tx("111")), self.sign("b", tx("222", ends_in_h=-5))])
        live = discord_auth.make_session("111", "", kind="iap")
        ended = discord_auth.make_session("222", "", kind="iap")
        self.assertEqual(gate.member_active(FakeReq(bearer(live))), (True, True))
        self.assertEqual(gate.member_active(FakeReq(bearer(ended))), (True, False))

    def test_keys(self):
        sess = discord_auth.make_session("111", "", kind="iap")
        self.assertEqual(pl.user_key(FakeReq(bearer(sess))), "iap:111")
        self.assertEqual(app_preview.subject({"sub": "111", "k": "iap"}), "iap:111")


@unittest.skipIf(_main is None, "main.py did not import here")
class Endpoints(Sqlite):
    def claim(self, body, ip="203.0.113.7"):
        return asyncio.run(_main.iap_apple_claim(FakeReq(ip=ip), body))

    def test_claim_signs_in_as_the_purchase(self):
        out = self.claim({"transactions": [self.sign("a", tx("111"))]})
        s = discord_auth.read_session(out["session"])
        self.assertEqual((s["sub"], s["k"]), ("111", "iap"))
        self.assertTrue(out["me"]["active"] and out["me"]["guest"] and out["me"]["authenticated"])
        self.assertNotIn("otx", out["verified"])
        me = _main.auth_me(FakeReq(bearer(out["session"])))
        self.assertTrue(me["active"] and me["guest"])
        self.assertEqual(me["features"], ["revamp"])

    def test_nothing_active_no_session(self):
        out = self.claim({"transactions": [self.sign("old", tx("222", ends_in_h=-5))]})
        self.assertIsNone(out["session"])
        self.assertEqual(out["me"], {"authenticated": False, "active": False, "reason": "ended"})
        self.assertEqual(self.claim({"transactions": "forged"})["me"]["reason"], "not_verified")

    def test_rate_limited(self):
        for _ in range(_main.CLAIM_LIMIT):
            self.claim({"transactions": []}, ip="198.51.100.9")
        with self.assertRaises(HTTPException) as cm:
            self.claim({"transactions": []}, ip="198.51.100.9")
        self.assertEqual(cm.exception.status_code, 429)
        self.claim({"transactions": []}, ip="198.51.100.10")   # another address is fine

    def test_signing_in_later_links_the_purchase(self):
        self.claim({"transactions": [self.sign("a", tx("111"))]})
        self.assertFalse(discord_auth.access_for_email("fan@example.com")["active"])
        email_sess = discord_auth.make_session("fan@example.com", "fan", kind="email")
        out = asyncio.run(_main.iap_apple_verify(FakeReq(bearer(email_sess)), {"transactions": ["a"]}))
        self.assertTrue(out["me"]["active"])
        self.assertTrue(discord_auth.access_for_email("fan@example.com")["active"])
        self.assertEqual(database.subscription_by_sub_id("apple:111")["app_email"], "fan@example.com")

    def test_verify_under_a_purchase_session(self):
        sess = self.claim({"transactions": [self.sign("a", tx("111"))]})["session"]
        out = asyncio.run(_main.iap_apple_verify(FakeReq(bearer(sess)), {"transactions": ["a"]}))
        self.assertTrue(out["me"]["active"] and out["me"]["guest"])

    def test_delete_keeps_the_billing_row(self):
        sess = self.claim({"transactions": [self.sign("a", tx("111"))]})["session"]
        database.push_upsert("ExponentPushToken[abc]", "111", "iap", "ios", {})
        out = _main.account_delete(FakeReq(bearer(sess)), {"confirm": "DELETE"})
        self.assertTrue(out["ok"] and out["billing_still_active"])
        self.assertIn("App Store", out["note"])
        self.assertEqual(database.push_count(), 0)
        self.assertEqual(database.subscription_by_sub_id("apple:111")["status"], "active")

    def test_portal_points_at_the_app_store(self):
        sess = self.claim({"transactions": [self.sign("a", tx("111"))]})["session"]
        out = asyncio.run(_main.billing_portal(FakeReq(bearer(sess))))
        self.assertTrue(out["apple"])
        self.assertIn("apps.apple.com", out["url"])


if __name__ == "__main__":
    unittest.main()
