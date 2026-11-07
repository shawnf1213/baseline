"""Sign in with Apple (App Review guideline 4.8, 2026-11-07): src/apple_signin.py
and POST /api/auth/apple.

Pins:
  * only an RS256 token signed by a key Apple publishes, issued by Apple to
    this app, unexpired, with a subject, is accepted; a nonce, when sent, must
    match the claim raw or as its SHA-256;
  * each token signs in once;
  * the first address seen for an Apple user is kept — a later token without
    an email, or with another one, lands on the same account;
  * a private relay address is reported as private;
  * with a Sign in with Apple key, the authorization code is exchanged for a
    refresh token (client secret = a valid ES256 JWT) and account deletion
    revokes it; without one, deletion reports no revocation; either way every
    siwa_* entry for the address is forgotten;
  * the endpoint mints an EMAIL session for the address, refuses bad tokens
    with 401 and a token without an email with 400.

    cd backend && python -m unittest tests.test_apple_signin -v

No network: Apple's keys, the token endpoints and the cache are stand-ins.
"""
import base64
import hashlib
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("APP_SESSION_SECRET", "test-session-secret")

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402

from src import apple_signin as siwa  # noqa: E402
from src import database  # noqa: E402

BUNDLE = siwa.BUNDLE_ID


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _int_b64(n: int) -> str:
    return _b64e(n.to_bytes((n.bit_length() + 7) // 8, "big"))


APPLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_pub = APPLE_KEY.public_key().public_numbers()
JWKS = {"k1": {"kty": "RSA", "kid": "k1", "alg": "RS256", "use": "sig",
               "n": _int_b64(_pub.n), "e": _int_b64(_pub.e)}}


def token(claims=None, kid="k1", key=APPLE_KEY, alg="RS256", **over):
    now = int(time.time())
    c = {"iss": siwa.ISSUER, "aud": BUNDLE, "exp": now + 600, "iat": now,
         "sub": "001234.abcdef", "email": "fan@example.com", "email_verified": "true"}
    c.update(claims or {})
    c.update(over)
    c = {k: v for k, v in c.items() if v is not None}
    h = _b64e(json.dumps({"alg": alg, "kid": kid}).encode())
    p = _b64e(json.dumps(c).encode())
    sig = key.sign(f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{_b64e(sig)}"


class FakeCache:
    def __init__(self):
        self.d = {}

    def get(self, key):
        return self.d.get(key)

    def set(self, key, value, ttl_seconds=None):
        self.d[key] = json.loads(json.dumps(value))
        return True

    def delete(self, key):
        self.d.pop(key, None)
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.cache = FakeCache()
        self.patches = [
            mock.patch.object(siwa, "_apple_keys", lambda force=False: JWKS),
            mock.patch.object(database, "cache_get", self.cache.get),
            mock.patch.object(database, "cache_set", self.cache.set),
            mock.patch.object(database, "cache_delete", self.cache.delete),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])


class VerifyToken(Base):
    def test_a_good_token_verifies(self):
        c = siwa.verify_identity_token(token())
        self.assertEqual((c["sub"], c["email"]), ("001234.abcdef", "fan@example.com"))

    def test_audience_list_including_this_app_verifies(self):
        siwa.verify_identity_token(token(aud=["someone.else", BUNDLE]))

    def test_refused(self):
        now = int(time.time())
        cases = {
            "another app": token(aud="com.someone.else"),
            "not Apple": token(iss="https://evil.example.com"),
            "expired": token(exp=now - siwa.LEEWAY_S - 60),
            "future": token(iat=now + siwa.LEEWAY_S + 600),
            "no subject": token(sub=""),
            "no expiry": token(exp=None),
            "unknown kid": token(kid="k9"),
            "other key": token(key=OTHER_KEY),
            "HS256 header": token(alg="HS256"),
            "garbage": "not.a.token",
            "empty": "",
        }
        for why, tok in cases.items():
            with self.subTest(why=why), self.assertRaises(siwa.NotVerified):
                siwa.verify_identity_token(tok)

    def test_expired_within_leeway_still_verifies(self):
        siwa.verify_identity_token(token(exp=int(time.time()) - 30))

    def test_tampered_payload_is_refused(self):
        h, p, s = token().split(".")
        c = json.loads(_b64d(p))
        c["email"] = "victim@example.com"
        with self.assertRaises(siwa.NotVerified):
            siwa.verify_identity_token(f"{h}.{_b64e(json.dumps(c).encode())}.{s}")

    def test_nonce(self):
        raw = "n-0123456789"
        siwa.verify_identity_token(token(nonce=raw), nonce=raw)
        siwa.verify_identity_token(token(nonce=hashlib.sha256(raw.encode()).hexdigest()), nonce=raw)
        for tok in (token(nonce="other"), token()):
            with self.assertRaises(siwa.NotVerified):
                siwa.verify_identity_token(tok, nonce=raw)

    def test_email_of(self):
        self.assertEqual(siwa.email_of({"email": " Fan@Example.com ", "email_verified": True}),
                         "fan@example.com")
        self.assertEqual(siwa.email_of({"email": "fan@example.com"}), "fan@example.com")
        self.assertEqual(siwa.email_of({"email": "fan@example.com", "email_verified": "false"}), "")
        self.assertEqual(siwa.email_of({"email": "nope"}), "")


class SignIn(Base):
    def test_first_sign_in_keeps_the_address(self):
        out = siwa.sign_in(token())
        self.assertEqual(out, {"email": "fan@example.com", "sub": "001234.abcdef",
                               "private": False, "revocable": False})
        self.assertEqual(self.cache.d["siwa_sub:001234.abcdef"], "fan@example.com")
        self.assertEqual(self.cache.d["siwa_email:fan@example.com"], "001234.abcdef")

    def test_a_token_signs_in_once(self):
        t = token()
        siwa.sign_in(t)
        with self.assertRaises(siwa.NotVerified):
            siwa.sign_in(t)

    def test_later_sign_ins_land_on_the_first_address(self):
        siwa.sign_in(token())
        self.assertEqual(siwa.sign_in(token(email=None, iat=int(time.time()) - 1))["email"],
                         "fan@example.com")
        self.assertEqual(siwa.sign_in(token(email="new@example.com", iat=int(time.time()) - 2))["email"],
                         "fan@example.com")

    def test_relay_address_is_private(self):
        out = siwa.sign_in(token(email="x7k2p9q4rt@privaterelay.appleid.com",
                                 is_private_email="true"))
        self.assertTrue(out["private"])

    def test_no_email_anywhere_is_refused(self):
        with self.assertRaises(siwa.NoEmail):
            siwa.sign_in(token(email=None))


EC_KEY = ec.generate_private_key(ec.SECP256R1())
EC_PEM = EC_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode()


class FakeResp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class WithKey(Base):
    def setUp(self):
        super().setUp()
        # As pasted into Railway: one line with literal \n.
        env = {"APPLE_SIWA_KEY_ID": "ABC123DEFG",
               "APPLE_SIWA_PRIVATE_KEY": EC_PEM.replace("\n", "\\n")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.posts = []

    def fake_post(self, answers):
        def post(url, timeout=None, data=None, **kw):
            self.posts.append((url, dict(data or {})))
            return answers[url]
        return post

    def test_client_secret_is_a_valid_es256_jwt(self):
        self.assertTrue(siwa.revocation_configured())
        h, p, s = siwa.client_secret(now=1_800_000_000).split(".")
        self.assertEqual(json.loads(_b64d(h)), {"alg": "ES256", "kid": "ABC123DEFG"})
        self.assertEqual(json.loads(_b64d(p)), {"iss": siwa.TEAM_ID, "iat": 1_800_000_000,
                                                "exp": 1_800_000_300, "aud": siwa.ISSUER,
                                                "sub": BUNDLE})
        raw = _b64d(s)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        EC_KEY.public_key().verify(der, f"{h}.{p}".encode(), ec.ECDSA(hashes.SHA256()))

    def test_sign_in_keeps_a_refresh_token_and_deletion_revokes_it(self):
        post = self.fake_post({siwa.TOKEN_URL: FakeResp(200, {"refresh_token": "rt-1"}),
                               siwa.REVOKE_URL: FakeResp(200)})
        with mock.patch("requests.post", post):
            out = siwa.sign_in(token(), authorization_code="code-1")
            self.assertTrue(out["revocable"])
            self.assertEqual(self.cache.d["siwa_rt:fan@example.com"]["rt"], "rt-1")
            self.assertEqual(siwa.revoke_for_email("Fan@Example.com"), {"revoked": True})
        (u1, d1), (u2, d2) = self.posts
        self.assertEqual((u1, d1["code"], d1["grant_type"], d1["client_id"]),
                         (siwa.TOKEN_URL, "code-1", "authorization_code", BUNDLE))
        self.assertEqual((u2, d2["token"], d2["token_type_hint"]),
                         (siwa.REVOKE_URL, "rt-1", "refresh_token"))
        self.assertFalse([k for k in self.cache.d if not k.startswith("siwa_used:")])

    def test_a_key_piped_from_a_windows_shell_loads(self):
        with mock.patch.dict(os.environ, {"APPLE_SIWA_PRIVATE_KEY": EC_PEM.replace("\n", "\r\n")}):
            self.assertTrue(siwa.revocation_configured())
            siwa.client_secret()

    @unittest.skipIf(_main is None if "_main" in globals() else False, "main.py did not import here")
    def test_config_endpoint_reports_presence_only(self):
        out = _main.auth_apple_config()
        self.assertEqual((out["key_id_set"], out["private_key_set"], out["revocation_ready"],
                          out["key_loads"]), (True, True, True, True))
        self.assertNotIn("BEGIN", json.dumps(out))
        self.assertNotIn("ABC123DEFG", json.dumps(out))
        with mock.patch.dict(os.environ, {"APPLE_SIWA_KEY_ID": "", "APPLE_SIWA_PRIVATE_KEY": ""}):
            out = _main.auth_apple_config()
        self.assertEqual((out["revocation_ready"], "key_loads" in out), (False, False))

    def test_a_failed_exchange_still_signs_in(self):
        with mock.patch("requests.post", self.fake_post({siwa.TOKEN_URL: FakeResp(400, {"error": "invalid_grant"})})):
            out = siwa.sign_in(token(), authorization_code="stale")
        self.assertEqual((out["email"], out["revocable"]), ("fan@example.com", False))


class Revoke(Base):
    def test_nothing_kept_reports_none_and_forgets_the_address(self):
        siwa.sign_in(token())
        self.assertEqual(siwa.revoke_for_email("fan@example.com"), {"revoked": None})
        self.assertFalse([k for k in self.cache.d if not k.startswith("siwa_used:")])

    def test_a_kept_token_without_a_key_reports_false(self):
        self.cache.set("siwa_rt:fan@example.com", {"rt": "rt-9", "sub": "s9"})
        with mock.patch.dict(os.environ, {"APPLE_SIWA_KEY_ID": "", "APPLE_SIWA_PRIVATE_KEY": ""}):
            self.assertEqual(siwa.revoke_for_email("fan@example.com"), {"revoked": False})
        self.assertNotIn("siwa_rt:fan@example.com", self.cache.d)


try:
    import asyncio
    from fastapi import HTTPException
    import main as _main
    from src import discord_auth
except Exception:  # noqa: BLE001
    _main = None


class FakeReq:
    """Just what the two endpoints read: an async json() and headers."""
    def __init__(self, body=None, headers=None):
        self._body, self.headers = body, headers or {}

    async def json(self):
        return self._body


@unittest.skipIf(_main is None, "main.py did not import here")
class Endpoint(Base):
    def apple(self, body):
        return asyncio.run(_main.auth_apple(FakeReq(body)))

    def refused(self, body):
        with self.assertRaises(HTTPException) as cm:
            self.apple(body)
        return cm.exception.status_code

    def test_mints_an_email_session(self):
        body = self.apple({"identity_token": token()})
        self.assertEqual((body["email"], body["private_email"]), ("fan@example.com", False))
        s = discord_auth.read_session(body["session"])
        self.assertEqual((s["sub"], s["k"], s["u"]), ("fan@example.com", "email", "fan"))

    def test_private_relay_is_named_apple_id(self):
        body = self.apple({"identity_token": token(
            email="x7k2p9q4rt@privaterelay.appleid.com", is_private_email=True)})
        self.assertEqual(discord_auth.read_session(body["session"])["u"], "Apple ID")

    def test_refusals(self):
        self.assertEqual(self.refused({}), 400)
        self.assertEqual(self.refused(None), 400)
        self.assertEqual(self.refused({"identity_token": token(aud="x")}), 401)
        self.assertEqual(self.refused({"identity_token": token(email=None)}), 400)

    def test_account_delete_revokes_for_email_sessions_only(self):
        email_sess = discord_auth.make_session("fan@example.com", "fan", kind="email")
        discord_sess = discord_auth.make_session("123456789", "someone", kind="discord")
        seen = []
        with mock.patch.object(database, "delete_account",
                               lambda **kw: {"ok": True, "subscriptions": 0}), \
             mock.patch.object(siwa, "revoke_for_email",
                               lambda e: seen.append(e) or {"revoked": True}):
            r1 = _main.account_delete(FakeReq(headers={"authorization": f"Bearer {email_sess}"}),
                                      {"confirm": "DELETE"})
            r2 = _main.account_delete(FakeReq(headers={"authorization": f"Bearer {discord_sess}"}),
                                      {"confirm": "DELETE"})
        self.assertIs(r1.get("apple_tokens_revoked"), True)
        self.assertNotIn("apple_tokens_revoked", r2)
        self.assertEqual(seen, ["fan@example.com"])


if __name__ == "__main__":
    unittest.main()
