"""The gateway's signature on a proxied request, checked from its documented contract.

The gateway reverse-proxies ``/apps/file-explorer/api/*`` to this backend and signs
every request it forwards (App Kit ``api-reference.md``, "Proxy Authentication",
"Replay-proof v2 signature")::

    X-KiroCrew-Proxy-Nonce: <nonce: 32 lowercase hex characters, fresh per request>
    X-KiroCrew-Proxy-V2: <ts>:<hex hmac_sha256(secret, signed)>
    signed = "v2:<ts>:<nonce>:<method>:<target>:<hex sha256(body)>"

with the per-app secret it puts in ``KIROCREW_PROXY_SECRET`` when it spawns this
process. ``<target>`` is the request-target exactly as it arrived on the wire, which a
``BaseHTTPRequestHandler`` holds as ``self.path``. The reference says a backend that
does not import ``kiro_crew`` computes this itself; this module does that with the
standard library, so the backend names no Kiro Crew module but the backend SDK.

Without the signature any other local process could open the loopback port and
bypass the gateway's token auth and this app's grant (CWE-306). Each nonce is
accepted once inside its 60-second window, so a copy of a signed request sent again
is refused too. Every malformed, stale, mismatched or replayed header is refused,
and so is every request when the secret is missing.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time

#: The environment variable the gateway puts the per-app secret in.
SECRET_ENV = "KIROCREW_PROXY_SECRET"

V2_HEADER = "X-KiroCrew-Proxy-V2"
NONCE_HEADER = "X-KiroCrew-Proxy-Nonce"

#: How far a signature's timestamp may be from this process's clock, either way.
MAX_SKEW_SECONDS = 60

# A ten-digit epoch second covers every date until 2286; the bound keeps a chosen
# timestamp from reaching ``int()`` as a multi-kilobyte string.
_MAX_TS_DIGITS = 12
_NONCE_LENGTH = 32
_HEX_DIGITS = frozenset("0123456789abcdef")


class ReplayCache:
    """Each accepted nonce, kept until its freshness window closes.

    Hold ONE for the life of the process: a cache built per request remembers
    nothing. When ``max_entries`` live nonces are held it refuses a new one instead of
    evicting one, because an evicted nonce could be replayed.
    """

    def __init__(self, *, max_entries: int = 4096) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        self._max_entries = max_entries
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def accept(self, nonce: str, *, expires_at: float, now: float) -> bool:
        """Record a fresh *nonce*; refuse a replay or a full cache."""
        with self._lock:
            for key in [key for key, expiry in self._seen.items() if expiry < now]:
                del self._seen[key]
            if nonce in self._seen or len(self._seen) >= self._max_entries:
                return False
            self._seen[nonce] = expires_at
            return True


def _is_nonce(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == _NONCE_LENGTH
        and all(char in _HEX_DIGITS for char in value)
    )


def signature(secret: str, ts: str, nonce: str, *, method: str, target: str, body: bytes) -> str:
    """The hex HMAC the gateway sends after ``<ts>:`` in :data:`V2_HEADER`."""
    body_hash = hashlib.sha256(body or b"").hexdigest()
    message = f"v2:{ts}:{nonce}:{method}:{target}:{body_hash}"
    return hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def verify(
    header_value: str,
    nonce: str,
    *,
    method: str,
    target: str,
    body: bytes,
    replay_cache: ReplayCache,
    secret: str | None = None,
    now: float | None = None,
) -> bool:
    """Whether *header_value* and *nonce* are a fresh, first-seen gateway signature.

    ``False`` for a missing secret or cache, a malformed header or nonce, a timestamp
    outside :data:`MAX_SKEW_SECONDS`, a signature mismatch, a nonce already accepted,
    or a full cache. The replay check runs last, so only a request that passed every
    other check takes a cache entry.
    """
    key = os.environ.get(SECRET_ENV, "") if secret is None else secret
    if not key or replay_cache is None or not header_value or not _is_nonce(nonce):
        return False
    ts_str, _, given = header_value.partition(":")
    # ``str.isdigit`` alone admits non-ASCII digits such as "²", which ``int`` rejects.
    if not (ts_str.isascii() and ts_str.isdigit()) or len(ts_str) > _MAX_TS_DIGITS:
        return False
    if not given:
        return False
    ts = int(ts_str)
    clock = time.time() if now is None else now
    if not clock - MAX_SKEW_SECONDS <= ts <= clock + MAX_SKEW_SECONDS:
        return False
    expected = signature(key, ts_str, nonce, method=method, target=target, body=body)
    # Compared as bytes: ``hmac.compare_digest`` raises on a ``str`` holding a non-ASCII
    # character, and the header is chosen by whoever opened the socket, so every
    # possible value must get a verdict rather than an exception.
    # ``surrogatepass`` keeps a lone surrogate comparable instead of raising.
    if not hmac.compare_digest(
        expected.encode("utf-8", "surrogatepass"), given.encode("utf-8", "surrogatepass")
    ):
        return False
    return replay_cache.accept(nonce, expires_at=ts + MAX_SKEW_SECONDS, now=clock)
