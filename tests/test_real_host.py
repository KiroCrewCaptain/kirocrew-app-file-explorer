"""The backend against a real Kiro Crew's backend SDK, where one is importable.

The rest of the suite stands in for the host. This module runs the backend's reads
through the gateway's own no-follow reads, so what those refuse is what a person
sees: a hardlinked file reads as access denied (the tightening the campaign ruling
accepted for this app), and a text file past the preview cap comes back cut short.
CI's host contract job installs Kiro Crew at the level the app requires and sets
``FE_REQUIRE_HOST=1``, which turns a missing host into a failure instead of a skip.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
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
        (self.root / "note.md").write_bytes(b"# hello\n")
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

    def test_the_operators_list_is_read_and_a_second_name_for_it_refused(self) -> None:
        crew, project = self.root / "crew", self.root / "project"
        project.mkdir()
        listing = crew / self.server._ROOTS_FILE
        listing.parent.mkdir(parents=True)
        listing.write_text(json.dumps({"extraRoots": [str(project)]}), encoding="utf-8")
        self.assertEqual(self.server._configured_extra_roots(crew), [project])
        try:
            os.link(listing, self.root / "alias.json")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"this filesystem has no hardlinks: {exc}")
        self.assertEqual(self.server._configured_extra_roots(crew), [])

    def test_the_app_reads_its_list_and_its_routes_refuse_it(self) -> None:
        """The gateway's own check covers the masked folder, in this process too."""
        from kiro_crew.apps import credential_masks

        crew, project = self.root / "crew", self.root / "project"
        project.mkdir()
        listing = crew / self.server._ROOTS_FILE
        listing.parent.mkdir(parents=True)
        listing.write_text(json.dumps({"extraRoots": [str(project)]}), encoding="utf-8")
        (listing.parent.parent / "extraRoots.txt").write_text("extraRoots", encoding="utf-8")
        shutil.copy(Path(__file__).resolve().parents[1] / "app.json", listing.parents[2])
        with patch.dict(os.environ, {"KIROCREW_HOME": str(crew)}):
            credential_masks.clear_cache()
            self.addCleanup(credential_masks.clear_cache)
            self.assertEqual(self.server._configured_extra_roots(crew), [project])
            for target in (listing, listing.parent):
                for route in ("read", "tree", "resolve", "search"):
                    with self.subTest(route=route, target=target.name):
                        status, body = self._get(f"/{route}?path={target}&q=extraRoots")
                        self.assertEqual(status, 403, body)
            data = listing.parent.parent
            status, body = self._get(f"/tree?path={data}&depth=4")
            self.assertEqual(status, 200, body)
            self.assertNotIn(listing.name, json.dumps(body))
            status, body = self._get(f"/complete?path={listing.parent}/&kind=all")
            self.assertEqual(body["entries"], [])
            found = self.server._search_python(data, "extraRoots", "", "")
            self.assertEqual([Path(row["file"]).name for row in found], ["extraRoots.txt"])

    def test_the_gateway_accepts_the_folder_agents_cannot_see(self) -> None:
        from kiro_crew.apps.credential_masks import declaration_errors, valid_entries

        manifest = json.loads(
            (Path(__file__).resolve().parents[1] / "app.json").read_text(encoding="utf-8")
        )
        declared = manifest["credentialMasks"]
        self.assertEqual(declaration_errors(declared), [])
        self.assertEqual(valid_entries(declared), ("operator/",))

    def test_a_bare_name_is_never_vetted(self) -> None:
        self.assertIsNone(self.server.vetted_executable("rg"))

    def _repo(self) -> tuple[Path, Path, str, list[str]]:
        """A committed repo, a marker path, a command that writes it, and git for the repo."""
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        repo, marker = self.root / "repo", self.root / "RAN"
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "readme.txt").write_text("hi\n", encoding="utf-8")
        subprocess.run([*git, "add", "readme.txt"], check=True)
        subprocess.run([*git, "commit", "-qm", "init"], check=True)
        return repo, marker, f": > '{marker.as_posix()}'", git

    def _status_runs_it(self, git: list[str], marker: Path) -> None:
        """Control: an unpinned status in the host's sandbox runs the command, and the
        marker it writes is seen here, so its absence later means it did not run."""
        try:
            self.server.run_sandboxed([*git, "status"], capture_output=True, check=False)
        except self.server.SandboxUnavailableError as exc:
            self.skipTest(f"no sandbox backend here: {exc}")
        if not marker.exists():
            self.skipTest("the host sandbox ran no command or hid its write from the test")
        marker.unlink()

    def test_the_repositorys_fsmonitor_does_not_run(self) -> None:
        repo, marker, command, git = self._repo()
        subprocess.run([*git, "config", "core.fsmonitor", command], check=True)
        (repo / "new.txt").write_text("x", encoding="utf-8")
        self._status_runs_it(git, marker)
        result = self.server._git_status(repo)
        self.assertEqual(result["statuses"], {"new.txt": "??"}, result)
        self.assertFalse(marker.exists())

    def test_no_status_runs_where_the_repository_names_a_filter(self) -> None:
        repo, marker, command, git = self._repo()
        subprocess.run([*git, "config", "filter.x.clean", command], check=True)
        (repo / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
        # A changed mtime makes status hash the file again, through the filter.
        stamp = (repo / "readme.txt").stat().st_mtime + 10
        os.utime(repo / "readme.txt", (stamp, stamp))
        self._status_runs_it(git, marker)
        result = self.server._git_status(repo)
        self.assertEqual((result["branch"], result["statuses"]), ("", {}), result)
        self.assertIn("filter.x.clean", result["status_error"])
        self.assertFalse(marker.exists())

    def test_a_submodules_filter_does_not_run(self) -> None:
        repo, marker, command, git = self._repo()
        nested = repo / "sub"
        subprocess.run(["git", "clone", "-q", str(repo), str(nested)], check=True)
        subprocess.run([*git, "add", "sub"], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-qm", "nested"], check=True)
        subprocess.run(["git", "-C", str(nested), "config", "filter.x.clean", command], check=True)
        (nested / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
        stamp = (nested / "readme.txt").stat().st_mtime + 10
        os.utime(nested / "readme.txt", (stamp, stamp))
        (repo / "new.txt").write_text("x", encoding="utf-8")
        self._status_runs_it(git, marker)
        result = self.server._git_status(repo)
        self.assertEqual(result["statuses"], {"new.txt": "??"}, result)
        self.assertIs(result["submodules_unchecked"], True)
        self.assertFalse(marker.exists())

    def test_a_partial_clones_remote_does_not_run(self) -> None:
        repo, marker, command, git = self._repo()
        for key, value in (
            ("core.repositoryformatversion", "1"),
            ("extensions.partialClone", "origin"),
            ("remote.origin.promisor", "true"),
            ("remote.origin.url", self.root.as_posix()),
            ("remote.origin.uploadpack", command),
        ):
            subprocess.run([*git, "config", key, value], check=True)
        tree = subprocess.run(
            [*git, "rev-parse", "HEAD^{tree}"], check=True, capture_output=True, text=True
        ).stdout.strip()
        stored = repo / ".git" / "objects" / tree[:2] / tree[2:]
        stored.chmod(0o644)
        stored.unlink()
        (repo / "readme.txt").write_text("changed\n", encoding="utf-8")
        subprocess.run([*git, "add", "readme.txt"], check=True)
        marker.unlink(missing_ok=True)
        self._status_runs_it(git, marker)
        result = self.server._git_status(repo)
        self.assertEqual(result["statuses"], {}, result)
        self.assertTrue(result["status_error"])
        self.assertFalse(marker.exists())

    def test_the_hosts_checks_fetch_nothing_either(self) -> None:
        """With the environment ``main`` sets. A sparse index makes a listing read a tree."""
        repo, marker, command, git = self._repo()
        for name in ("keep", "gone"):
            (repo / name).mkdir()
            (repo / name / "a.txt").write_text(name, encoding="utf-8")
        subprocess.run([*git, "add", "keep", "gone"], check=True)
        subprocess.run([*git, "commit", "-qm", "folders"], check=True)
        sparse = subprocess.run(
            [*git, "sparse-checkout", "set", "--cone", "--sparse-index", "keep"],
            capture_output=True,
            check=False,
        )
        if sparse.returncode != 0:
            self.skipTest("this git has no sparse index")
        for key, value in (
            ("core.repositoryformatversion", "1"),
            ("extensions.partialClone", "origin"),
            ("remote.origin.promisor", "true"),
            ("remote.origin.url", self.root.as_posix()),
            ("remote.origin.uploadpack", command),
        ):
            subprocess.run([*git, "config", key, value], check=True)
        tree = subprocess.run(
            [*git, "rev-parse", "HEAD:gone"], check=True, capture_output=True, text=True
        ).stdout.strip()
        stored = repo / ".git" / "objects" / tree[:2] / tree[2:]
        stored.chmod(0o644)
        stored.unlink()
        try:
            self.server.run_sandboxed([*git, "ls-files"], capture_output=True, check=False)
        except self.server.SandboxUnavailableError as exc:
            self.skipTest(f"no sandbox backend here: {exc}")
        if not marker.exists():
            self.skipTest("the host sandbox ran no command or hid its write from the test")
        marker.unlink()
        with patch.dict(os.environ, self.server.GIT_ENV_PINS):
            result = self.server._git_status(repo)
        self.assertTrue(result["status_error"], result)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
