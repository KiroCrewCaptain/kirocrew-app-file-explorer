"""The operator's additional browsing roots: where the list lives and what it can add.

The list is in the one folder this app declares in ``credentialMasks``, so an agent can
neither read nor write it. Whatever is wrong with it, the default roots stand, and the
existing read gates still judge every path inside an added root.
"""

import json
import logging
import os
import sys
from pathlib import Path

import pytest

from backend import server

APP_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _host_stand_ins(monkeypatch):
    """The SDK's reads refuse a masked path, and a small credential fence."""
    monkeypatch.setattr(server, "read_prefix_nofollow", lambda path, n: None)
    monkeypatch.setattr(server, "is_sensitive_path", lambda path: "vault" in Path(path).parts)


@pytest.fixture
def crew(tmp_path):
    home = tmp_path / "crew"
    (home / server._ROOTS_FILE).parent.mkdir(parents=True)
    return home


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project folder"
    folder.mkdir()
    return folder


def _write(crew, content):
    text = content if isinstance(content, str) else json.dumps({"extraRoots": content})
    (crew / server._ROOTS_FILE).write_text(text, encoding="utf-8")


def _link(at, to):
    try:
        at.symlink_to(to, target_is_directory=Path(to).is_dir())
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"no symbolic links here: {exc}")


def test_a_listed_folder_becomes_a_root_once(crew, project, caplog):
    _write(crew, [str(project), str(project)])
    assert server._configured_extra_roots(crew) == [project]
    assert caplog.records == []


def test_the_list_lives_in_the_folder_agents_cannot_see():
    manifest = json.loads((APP_ROOT / "app.json").read_text(encoding="utf-8"))
    assert manifest["credentialMasks"] == ["operator/"]
    assert "agentReadOnlyDirs" not in manifest
    data = Path("apps", manifest["name"], "data")
    assert server._ROOTS_FILE.parent == data / "operator"


def test_the_apps_config_file_adds_nothing(crew, project):
    """Agents and the gateway's app-config route can write ``config.json``."""
    config = crew / "apps" / "file-explorer" / "data" / "config.json"
    config.write_text(json.dumps({"extraRoots": [str(project)]}), encoding="utf-8")
    assert server._configured_extra_roots(crew) == []


def test_the_page_can_send_nothing_but_reads():
    verbs = {name for name in dir(server.FileExplorerHandler) if name.startswith("do_")}
    assert verbs <= {"do_GET", "do_HEAD", "do_OPTIONS"}


def test_no_list_means_the_default_roots_and_no_log_line(crew, tmp_path, caplog):
    assert server._configured_extra_roots(crew) == []
    assert server._configured_extra_roots(tmp_path / "no-crew-home") == []
    assert caplog.records == []


@pytest.mark.parametrize(
    "content",
    ["{", "[]", "{}", '{"extraRoots": "/srv"}', '{"extraRoots": null}', "[" * 60_000, " " * 70_000],
    ids=["not-json", "not-an-object", "no-key", "a-string", "null", "too-deep", "too-long"],
)
def test_a_malformed_list_is_ignored_with_a_log_line(crew, caplog, content):
    _write(crew, content)
    assert server._configured_extra_roots(crew) == []
    assert "ignoring the list of additional folders" in caplog.text


@pytest.mark.parametrize("how", ["a-second-name", "a-folder"])
def test_an_unreadable_list_is_ignored_with_a_log_line(crew, project, tmp_path, caplog, how):
    listing = crew / server._ROOTS_FILE
    if how == "a-folder":
        listing.mkdir()
    else:
        _write(crew, [str(project)])
        try:
            os.link(listing, tmp_path / "alias.json")
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"no hard links here: {exc}")
    assert server._configured_extra_roots(crew) == []
    assert "it cannot be read" in caplog.text


@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_list_reached_through_a_link_is_ignored(crew, project, tmp_path, caplog, linked):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    listing = crew / server._ROOTS_FILE
    (elsewhere / listing.name).write_text(
        json.dumps({"extraRoots": [str(project)]}), encoding="utf-8"
    )
    if linked == "file":
        _link(listing, elsewhere / listing.name)
    else:
        listing.parent.rmdir()
        _link(listing.parent, elsewhere)
    assert server._configured_extra_roots(crew) == []
    assert "reached through a link" in caplog.text


def _ignored(crew, project, caplog, entry, reason):
    """*entry* is dropped with *reason* in the log, and the good entry beside it stands."""
    _write(crew, [entry, str(project)])
    assert server._configured_extra_roots(crew) == [project]
    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    assert reason in record.getMessage()


@pytest.mark.parametrize("entry", [None, 7, "", "  ", ["/srv"], {"path": "/srv"}])
def test_a_malformed_entry_is_ignored(crew, project, caplog, entry):
    _ignored(crew, project, caplog, entry, "it is not a folder path")


@pytest.mark.parametrize("entry", [".", "project folder", "../project folder", "~/project"])
def test_a_relative_path_is_ignored(crew, project, caplog, monkeypatch, entry):
    monkeypatch.chdir(project.parent)
    _ignored(crew, project, caplog, entry, "it is not an absolute path")


def test_a_path_that_does_not_exist_is_ignored(crew, project, caplog):
    _ignored(crew, project, caplog, str(project / "missing"), "missing")


def test_a_file_is_ignored(crew, project, caplog):
    (project / "file.txt").touch()
    _ignored(crew, project, caplog, str(project / "file.txt"), "it is not a folder")


def test_a_whole_drive_is_ignored(crew, project, caplog):
    _ignored(crew, project, caplog, project.anchor, "it is a whole drive")


@pytest.mark.parametrize("below", ["", "sub"], ids=["the-link", "below-the-link"])
def test_a_link_that_leads_elsewhere_is_ignored(crew, project, tmp_path, caplog, below):
    (tmp_path / "elsewhere" / "sub").mkdir(parents=True)
    _link(tmp_path / "link", tmp_path / "elsewhere")
    _ignored(crew, project, caplog, str(tmp_path / "link" / below), "it leads to")


def test_a_path_with_a_parent_step_is_ignored(crew, project, caplog):
    entry = os.path.join(str(project), "..", project.name)
    _ignored(crew, project, caplog, entry, "it leads to")


@pytest.mark.parametrize("name", [".ssh", ".AWS", "vault"])
def test_a_sensitive_location_is_ignored(crew, project, tmp_path, caplog, name):
    """By this app's own folder names and by the gateway's credential fence."""
    (tmp_path / name).mkdir()
    _ignored(crew, project, caplog, str(tmp_path / name), "it is a sensitive location")


def test_a_folder_that_holds_or_is_in_the_data_folder_is_ignored(crew, project, caplog):
    for entry in (crew, crew / "apps", crew.parent):
        caplog.clear()
        _ignored(crew, project, caplog, str(entry), "Kiro Crew's data folder")


def test_the_data_folder_is_ignored_in_another_letter_case(crew, project, caplog):
    """A volume that ignores case takes both spellings, and only the disk knows it is one."""
    other = crew.with_name(crew.name.swapcase())
    if not other.exists():
        pytest.skip("this volume keeps letter cases apart")
    for entry in (other, other / "apps"):
        caplog.clear()
        _ignored(crew, project, caplog, str(entry), "Kiro Crew's data folder")
    caplog.clear()
    _ignored(other, project, caplog, str(crew), "Kiro Crew's data folder")


@pytest.mark.skipif(os.name == "nt", reason="needs a folder link")
def test_the_data_folder_is_compared_as_a_folder_and_not_as_text(tmp_path):
    """Two spellings of one folder, on every volume: a link stands in for the second one."""
    home = tmp_path / "crew"
    (home / "apps").mkdir(parents=True)
    other = tmp_path / "other spelling"
    _link(other, home)
    assert server._same_or_below(other, home)
    assert server._same_or_below(other / "apps", home)
    assert server._same_or_below(home / "apps", other)
    assert not server._same_or_below(home, other / "apps")


@pytest.mark.skipif(sys.platform != "win32", reason="network and device paths are Windows'")
@pytest.mark.parametrize("entry", ["\\\\server\\share\\folder", "\\\\?\\C:\\Windows"])
def test_a_network_or_device_path_is_ignored(crew, project, caplog, entry):
    _ignored(crew, project, caplog, entry, "it is not on a drive letter")


def test_extra_roots_follow_home_and_temp(tmp_path, monkeypatch):
    home, temp, project = [tmp_path / name for name in ("home", "tmp", "project")]
    for folder in (home, temp, project):
        folder.mkdir()
    monkeypatch.setattr(server.platform_compat, "IS_POSIX", False)
    assert server._compute_allowed_roots(home, temp, [home, project]) == [home, temp, project]
    assert server._compute_allowed_roots(home, temp) == [home, temp]


def test_an_added_root_still_uses_the_read_gates(crew, project, tmp_path, monkeypatch):
    public = project / "readme.txt"
    secret = project / ".ssh" / "id_rsa"
    sibling = tmp_path / "sibling.txt"
    secret.parent.mkdir()
    for path in (public, secret, sibling):
        path.touch()
    _write(crew, [str(project)])
    monkeypatch.setattr(server, "ALLOWED_ROOTS", server._configured_extra_roots(crew))

    assert server._safe_path(str(public)) == public
    for denied in (secret, sibling):
        with pytest.raises(server.PathError):
            server._safe_path(str(denied))


def test_the_tree_never_lists_inside_a_folder_the_gate_refuses(tmp_path, monkeypatch):
    (tmp_path / "data" / "vault").mkdir(parents=True)
    (tmp_path / "data" / "vault" / "list.json").touch()
    (tmp_path / "data" / "plain").mkdir()
    (tmp_path / "data" / "plain" / "note.md").touch()
    monkeypatch.setattr(server, "ALLOWED_ROOTS", [tmp_path])
    entries, _ = server._list_dir(tmp_path, depth=4)
    rows = {row["name"]: row for row in entries[0]["children"]}
    assert [row["name"] for row in rows["plain"]["children"]] == ["note.md"]
    assert "children" not in rows["vault"]
