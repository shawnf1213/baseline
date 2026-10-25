"""Tests for the card-first free-trial gate (operator, 2026-10-25).

    cd backend && python -m unittest discover -s tests -v

One test per rule in src/trials.py, then the Stripe flow in src/billing.py
(start -> decide -> accept) against a fake Stripe and an in-memory database,
so nothing here touches the network or Postgres.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import trials  # noqa: E402


class Rules(unittest.TestCase):
    """trials.decide — the order the rules apply in."""

    def d(self, **kw):
        kw.setdefault("ident", "card:fp_new")
        return trials.decide(**kw)

    def test_new_card_gets_the_trial(self):
        self.assertEqual(self.d(), {"decision": "trial", "trial": True, "offer": ""})

    def test_no_fingerprint_no_trial(self):
        out = self.d(ident="")
        self.assertEqual(out["decision"], "no_fingerprint")
        self.assertFalse(out["trial"])

    def test_returning_card_gets_the_5_dollar_offer(self):
        out = self.d(identity_seen=True)
        self.assertEqual((out["decision"], out["offer"], out["trial"]),
                         ("returning", trials.RETURNING_OFFER, False))

    def test_returning_card_wins_over_every_other_rule(self):
        out = self.d(identity_seen=True, discord_used=True, funding="prepaid", prior_signup=True)
        self.assertEqual(out["decision"], "returning")

    def test_one_trial_per_discord_account(self):
        self.assertEqual(self.d(discord_used=True)["decision"], "discord_used")

    def test_prepaid_card_no_trial(self):
        self.assertEqual(self.d(funding="prepaid")["decision"], "prepaid")
        self.assertEqual(self.d(funding="PREPAID")["decision"], "prepaid")

    def test_credit_and_debit_are_fine(self):
        for f in ("credit", "debit", "unknown", ""):
            self.assertEqual(self.d(funding=f)["decision"], "trial", f)

    def test_old_email_ip_device_signals_still_apply(self):
        self.assertEqual(self.d(prior_signup=True)["decision"], "prior_signup")

    def test_discord_used_before_prepaid(self):
        self.assertEqual(self.d(discord_used=True, funding="prepaid")["decision"], "discord_used")


class Identity(unittest.TestCase):
    """trials.payment_identity — what counts as the same card."""

    def test_card(self):
        out = trials.payment_identity({"type": "card", "card": {
            "fingerprint": "Xy12", "funding": "debit", "wallet": {"type": "apple_pay"}}})
        self.assertEqual(out, {"ident": "card:Xy12", "type": "card", "funding": "debit",
                               "wallet": "apple_pay"})

    def test_card_without_fingerprint(self):
        out = trials.payment_identity({"type": "card", "card": {"funding": "credit"}})
        self.assertEqual(out["ident"], "")

    def test_cash_app_uses_the_buyer_id(self):
        out = trials.payment_identity({"type": "cashapp", "cashapp": {"buyer_id": "B9"}})
        self.assertEqual((out["ident"], out["wallet"]), ("cashapp:B9", "cashapp"))

    def test_other_methods_have_no_identity(self):
        for pm in ({"type": "link", "link": {"email": "a@b.c"}}, {"type": "us_bank_account"}, {}, None):
            self.assertEqual(trials.payment_identity(pm)["ident"], "", pm)


class DiscordSignIn(unittest.TestCase):
    """trials.oauth_discord_id — only Discord's own sign-in counts."""

    def test_oauth_session_with_username(self):
        self.assertEqual(trials.oauth_discord_id({"sub": "42", "u": "sam", "k": "discord"}), "42")

    def test_oauth_marker(self):
        self.assertEqual(trials.oauth_discord_id({"sub": "42", "u": "", "o": 1}), "42")

    def test_checkout_claim_session_does_not_count(self):
        self.assertEqual(trials.oauth_discord_id({"sub": "42", "u": "", "k": "discord"}), "")

    def test_email_session_does_not_count(self):
        self.assertEqual(trials.oauth_discord_id({"sub": "a@b.c", "u": "a", "k": "email"}), "")

    def test_state_and_garbage(self):
        for s in ({"sub": "state", "u": "x"}, {}, None, "token"):
            self.assertEqual(trials.oauth_discord_id(s), "", s)


class Source(unittest.TestCase):
    """trials.clean_source / source_label / source_json."""

    def test_only_known_keys_clipped(self):
        out = trials.clean_source({"utm_source": "x", "evil": "y", "utm_campaign": "a" * 500})
        self.assertEqual(set(out), {"utm_source", "utm_campaign"})
        self.assertEqual(len(out["utm_campaign"]), 120)

    def test_labels(self):
        cases = [({"utm_source": "X"}, "x"), ({"ref": "Whop"}, "whop"),
                 ({"referrer": "https://t.co/abc"}, "x"),
                 ({"referrer": "https://discord.com/channels/1/2"}, "discord"),
                 ({"referrer": "whop.com"}, "whop"),
                 ({"referrer": "https://www.google.com/"}, "search"),
                 ({"referrer": "https://example.org"}, "referral"),
                 ({}, "direct"), (None, "direct")]
        for src, want in cases:
            self.assertEqual(trials.source_label(src), want, src)

    def test_json_fits_stripe_metadata_and_parses(self):
        import json
        s = trials.source_json({k: "v" * 200 for k in trials.SOURCE_KEYS})
        self.assertLessEqual(len(s), 500)
        self.assertIsInstance(json.loads(s), dict)


# ── The Stripe flow ──────────────────────────────────────────────────────────
class _NS:
    pass


class FakeStripe:
    """Just enough of the stripe module for src/billing's trial functions."""

    def __init__(self):
        self.calls, self.sessions, self.by_key = [], {}, {}
        self.pm = {"id": "pm_1", "type": "card", "customer": "cus_1",
                   "card": {"fingerprint": "fp_new", "funding": "debit", "wallet": None}}
        self.next_status = "active"
        self.checkout = _NS()
        self.checkout.Session = _NS()
        self.checkout.Session.create = self._session_create
        self.checkout.Session.retrieve = self._session_retrieve
        self.Customer = _NS()
        self.Customer.modify = lambda *a, **k: self.calls.append(("Customer.modify", a, k))
        self.PaymentMethod = _NS()
        self.PaymentMethod.retrieve = lambda pm_id: dict(self.pm)
        self.PaymentMethod.attach = lambda *a, **k: self.calls.append(("PaymentMethod.attach", a, k))
        self.Subscription = _NS()
        self.Subscription.create = self._sub_create
        self.Coupon = _NS()
        self.Coupon.retrieve = lambda cid: {"id": cid}
        self.Coupon.create = lambda **k: {"id": k["id"]}
        self.Invoice = _NS()
        self.Invoice.retrieve = lambda iid: {"id": iid, "hosted_invoice_url": "https://pay/" + iid}

    def _session_create(self, **k):
        self.calls.append(("Session.create", (), k))
        sid = f"cs_{len(self.sessions) + 1}"
        self.sessions[sid] = {"id": sid, "url": f"https://checkout/{sid}", "mode": k["mode"],
                              "status": "complete", "metadata": k.get("metadata") or {},
                              "customer": "cus_1", "customer_details": {"email": "new@x.com"}}
        return self.sessions[sid]

    def _session_retrieve(self, sid, expand=None):
        s = dict(self.sessions[sid])
        s["setup_intent"] = {"id": "seti_1", "payment_method": dict(self.pm)}
        return s

    def _sub_create(self, **k):
        key = k.pop("idempotency_key", None)
        self.calls.append(("Subscription.create", (), dict(k, idempotency_key=key)))
        if key in self.by_key:
            return self.by_key[key]
        status = "trialing" if k.get("trial_period_days") else self.next_status
        sub = {"id": f"sub_{len(self.by_key) + 1}", "status": status,
               "latest_invoice": {"id": "in_1", "amount_paid": 0 if status != "active" else 500,
                                  "hosted_invoice_url": "https://pay/in_1"},
               "items": {"data": [{"current_period_end": 2000000000}]}}
        self.by_key[key] = sub
        return sub

    def creates(self):
        return [c[2] for c in self.calls if c[0] == "Subscription.create"]


class FakeDB:
    """The database functions billing calls, in memory."""

    def __init__(self):
        self.decisions, self.subs, self.idents = {}, {}, {}
        self.seen, self.discord_used, self.prior = set(), set(), False

    def patches(self):
        from src import database as d
        return [mock.patch.object(d, name, getattr(self, name)) for name in (
            "identity_seen", "discord_had_subscription", "trial_decision_get",
            "trial_decision_put", "trial_decision_taken", "upsert_subscription",
            "set_signup_ip", "set_signup_device", "identity_record", "prior_trial")]

    def identity_seen(self, ident):
        return ident in self.seen

    def discord_had_subscription(self, did):
        return did in self.discord_used

    def trial_decision_get(self, sid):
        return dict(self.decisions.get(sid) or {})

    def trial_decision_put(self, rec):
        if rec["setup_session_id"] in self.decisions:
            return (dict(self.decisions[rec["setup_session_id"]]), False)
        self.decisions[rec["setup_session_id"]] = dict(rec, taken="", stripe_sub_id="")
        return (dict(self.decisions[rec["setup_session_id"]]), True)

    def trial_decision_taken(self, sid, taken, sub_id):
        self.decisions[sid].update(taken=taken, stripe_sub_id=sub_id)
        return True

    def upsert_subscription(self, rec):
        self.subs[rec["stripe_sub_id"]] = rec
        return {"stripe_sub_id": rec["stripe_sub_id"]}

    def set_signup_ip(self, *a):
        return True

    def set_signup_device(self, *a):
        return True

    def identity_record(self, ident, sub_id="", **kw):
        self.idents.setdefault(ident, []).append((sub_id, kw))
        return True

    def prior_trial(self, email="", ip="", device=""):
        return {"used": self.prior, "matched": [{"on": ["ip"]}] if self.prior else [], "count": 0}


class Flow(unittest.TestCase):

    def setUp(self):
        from src import billing
        self.b, self.s, self.db = billing, FakeStripe(), FakeDB()
        self.p = [mock.patch.object(billing, "_stripe", self.s),
                  mock.patch.object(billing, "_LIB_OK", True),
                  mock.patch.object(billing, "STRIPE_SECRET_KEY", "sk_test_x"),
                  mock.patch.object(billing, "PRICE_WEEKLY", "price_w"),
                  mock.patch.object(billing, "PRICE_MONTHLY", "price_m"),
                  mock.patch.object(billing, "PLANS", {"weekly": "price_w", "monthly": "price_m"}),
                  mock.patch.object(billing, "TRIALS_ENABLED", True)] + self.db.patches()
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()

    def start(self, did="111"):
        out = self.b.start_trial(did, signup_ip="1.2.3.4", device="dev", source={"utm_source": "x"})
        return out.get("setup_session_id")

    def test_trial_needs_a_discord_sign_in(self):
        self.assertEqual(self.b.start_trial(""), {"blocked": "no_discord"})
        self.assertFalse(self.s.calls)

    def test_start_saves_the_card_and_charges_nothing(self):
        self.start()
        k = self.s.calls[0][2]
        self.assertEqual((k["mode"], k["currency"], k["customer_creation"]),
                         ("setup", "usd", "always"))
        self.assertEqual(k["metadata"]["flow"], "trial")
        self.assertEqual(k["metadata"]["discord_id"], "111")
        self.assertEqual(k["metadata"]["source"], "x")
        self.assertIn("trial_setup={CHECKOUT_SESSION_ID}", k["success_url"])

    def test_new_card_starts_a_3_day_trial(self):
        sid = self.start()
        out = self.b.decide_trial(sid, "111")
        self.assertEqual((out["decision"], out["taken"]), ("trial", "trial"))
        (c,) = self.s.creates()
        self.assertEqual(c["trial_period_days"], 3)
        self.assertEqual(c["items"], [{"price": "price_w"}])
        self.assertEqual(c["default_payment_method"], "pm_1")
        self.assertEqual(c["idempotency_key"], f"trial:{sid}")
        self.assertNotIn("discounts", c)
        self.assertIn("card:fp_new", self.db.idents)

    def test_a_second_tap_starts_nothing_new(self):
        sid = self.start()
        self.b.decide_trial(sid, "111")
        out = self.b.decide_trial(sid, "111")
        self.assertEqual(out["decision"], "trial")
        self.assertEqual(len(self.s.creates()), 1)

    def test_returning_card_is_offered_5_dollars_not_a_trial(self):
        self.db.seen.add("card:fp_new")
        sid = self.start()
        out = self.b.decide_trial(sid, "111")
        self.assertEqual((out["decision"], out["offer"]), ("returning", "returning5"))
        self.assertEqual(self.s.creates(), [])

    def test_returning_card_takes_the_5_dollar_week(self):
        self.db.seen.add("card:fp_new")
        sid = self.start()
        self.b.decide_trial(sid, "111")
        out = self.b.accept_offer(sid, "111", "weekly")
        (c,) = self.s.creates()
        self.assertEqual(c["discounts"], [{"coupon": trials.RETURNING_COUPON_ID}])
        self.assertNotIn("trial_period_days", c)
        self.assertEqual(c["items"], [{"price": "price_w"}])
        self.assertEqual(out["taken"], "weekly_returning5")
        self.assertEqual(self.db.decisions[sid]["taken"], "weekly_returning5")

    def test_returning_card_can_go_straight_to_monthly(self):
        self.db.seen.add("card:fp_new")
        sid = self.start()
        self.b.decide_trial(sid, "111")
        out = self.b.accept_offer(sid, "111", "monthly")
        (c,) = self.s.creates()
        self.assertEqual(c["items"], [{"price": "price_m"}])
        self.assertNotIn("discounts", c)
        self.assertEqual(out["taken"], "monthly")

    def test_prepaid_card_subscribes_at_full_price(self):
        self.s.pm["card"]["funding"] = "prepaid"
        sid = self.start()
        self.assertEqual(self.b.decide_trial(sid, "111")["decision"], "prepaid")
        self.b.accept_offer(sid, "111", "weekly")
        (c,) = self.s.creates()
        self.assertNotIn("discounts", c)
        self.assertNotIn("trial_period_days", c)

    def test_no_fingerprint_no_trial(self):
        self.s.pm = {"id": "pm_1", "type": "link", "customer": "cus_1", "link": {}}
        sid = self.start()
        self.assertEqual(self.b.decide_trial(sid, "111")["decision"], "no_fingerprint")
        self.assertEqual(self.s.creates(), [])

    def test_discord_account_used_before(self):
        self.db.discord_used.add("111")
        sid = self.start()
        self.assertEqual(self.b.decide_trial(sid, "111")["decision"], "discord_used")
        self.assertEqual(self.s.creates(), [])

    def test_old_signals_block_the_trial(self):
        self.db.prior = True
        sid = self.start()
        self.assertEqual(self.b.decide_trial(sid, "111")["decision"], "prior_signup")

    def test_someone_elses_checkout_is_refused(self):
        sid = self.start("111")
        self.assertIn("error", self.b.decide_trial(sid, "222"))
        self.b.decide_trial(sid, "111")
        self.assertIn("error", self.b.accept_offer(sid, "222", "weekly"))

    def test_no_paid_plan_on_top_of_a_started_trial(self):
        sid = self.start()
        self.b.decide_trial(sid, "111")
        self.assertIn("error", self.b.accept_offer(sid, "111", "weekly"))
        self.assertEqual(len(self.s.creates()), 1)

    def test_declined_card_gets_the_pay_page(self):
        self.db.seen.add("card:fp_new")
        self.s.next_status = "incomplete"
        sid = self.start()
        self.b.decide_trial(sid, "111")
        out = self.b.accept_offer(sid, "111", "weekly")
        self.assertEqual(out["status"], "incomplete")
        self.assertTrue(out["pay_url"].startswith("https://pay/"))

    def test_trials_switched_off(self):
        with mock.patch.object(self.b, "TRIALS_ENABLED", False):
            self.assertEqual(self.b.start_trial("111"), {"blocked": "trials_disabled"})


if __name__ == "__main__":
    unittest.main()
