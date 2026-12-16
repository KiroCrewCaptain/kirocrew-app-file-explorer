"""Every place this backend reaches into Kiro Crew, in one module.

The gateway spawns ``backend/server.py`` under its own interpreter (this app has no
``requirements.txt``, so no app venv is made), so Kiro Crew's public backend SDK,
``kiro_crew.apps.backend_sdk`` (App Kit ``api-reference.md``, "Backend SDK"), is
importable here. It is the one Kiro Crew module this app names, looked up by that
name below, and every name taken from it was published by App Kit level
:data:`REQUIRED_SDK_LEVEL` at the latest. Each SDK name delegates to the control the
gateway itself enforces, so these stay the gateway's own and move with it:

- ``is_sensitive_path``: the credential fence, on every resolved path;
- ``read_bytes_nofollow`` and ``read_prefix_nofollow`` (level 46), with
  ``FileTooLargeError``: the link-safe, descriptor-checked whole-file and prefix
  reads. Both refuse a hardlinked file, so a hardlink to a file outside the folder a
  person browses reads as access denied;
- ``run_sandboxed`` with ``SandboxUnavailableError``: the OS sandbox, the scrubbed
  environment and the cgroup ceiling around the ``git`` and ``rg`` children;
- ``git_hook_disable_args`` (level 17) with ``GitHookScanError``: the ``-c`` entries that
  turn off the hooks a repository names in its own config, which ``core.hooksPath``
  does not reach;
- ``checkout_filter_reason`` (level 22): the gateway's check for a content filter
  driver the repository's own config names, which ``git status`` would run;
- ``vetted_executable`` (level 46): the provenance check the gateway's own file
  search runs on the ``rg`` it finds on ``PATH``;
- ``audit_log``: the security event log, attributed to this app.

The proxy signature is checked by this app's own ``backend/proxy_signature.py`` from
the documented wire contract, so no other Kiro Crew module is reached.

A host whose SDK is missing, or older than :data:`REQUIRED_SDK_LEVEL`, counts as
providing none of these names, because a name an older host spells the same way may
not be the control this backend was written against. Each name then has a stand-in
that refuses, never one that widens: every path is sensitive, every read is refused,
``git`` is not run (``/git-status`` answers its typed 503), no ``rg`` is run (search
uses the in-process engine) and the audit line goes to this process's own log.
:data:`HOST_GAPS` names what is missing and ``/health`` reports it, so the operator
sees why.

Nothing else in ``backend/`` names ``kiro_crew`` (``tests/test_no_host_imports.py``).
"""

from __future__ import annotations

import importlib
import logging
import threading
from typing import Any

#: The one Kiro Crew module this backend reaches.
SDK = "kiro_crew.apps.backend_sdk"

#: The App Kit seam level that publishes every SDK name this backend uses: level 46
#: added ``read_prefix_nofollow`` and ``vetted_executable``.
REQUIRED_SDK_LEVEL = 46

#: The first stable Kiro Crew release at :data:`REQUIRED_SDK_LEVEL` or above (0.14.x ships
#: level 20, 0.15.0 level 59). ``app.json``'s ``minKiroCrewVersion`` names it, so a
#: registry install or update on an older Kiro Crew is refused.
MIN_KIRO_CREW_RELEASE = "0.15.0"

#: Every SDK name this backend uses.
SDK_NAMES: tuple[str, ...] = (
    "FileTooLargeError",
    "GitHookScanError",
    "SandboxUnavailableError",
    "audit_log",
    "checkout_filter_reason",
    "git_hook_disable_args",
    "is_sensitive_path",
    "read_bytes_nofollow",
    "read_prefix_nofollow",
    "run_sandboxed",
    "vetted_executable",
)

#: The sandbox tier of every child this backend runs: ``standard``, the gateway's
#: default, which hides the credential homes.
SANDBOX_MODE = "standard"

#: What this process could not take from the host. Empty on a current Kiro Crew.
HOST_GAPS: list[str] = []

logger = logging.getLogger("file-explorer")


def host_too_old_message() -> str:
    """Why every path is refused while :data:`REFUSES_EVERY_PATH` holds."""
    return (
        f"Files needs Kiro Crew {MIN_KIRO_CREW_RELEASE} or later (App Kit level "
        f"{REQUIRED_SDK_LEVEL}); this Kiro Crew does not provide "
        f"{', '.join(HOST_GAPS)}, so every path is refused. Update Kiro Crew, then "
        "restart its gateway."
    )


def _load_sdk() -> Any | None:
    """The backend SDK module, or ``None`` when it is absent or older than required."""
    try:
        module = importlib.import_module(SDK)
    except Exception:  # noqa: BLE001 -- any import failure means "not provided"
        HOST_GAPS.append(SDK)
        return None
    level = getattr(module, "SDK_LEVEL", None)
    if not isinstance(level, int) or isinstance(level, bool) or level < REQUIRED_SDK_LEVEL:
        HOST_GAPS.append(f"{SDK} at App Kit level {REQUIRED_SDK_LEVEL} (it has {level!r})")
        return None
    return module


_SDK_MODULE = _load_sdk()


def _bind(name: str) -> Any | None:
    """*name* from the SDK, or ``None`` (recorded in :data:`HOST_GAPS`) when absent."""
    if _SDK_MODULE is None:
        return None
    try:
        # The package binds each name on first access, importing its submodule.
        value = getattr(_SDK_MODULE, name)
    except Exception:  # noqa: BLE001 -- a name whose binding fails is not provided
        value = None
    if value is None:
        HOST_GAPS.append(f"{SDK}.{name}")
    return value


class _LocalSandboxUnavailable(RuntimeError):
    """Stands in for the host's ``SandboxUnavailableError`` when it is absent.

    Same constructor and fields as the host's, so the 503 the git-status route
    answers has one shape whichever class raised it.
    """

    def __init__(
        self,
        message: str = "the host sandbox is not available to this app",
        kind: str = "host_seam_missing",
        detail: str = f"{SDK} at App Kit level {REQUIRED_SDK_LEVEL} is not available",
        remedy: str = "",
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.detail = detail
        self.remedy = remedy


class _LocalFileTooLarge(Exception):
    """Stands in for the host's whole-file read cap error when it is absent."""


class _LocalGitHookScanError(RuntimeError):
    """Stands in for the host's ``GitHookScanError`` when it is absent.

    Never raised: without the host :func:`git_hook_disable_args` raises
    ``SandboxUnavailableError`` instead.
    """


FileTooLargeError: type[Exception] = _bind("FileTooLargeError") or _LocalFileTooLarge
GitHookScanError: type[Exception] = _bind("GitHookScanError") or _LocalGitHookScanError
SandboxUnavailableError: type[Exception] = (
    _bind("SandboxUnavailableError") or _LocalSandboxUnavailable
)

_sdk_is_sensitive_path = _bind("is_sensitive_path")
_sdk_read_bytes_nofollow = _bind("read_bytes_nofollow")
_sdk_read_prefix_nofollow = _bind("read_prefix_nofollow")
_sdk_run_sandboxed = _bind("run_sandboxed")
_sdk_vetted_executable = _bind("vetted_executable")
_sdk_audit_log = _bind("audit_log")
_sdk_git_hook_disable_args = _bind("git_hook_disable_args")
_sdk_checkout_filter_reason = _bind("checkout_filter_reason")

#: The credential fence is the stand-in, which refuses every path: the case the
#: refusal text names (:func:`host_too_old_message`).
REFUSES_EVERY_PATH = _sdk_is_sensitive_path is None


def is_sensitive_path(path: str) -> bool:
    """Whether the gateway refuses *path*; ``True`` without the host or when unsure."""
    if _sdk_is_sensitive_path is None:
        return True
    try:
        return bool(_sdk_is_sensitive_path(path))
    except Exception:  # noqa: BLE001 -- a check that could not complete refuses
        return True


def read_bytes_nofollow(path: str) -> bytes | None:
    """The whole file, or ``None`` when the gateway's read gate refuses it.

    Raises :data:`FileTooLargeError` past the gateway's whole-file cap.
    """
    if _sdk_read_bytes_nofollow is None:
        return None
    return _sdk_read_bytes_nofollow(path)


def read_prefix_nofollow(path: str, n: int) -> bytes | None:
    """At most the first *n* bytes, or ``None`` when the gateway's read gate refuses it.

    A file longer than *n* is cut there instead of raising, so pass ``cap + 1`` to
    learn whether it was cut.
    """
    if _sdk_read_prefix_nofollow is None:
        return None
    return _sdk_read_prefix_nofollow(path, n)


def run_sandboxed(argv: list[str], **run_kwargs: Any) -> Any:
    """Run *argv* to completion in the gateway's sandbox, at :data:`SANDBOX_MODE`.

    *run_kwargs* are ``subprocess.run`` keywords. Raises
    :data:`SandboxUnavailableError` when the host cannot sandbox the child, and
    always without the host, so no child ever runs unsandboxed.
    """
    if _sdk_run_sandboxed is None:
        raise _LocalSandboxUnavailable()
    return _sdk_run_sandboxed(argv, mode=SANDBOX_MODE, **run_kwargs)


def git_hook_disable_args(cwd: str, env: dict[str, str]) -> list[str]:
    """The ``-c`` entries that turn off every hook *cwd*'s git config names.

    Listed by the host at :data:`SANDBOX_MODE` with *env*, the tier and environment
    of the git calls they go into. Raises :data:`GitHookScanError` when the names
    cannot be listed safely and :data:`SandboxUnavailableError` when the host cannot
    sandbox the listing, and always without the host: run no git on either.
    """
    if _sdk_git_hook_disable_args is None:
        raise _LocalSandboxUnavailable()
    return list(_sdk_git_hook_disable_args(cwd, mode=SANDBOX_MODE, env=env))


def checkout_filter_reason(repo: str) -> str:
    """The filter driver key *repo*'s own config names, another refusal, or ``""``.

    The gateway's own check. Any answer but ``""`` means a ``git status`` there must
    not run. Raises :data:`SandboxUnavailableError` when the host cannot run the
    check, and always without the host.
    """
    if _sdk_checkout_filter_reason is None:
        raise _LocalSandboxUnavailable()
    return str(_sdk_checkout_filter_reason(repo))


def vetted_executable(path: str) -> str | None:
    """The spelling the gateway would launch *path* by, or ``None`` when it refuses it."""
    if _sdk_vetted_executable is None:
        return None
    try:
        vetted = _sdk_vetted_executable(path)
    except Exception:  # noqa: BLE001 -- a check that could not complete refuses
        return None
    return vetted if isinstance(vetted, str) and vetted else None


class _LocalAudit:
    """The audit writer without the host's: one line in this process's own log."""

    def record(self, operation: str, outcome: str, *, resources: str = "", error: str = "") -> None:
        logger.info(
            "audit operation=%s outcome=%s resources=%s error=%s",
            operation,
            outcome,
            resources,
            error,
        )


_AUDIT_LOCK = threading.Lock()
_audit_writer: Any | None = None


def audit() -> Any:
    """The security event log writer for this app, built once.

    The host's writer attributes each row to the app the gateway named when it spawned
    this process (``KIROCREW_APP_NAME``). Where it cannot be built (no host, or a
    process the gateway did not start) the rows go to this process's own log.
    """
    global _audit_writer
    with _AUDIT_LOCK:
        if _audit_writer is None:
            writer: Any = None
            if _sdk_audit_log is not None:
                try:
                    writer = _sdk_audit_log()
                except Exception:  # noqa: BLE001 -- no writer: log locally instead
                    logger.warning("the host's audit log is not available; logging locally")
            _audit_writer = writer if writer is not None else _LocalAudit()
        return _audit_writer
