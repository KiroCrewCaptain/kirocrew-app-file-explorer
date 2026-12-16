"""The backend's one host module, and what happens when it is missing or too old.

``backend/server.py`` runs under the gateway's own interpreter, so it takes the
host's credential fence, link-safe reads, sandboxed run, provenance check and audit
log from Kiro Crew's public backend SDK (``backend/_host.py``) instead of re-stating
them. Every lookup is feature-detected, and a missing or older SDK must never WIDEN
access. These tests run the backend in a fresh interpreter: with ``kiro_crew``
blocked, with a stand-in SDK below the required level, with a stand-in SDK that
lacks one name, and with a stand-in SDK that has every name, so none depends on a
Kiro Crew install.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from backend import _host

APP_ROOT = Path(__file__).resolve().parents[1]
SDK = "kiro_crew.apps.backend_sdk"


def _run(code: str, *, host: dict[str, str] | None = None) -> dict:
    """Run *code* in a fresh interpreter from the app root, with *host* on its path."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "KIROCREW_PROXY_SECRET", "KIROCREW_APP_NAME")
    }
    with tempfile.TemporaryDirectory() as tmp:
        if host is not None:
            root = Path(tmp)
            for rel, body in host.items():
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(textwrap.dedent(body), encoding="utf-8")
            env["PYTHONPATH"] = f"{APP_ROOT}{os.pathsep}{root}"
        proc = subprocess.run(
            [sys.executable, "-c", textwrap.dedent(code)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=str(APP_ROOT),
            timeout=60,
            check=False,
        )
    if proc.returncode != 0:
        raise AssertionError(f"child failed ({proc.returncode}):\n{proc.stderr}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _fake_host(level: object, *, without: tuple[str, ...] = ()) -> dict[str, str]:
    """A stand-in ``kiro_crew`` whose backend SDK reports *level* and lacks *without*."""
    names = {
        "FileTooLargeError": "class FileTooLargeError(Exception):\n    pass\n",
        "SandboxUnavailableError": (
            "class SandboxUnavailableError(RuntimeError):\n"
            "    def __init__(self, message='', kind='', detail='', remedy=''):\n"
            "        super().__init__(message)\n"
            "        self.kind, self.detail, self.remedy = kind, detail, remedy\n"
        ),
        "is_sensitive_path": "def is_sensitive_path(p):\n    return p.endswith('secret')\n",
        "read_bytes_nofollow": (
            "def read_bytes_nofollow(p):\n    CALLS.append(['read', p])\n    return b'host-read'\n"
        ),
        "read_prefix_nofollow": (
            "def read_prefix_nofollow(p, n):\n"
            "    CALLS.append(['prefix', p, n])\n"
            "    return b'host-read'[:n]\n"
        ),
        "run_sandboxed": (
            "def run_sandboxed(argv, **kw):\n"
            "    CALLS.append(['run', list(argv), kw.pop('mode', None), sorted(kw)])\n"
            "    return 'ran'\n"
        ),
        "vetted_executable": (
            "def vetted_executable(p):\n    CALLS.append(['vet', p])\n    return p\n"
        ),
        "GitHookScanError": "class GitHookScanError(RuntimeError):\n    pass\n",
        "git_hook_disable_args": (
            "def git_hook_disable_args(cwd, *, mode, env):\n"
            "    CALLS.append(['hooks', cwd, mode, env])\n"
            "    return ('-c', 'hook.h.enabled=false')\n"
        ),
        "checkout_filter_reason": (
            "def checkout_filter_reason(repo):\n"
            "    CALLS.append(['filter', repo])\n"
            "    return 'filter.x.clean'\n"
        ),
        "audit_log": (
            "class _Writer:\n"
            "    def record(self, op, outcome, *, resources='', error=''):\n"
            "        CALLS.append(['audit', op, outcome, resources])\n"
            "def audit_log(app_name=None):\n"
            "    CALLS.append(['writer', app_name])\n"
            "    return _Writer()\n"
        ),
    }
    body = f"SDK_LEVEL = {level!r}\nCALLS = []\n" + "".join(
        source for name, source in names.items() if name not in without
    )
    return {
        "kiro_crew/__init__.py": "",
        "kiro_crew/apps/__init__.py": "",
        "kiro_crew/apps/backend_sdk/__init__.py": body,
    }


#: Exercises every name with no usable SDK: the answers each stand-in gives.
_REFUSALS = """
    import json, pathlib, sys, tempfile
    {block}
    sys.path.insert(0, ".")
    from backend import server
    out = {{"gaps": list(server.HOST_GAPS)}}
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / "a.txt").write_text("hello")
    server.ALLOWED_ROOTS = [tmp.resolve()]
    out["sensitive"] = server._is_sensitive(tmp / "a.txt")
    out["read"] = server.read_bytes_nofollow(str(tmp / "a.txt"))
    out["read_prefix"] = server.read_prefix_nofollow(str(tmp / "a.txt"), 8192)
    out["vetted"] = server.vetted_executable(sys.executable)
    out["rg"] = server._rg_executable()
    try:
        server.run_sandboxed(["git", "status"])
        out["run"] = "ran"
    except server.SandboxUnavailableError as exc:
        out["run"] = exc.kind
    server._sel_audit("file_read", str(tmp), outcome="denied")
    out["audit"] = type(server.audit()).__name__
    responses = []
    handler = server.FileExplorerHandler.__new__(server.FileExplorerHandler)
    handler._json = lambda code, payload: responses.append((code, payload))
    for target in ("/health", "/git-status?path=" + str(tmp), "/read?path=" + str(tmp / "a.txt")):
        handler.path = target
        try:
            handler._dispatch("GET")
        except server.PathError as exc:
            responses.append((exc.status, {{"error": str(exc)}}))
    out["health_gaps"] = responses[0][1]["hostGaps"]
    out["git_status"] = responses[1][0]
    out["read_route"] = responses[2][0]
    # The route's own answer, as do_GET sends it to the page.
    handler._authorized_or_health = lambda method: True
    handler.path = "/read?path=" + str(tmp / "a.txt")
    responses.clear()
    handler.do_GET()
    out["read_answer"] = responses[0]
    # Past the fence (as if only the sandbox were missing): git is still not run.
    server.is_sensitive_path = lambda p: False
    (tmp / ".git").mkdir()
    handler.path = "/git-status?path=" + str(tmp)
    responses.clear()
    handler._dispatch("GET")
    out["git_status_past_fence"] = responses[0][0]
    out["git_status_code"] = responses[0][1].get("code")
    print(json.dumps(out))
"""


class _RefusesEverything:
    """The assertions shared by every host this backend must not use."""

    out: dict

    def test_every_path_is_sensitive_and_every_read_refused(self) -> None:
        self.assertIs(self.out["sensitive"], True)
        self.assertIsNone(self.out["read"])
        self.assertIsNone(self.out["read_prefix"])
        self.assertEqual(self.out["read_route"], 403)

    def test_no_executable_is_vetted_and_no_rg_is_run(self) -> None:
        self.assertIsNone(self.out["vetted"])
        self.assertIsNone(self.out["rg"])

    def test_no_child_is_spawned_unsandboxed(self) -> None:
        self.assertEqual(self.out["run"], "host_seam_missing")
        # Refused at the fence first; and without the fence gap, the typed 503.
        self.assertEqual(self.out["git_status"], 403)
        self.assertEqual(self.out["git_status_past_fence"], 503)
        self.assertEqual(self.out["git_status_code"], "sandbox_unavailable")

    def test_the_refusal_names_the_kiro_crew_it_needs(self) -> None:
        status, payload = self.out["read_answer"]
        self.assertEqual(status, 403)
        self.assertIn(f"Kiro Crew {_host.MIN_KIRO_CREW_RELEASE} or later", payload["error"])
        self.assertIn(self.out["gaps"][0], payload["error"])

    def test_the_audit_line_goes_to_the_local_log(self) -> None:
        self.assertEqual(self.out["audit"], "_LocalAudit")

    def test_health_names_the_gap(self) -> None:
        self.assertEqual(self.out["health_gaps"], self.out["gaps"])


class TestWithoutTheHost(_RefusesEverything, unittest.TestCase):
    """No ``kiro_crew`` importable: every capability is refused, none widened."""

    @classmethod
    def setUpClass(cls) -> None:
        block = 'sys.modules["kiro_crew"] = None  # any import of kiro_crew now raises'
        cls.out = _run(_REFUSALS.format(block=block))

    def test_the_missing_sdk_is_named(self) -> None:
        self.assertEqual(self.out["gaps"], [SDK])


class TestAnOlderHost(_RefusesEverything, unittest.TestCase):
    """An SDK below the required level counts as absent, not as half there."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.out = _run(_REFUSALS.format(block=""), host=_fake_host(_host.REQUIRED_SDK_LEVEL - 1))

    def test_the_level_is_named(self) -> None:
        self.assertEqual(
            self.out["gaps"],
            [
                f"{SDK} at App Kit level {_host.REQUIRED_SDK_LEVEL} "
                f"(it has {_host.REQUIRED_SDK_LEVEL - 1})"
            ],
        )


class TestALevelThatIsNotAnInteger(_RefusesEverything, unittest.TestCase):
    """``True`` is an ``int`` to Python, never a level."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.out = _run(_REFUSALS.format(block=""), host=_fake_host(True))

    def test_the_level_is_named(self) -> None:
        self.assertEqual(
            self.out["gaps"], [f"{SDK} at App Kit level {_host.REQUIRED_SDK_LEVEL} (it has True)"]
        )


_PRESENT = """
    import json, sys
    sys.path.insert(0, ".")
    from backend import _host, server
    import kiro_crew.apps.backend_sdk as sdk
    out = {
        "gaps": list(server.HOST_GAPS),
        "too_large": server.FileTooLargeError is sdk.FileTooLargeError,
        "sandbox_error": server.SandboxUnavailableError is sdk.SandboxUnavailableError,
        "hook_error": server.GitHookScanError is sdk.GitHookScanError,
        "fence": [server.is_sensitive_path("/x/secret"), server.is_sensitive_path("/x/ok")],
        "read": server.read_bytes_nofollow("/x").decode(),
        "prefix": server.read_prefix_nofollow("/x", 4).decode(),
        "run": server.run_sandboxed(["git", "status"], timeout=1, check=False),
        "vet": server.vetted_executable("/usr/bin/rg"),
        "hooks": server.git_hook_disable_args("/r", {"E": "1"}),
        "filter": server.checkout_filter_reason("/r"),
    }
    server._sel_audit("file_read", "/x")
    server._sel_audit("access_denied", "/y", outcome="denied")
    out["calls"] = sdk.CALLS
    # A check that raises refuses, and a vet that answers anything but a path is None.
    _host._sdk_is_sensitive_path = lambda p: 1 / 0
    _host._sdk_vetted_executable = lambda p: ""
    out["fence_raises"] = server.is_sensitive_path("/x/ok")
    out["vet_empty"] = server.vetted_executable("/usr/bin/rg")
    _host._sdk_vetted_executable = lambda p: 1 / 0
    out["vet_raises"] = server.vetted_executable("/usr/bin/rg")
    print(json.dumps(out))
"""


class TestWithTheHost(unittest.TestCase):
    """An SDK at the required level: the backend delegates every check to it."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.out = _run(_PRESENT, host=_fake_host(_host.REQUIRED_SDK_LEVEL))

    def test_nothing_is_missing(self) -> None:
        self.assertEqual(self.out["gaps"], [])

    def test_the_host_classes_are_the_ones_caught(self) -> None:
        self.assertIs(self.out["too_large"], True)
        self.assertIs(self.out["sandbox_error"], True)
        self.assertIs(self.out["hook_error"], True)

    def test_every_check_is_the_hosts(self) -> None:
        self.assertEqual(self.out["fence"], [True, False])
        self.assertEqual(self.out["read"], "host-read")
        self.assertEqual(self.out["prefix"], "host")
        self.assertEqual(self.out["run"], "ran")
        self.assertEqual(self.out["vet"], "/usr/bin/rg")
        self.assertEqual(self.out["hooks"], ["-c", "hook.h.enabled=false"])
        self.assertEqual(self.out["filter"], "filter.x.clean")
        self.assertEqual(
            self.out["calls"],
            [
                ["read", "/x"],
                ["prefix", "/x", 4],
                # The standard tier, the gateway's default, and the caller's keywords.
                ["run", ["git", "status"], "standard", ["check", "timeout"]],
                ["vet", "/usr/bin/rg"],
                # The hook names are listed at the tier and with the env the git call uses.
                ["hooks", "/r", "standard", {"E": "1"}],
                ["filter", "/r"],
                # One writer, named by the gateway (no name passed), for every row.
                ["writer", None],
                ["audit", "file_read", "granted", "/x"],
                ["audit", "access_denied", "denied", "/y"],
            ],
        )

    def test_a_check_that_fails_refuses(self) -> None:
        self.assertIs(self.out["fence_raises"], True)
        self.assertIsNone(self.out["vet_empty"])
        self.assertIsNone(self.out["vet_raises"])


_ONE_NAME_MISSING = """
    import json, sys
    sys.path.insert(0, ".")
    from backend import server

    def _forbidden(server):
        # A path outside every allowed root, as do_GET answers it to the page.
        responses = []
        handler = server.FileExplorerHandler.__new__(server.FileExplorerHandler)
        handler._json = lambda code, payload: responses.append([code, payload["error"]])
        handler._authorized_or_health = lambda method: True
        server.ALLOWED_ROOTS = []
        handler.path = "/read?path=/x"
        handler.do_GET()
        return responses[0]

    print(json.dumps({
        "gaps": list(server.HOST_GAPS),
        "vet": server.vetted_executable(sys.executable),
        "rg": server._rg_executable(),
        "read": server.read_bytes_nofollow("/x").decode(),
        "answer": _forbidden(server),
    }))
"""


class TestAnSdkMissingOneName(unittest.TestCase):
    """A name the SDK does not have is refused alone, and named."""

    def test_only_that_capability_is_refused(self) -> None:
        out = _run(
            _ONE_NAME_MISSING,
            host=_fake_host(_host.REQUIRED_SDK_LEVEL, without=("vetted_executable",)),
        )
        self.assertEqual(out["gaps"], [f"{SDK}.vetted_executable"])
        self.assertIsNone(out["vet"])
        self.assertIsNone(out["rg"])
        self.assertEqual(out["read"], "host-read")
        # The real fence still answers, so a refusal keeps its own reason.
        self.assertEqual(out["answer"][0], 403)
        self.assertIn("path not allowed", out["answer"][1])


if __name__ == "__main__":
    unittest.main()
