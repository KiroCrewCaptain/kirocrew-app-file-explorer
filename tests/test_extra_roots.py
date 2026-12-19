"""Operator-configured browsing roots leave the existing read gates intact."""

import json
from pathlib import Path

import pytest

from backend import server


def _write_config(crew_home, roots):
    config = crew_home / "apps" / "file-explorer" / "data" / "config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"extraRoots": roots}), encoding="utf-8")
    return config


def test_extra_roots_from_gateway_app_config(tmp_path):
    project = tmp_path / "project folder"
    project.mkdir()
    plain_file = tmp_path / "file.txt"
    plain_file.touch()
    _write_config(tmp_path, [
        str(project), str(project), project.anchor, ".", str(plain_file),
        str(tmp_path / "missing"), None,
    ])

    assert server._configured_extra_roots(tmp_path) == [project.resolve()]


@pytest.mark.parametrize("raw", ("{", "[]", '{"extraRoots": "not a list"}'))
def test_invalid_config_keeps_defaults(tmp_path, raw):
    config = _write_config(tmp_path, [])
    config.write_text(raw, encoding="utf-8")
    assert server._configured_extra_roots(tmp_path) == []


def test_missing_config_keeps_defaults(tmp_path):
    assert server._configured_extra_roots(tmp_path) == []


def test_extra_roots_follow_home_and_temp(tmp_path, monkeypatch):
    home, temp, project = [tmp_path / name for name in ("home", "tmp", "project")]
    for folder in (home, temp, project):
        folder.mkdir()
    monkeypatch.setattr(server.platform_compat, "IS_POSIX", False)
    assert server._compute_allowed_roots(home, temp, [home, project]) == [
        home, temp, project,
    ]
    assert server._compute_allowed_roots(home, temp) == [home, temp]


def test_configured_root_still_uses_read_gates(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    public = project / "readme.txt"
    public.touch()
    secret = project / ".ssh" / "id_rsa"
    secret.parent.mkdir()
    secret.touch()
    sibling = tmp_path / "sibling.txt"
    sibling.touch()

    _write_config(tmp_path, [str(project)])
    monkeypatch.setattr(server, "ALLOWED_ROOTS", server._configured_extra_roots(tmp_path))
    # Stand in for SDK availability only; the sensitive-path rule is retained.
    monkeypatch.setattr(server, "is_sensitive_path", lambda path: ".ssh" in Path(path).parts)

    assert server._safe_path(str(public)) == public.resolve()
    for denied in (secret, sibling):
        with pytest.raises(server.PathError):
            server._safe_path(str(denied))
