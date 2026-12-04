"""The gateway's v2 proxy signature, checked by ``backend/proxy_signature.py``.

The backend checks the signature from its documented wire contract (App Kit
``api-reference.md``, "Replay-proof v2 signature") instead of importing the
gateway's helper, so this pins every refusal that contract names. When Kiro Crew
is importable (the host contract job in CI), the gateway's own signer is held to
this verifier, so the two cannot drift apart.
"""

from __future__ import annotations

import hmac
import os
import unittest
from hashlib import sha256

from backend import proxy_signature as ps

SECRET = "s3cr3t-for-tests"
NONCE = "0123456789abcdef0123456789abcdef"
NOW = 1_800_000_000.0
TARGET = "/api/read?path=/home/a%20b/c.txt"


def _header(ts: int, nonce: str = NONCE, *, secret: str = SECRET, target: str = TARGET) -> str:
    """The header value, built from the spelled-out signed string, not from the module."""
    msg = f"v2:{ts}:{nonce}:GET:{target}:{sha256(b'').hexdigest()}"
    return f"{ts}:{hmac.new(secret.encode(), msg.encode(), sha256).hexdigest()}"


def _verify(header: str, nonce: str = NONCE, *, cache: ps.ReplayCache | None = None, **kw):
    kw.setdefault("secret", SECRET)
    kw.setdefault("now", NOW)
    return ps.verify(
        header,
        nonce,
        method=kw.pop("method", "GET"),
        target=kw.pop("target", TARGET),
        body=kw.pop("body", b""),
        replay_cache=ps.ReplayCache() if cache is None else cache,
        **kw,
    )


class TestTheSignature(unittest.TestCase):
    def test_a_fresh_signature_is_accepted(self) -> None:
        self.assertTrue(_verify(_header(int(NOW))))

    def test_the_module_signs_the_documented_string(self) -> None:
        ts = str(int(NOW))
        expected = _header(int(NOW)).partition(":")[2]
        self.assertEqual(
            ps.signature(SECRET, ts, NONCE, method="GET", target=TARGET, body=b""), expected
        )

    def test_each_signed_field_is_bound(self) -> None:
        header = _header(int(NOW))
        self.assertFalse(_verify(header, method="POST"))
        self.assertFalse(_verify(header, target="/api/read?path=/etc/passwd"))
        self.assertFalse(_verify(header, body=b"x"))
        self.assertFalse(_verify(header, "f" * 32))
        self.assertFalse(_verify(header, secret="another-secret"))

    def test_the_freshness_window_is_sixty_seconds_either_way(self) -> None:
        for skew in (-60, 60):
            with self.subTest(skew=skew):
                self.assertTrue(_verify(_header(int(NOW) + skew)))
        for skew in (-61, 61):
            with self.subTest(skew=skew):
                self.assertFalse(_verify(_header(int(NOW) + skew)))


class TestMalformedInputIsRefused(unittest.TestCase):
    def test_no_secret_refuses_everything(self) -> None:
        self.assertFalse(_verify(_header(int(NOW)), secret=""))

    def test_the_secret_is_read_from_the_environment(self) -> None:
        header = _header(int(NOW))
        saved = os.environ.get(ps.SECRET_ENV)
        try:
            os.environ[ps.SECRET_ENV] = SECRET
            self.assertTrue(_verify(header, secret=None))
            del os.environ[ps.SECRET_ENV]
            self.assertFalse(_verify(header, secret=None))
        finally:
            if saved is None:
                os.environ.pop(ps.SECRET_ENV, None)
            else:
                os.environ[ps.SECRET_ENV] = saved

    def test_a_malformed_nonce_is_refused(self) -> None:
        for nonce in ("", NONCE.upper(), NONCE[:-1], NONCE + "0", "g" * 32, None):
            with self.subTest(nonce=nonce):
                self.assertFalse(_verify(_header(int(NOW), NONCE), nonce))  # type: ignore[arg-type]

    def test_a_malformed_header_is_refused(self) -> None:
        good = _header(int(NOW))
        for header in ("", "abc", ":" + good.partition(":")[2], good.partition(":")[0] + ":"):
            with self.subTest(header=header):
                self.assertFalse(_verify(header))

    def test_a_timestamp_that_is_not_ascii_digits_is_refused(self) -> None:
        sig = _header(int(NOW)).partition(":")[2]
        for ts in ("１８００００００００", "-1800000000", "1800000000.0", "1" * 13):
            with self.subTest(ts=ts):
                self.assertFalse(_verify(f"{ts}:{sig}"))

    def test_a_non_ascii_signature_gets_a_verdict_not_an_exception(self) -> None:
        ts = int(NOW)
        for sig in ("é" * 64, "\udcff" * 64):
            with self.subTest(sig=ascii(sig[:2])):
                self.assertFalse(_verify(f"{ts}:{sig}"))

    def test_no_cache_refuses(self) -> None:
        self.assertFalse(
            ps.verify(
                _header(int(NOW)),
                NONCE,
                method="GET",
                target=TARGET,
                body=b"",
                replay_cache=None,  # type: ignore[arg-type]
                secret=SECRET,
                now=NOW,
            )
        )


class TestEachNonceIsAcceptedOnce(unittest.TestCase):
    def test_a_replay_is_refused(self) -> None:
        cache = ps.ReplayCache()
        header = _header(int(NOW))
        self.assertTrue(_verify(header, cache=cache))
        self.assertFalse(_verify(header, cache=cache))

    def test_a_refused_request_takes_no_cache_entry(self) -> None:
        cache = ps.ReplayCache()
        self.assertFalse(_verify(_header(int(NOW), secret="wrong"), cache=cache))
        self.assertTrue(_verify(_header(int(NOW)), cache=cache))

    def test_a_full_cache_refuses_rather_than_evicting(self) -> None:
        cache = ps.ReplayCache(max_entries=1)
        other = "f" * 32
        self.assertTrue(_verify(_header(int(NOW)), cache=cache))
        self.assertFalse(_verify(_header(int(NOW), other), other, cache=cache))

    def test_an_entry_leaves_the_cache_once_its_window_closed(self) -> None:
        cache = ps.ReplayCache(max_entries=1)
        other = "f" * 32
        self.assertTrue(_verify(_header(int(NOW)), cache=cache))
        later = NOW + 2 * ps.MAX_SKEW_SECONDS
        self.assertTrue(_verify(_header(int(later), other), other, cache=cache, now=later))

    def test_the_cache_needs_a_positive_size(self) -> None:
        with self.assertRaises(ValueError):
            ps.ReplayCache(max_entries=0)


def _gateway_signer():
    try:
        from kiro_crew.apps.proxy_auth import sign_proxy_request_v2
    except Exception:  # noqa: BLE001 -- no Kiro Crew in this environment
        return None
    return sign_proxy_request_v2


@unittest.skipUnless(
    _gateway_signer() is not None or os.environ.get("FE_REQUIRE_HOST") == "1",
    "Kiro Crew is not importable here; the host contract job runs this",
)
class TestTheGatewaysSignerIsAccepted(unittest.TestCase):
    """The gateway's own signer and this verifier agree, on a target that needs the raw form."""

    def test_a_gateway_signature_verifies_and_only_once(self) -> None:
        sign = _gateway_signer()
        self.assertIsNotNone(sign, "FE_REQUIRE_HOST is set but Kiro Crew is not importable")
        cache = ps.ReplayCache()
        for target in (TARGET, "/api/search?path=%2Fhome&q=caf%C3%A9+x", "/api/health"):
            with self.subTest(target=target):
                nonce = sha256(target.encode()).hexdigest()[:32]
                header = sign(
                    secret=SECRET, ts=int(NOW), nonce=nonce, method="GET", target=target, body=b""
                )
                self.assertTrue(_verify(header, nonce, cache=cache, target=target))
                self.assertFalse(_verify(header, nonce, cache=cache, target=target))


if __name__ == "__main__":
    unittest.main()
