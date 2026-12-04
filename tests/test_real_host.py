"""The backend against a real Kiro Crew's backend SDK, where one is importable.

The rest of the suite stands in for the host. This module runs the backend's reads
through the gateway's own no-follow reads, so what those refuse is what a person
sees: a hardlinked file reads as access denied (the tightening the campaign ruling
accepted for this app), and a text file past the preview cap comes back cut short.
CI's host contract job installs Kiro Crew at the level the app requires and sets
``FE_REQUIRE_HOST=1``, which turns a missing host into a failure instead of a skip.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def _host_present() -> bool:
    try:
        from backend import _host
    except Exception:  # noqa: BLE001
        return False
    return not _host.HOST_GAPS


@unittest.skipUnless(
    _host_present() or os.environ.get("FE_REQUIRE_HOST") == "1",
    "Kiro Crew's backend SDK is not importable here; the host contract job runs this",
)
class TestTheGatewaysReads(unittest.TestCase):
    def setUp(self) -> None:
        from backend import _host, server

        self.assertEqual(_host.HOST_GAPS, [], "the host contract job needs the real SDK")
        self.server = server
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        for p in (
            patch.object(server, "ALLOWED_ROOTS", [self.root]),
            # No row in the runner's own security event log.
            patch.object(server, "_sel_audit", lambda *a, **k: None),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _get(self, target: str) -> tuple[int, dict]:
        server = self.server
        responses: list = []
        handler = server.FileExplorerHandler.__new__(server.FileExplorerHandler)
        handler._json = lambda code, payload: responses.append((code, payload))
        handler.path = target
        try:
            handler._dispatch("GET")
        except server.PathError as exc:
            return exc.status, {"error": str(exc)}
        return responses[0]

    def test_a_plain_file_reads(self) -> None:
        (self.root / "note.md").write_text("# hello\n", encoding="utf-8")
        status, body = self._get(f"/read?path={self.root / 'note.md'}")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["content"], "# hello\n")
        self.assertIs(body["truncated"], False)

    def test_a_hardlinked_file_reads_as_access_denied(self) -> None:
        original = self.root / "original.txt"
        original.write_text("linked bytes", encoding="utf-8")
        try:
            os.link(original, self.root / "alias.txt")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"this filesystem has no hardlinks: {exc}")
        for name in ("original.txt", "alias.txt"):
            with self.subTest(name=name):
                status, body = self._get(f"/read?path={self.root / name}")
                self.assertEqual(status, 403, body)
                self.assertNotIn("content", body)

    def test_a_long_text_file_comes_back_cut_short(self) -> None:
        (self.root / "long.log").write_bytes(b"x" * 5000)
        status, body = self._get(f"/read?path={self.root / 'long.log'}&max_bytes=1024")
        self.assertEqual(status, 200, body)
        self.assertIs(body["truncated"], True)
        self.assertEqual(body["content"], "x" * 1024)

    def test_the_search_engine_skips_a_hardlinked_file(self) -> None:
        (self.root / "plain.txt").write_text("needle", encoding="utf-8")
        (self.root / "original.txt").write_text("needle", encoding="utf-8")
        try:
            os.link(self.root / "original.txt", self.root / "alias.txt")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"this filesystem has no hardlinks: {exc}")
        results = self.server._search_python(self.root, "needle", "", "")
        self.assertEqual([Path(r["file"]).name for r in results], ["plain.txt"])

    def test_a_bare_name_is_never_vetted(self) -> None:
        self.assertIsNone(self.server.vetted_executable("rg"))


if __name__ == "__main__":
    unittest.main()
