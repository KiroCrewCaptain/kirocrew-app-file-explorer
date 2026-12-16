"""The app reaches Kiro Crew only through its public backend SDK.

An app outside Kiro Crew cannot rely on a private gateway name: it moves with the
wheel, and the pinned tree then breaks on the first release that moves it. So the
backend reaches the gateway through one public surface only, the backend SDK
(``kiro_crew.apps.backend_sdk``), which ``backend/_host.py`` names by its one
spelling and looks up by name.

So: no module has an ``import kiro_crew`` / ``from kiro_crew ...`` statement or an
``import_module("kiro_crew...")`` call; the only ``kiro_crew`` string in code is the
SDK package name in ``backend/_host.py``; the names it takes are exactly the ones it
lists, each pinned here with the App Kit level that published it, none above the
level the app requires; and nothing names the built-in package. Where Kiro Crew is
importable (the host contract job in CI), each pin is checked against the SDK itself.
"""

from __future__ import annotations

import ast
import os
import re
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
#: The code the gateway runs. ``capture/`` is a local media harness that drives a Kiro
#: Crew checkout on purpose and is never installed into a gateway.
CODE_DIRS = ("backend",)
_RESOLVER = APP_ROOT / "backend" / "_host.py"
_SDK = "kiro_crew.apps.backend_sdk"
_HOST_NAME = re.compile(r"kiro_crew(\.[A-Za-z_]+)*")

#: Every backend SDK name the backend takes, with the App Kit level that published it
#: (the SDK's ``_EXPORT_LEVELS``, or 7, the level of the package, for a name absent
#: there). A new name is a new reach into the host: it changes this table in review.
SDK_LEVELS = {
    "FileTooLargeError": 7,
    "GitHookScanError": 17,
    "SandboxUnavailableError": 7,
    "audit_log": 7,
    "checkout_filter_reason": 22,
    "git_hook_disable_args": 17,
    "is_sensitive_path": 7,
    "read_bytes_nofollow": 7,
    "read_prefix_nofollow": 46,
    "run_sandboxed": 7,
    "vetted_executable": 46,
}


def _files() -> list[Path]:
    return sorted(p for d in CODE_DIRS for p in (APP_ROOT / d).rglob("*.py"))


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imports(tree: ast.Module) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] == "kiro_crew"]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] == "kiro_crew":
                found.append(node.module)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if name in {"import_module", "__import__"} and node.args:
                arg = node.args[0]
                if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                    found.append(f"<computed import at line {node.lineno}>")
                elif arg.value.split(".")[0] == "kiro_crew":
                    found.append(arg.value)
    return found


def _docstrings(tree: ast.Module) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _bound_names(tree: ast.Module) -> list[str]:
    """Every literal name handed to ``_bind`` in *tree*."""
    return [
        str(node.args[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_bind"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    ]


class TestNoHostImports(unittest.TestCase):
    def test_no_module_imports_kiro_crew(self) -> None:
        files = _files()
        self.assertGreaterEqual(len(files), 4, "the scan found too few modules")
        for path in files:
            found = _imports(_tree(path))
            if path == _RESOLVER:
                # The resolver's one call is `importlib.import_module(SDK)`, on a name
                # this scan cannot see through; the next test pins what SDK is.
                found = [f for f in found if not f.startswith("<computed import")]
            with self.subTest(module=path.relative_to(APP_ROOT).as_posix()):
                self.assertEqual(found, [])

    def test_the_only_host_name_is_the_backend_sdk_in_the_resolver(self) -> None:
        for path in _files():
            tree = _tree(path)
            allowed = _docstrings(tree)
            stray = [
                node.value
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _HOST_NAME.fullmatch(node.value)
                and id(node) not in allowed
            ]
            expected = [_SDK] if path == _RESOLVER else []
            with self.subTest(module=path.relative_to(APP_ROOT).as_posix()):
                self.assertEqual(stray, expected)

    def test_the_resolver_imports_only_the_standard_library(self) -> None:
        tree = _tree(_RESOLVER)
        names = sorted(
            {
                alias.name if isinstance(node, ast.Import) else (node.module or "")
                for node in tree.body
                if isinstance(node, (ast.Import, ast.ImportFrom))
                for alias in node.names
            }
        )
        self.assertEqual(names, ["__future__", "importlib", "logging", "threading", "typing"])

    def test_the_resolver_takes_exactly_the_names_it_lists(self) -> None:
        from backend import _host

        bound = _bound_names(_tree(_RESOLVER))
        self.assertEqual(sorted(bound), sorted(set(bound)), "a name is bound twice")
        self.assertEqual(set(bound), set(_host.SDK_NAMES))
        self.assertEqual(set(_host.SDK_NAMES), set(SDK_LEVELS))

    def test_no_name_is_above_the_level_the_app_requires(self) -> None:
        from backend import _host

        self.assertEqual(max(SDK_LEVELS.values()), _host.REQUIRED_SDK_LEVEL)

    def test_the_resolver_offers_no_lookup_of_an_arbitrary_name(self) -> None:
        from backend import _host

        for name in ("sdk", "attr", "module", "require_sdk"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(_host, name))

    def test_nothing_names_the_builtin_package(self) -> None:
        for path in _files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(module=path.relative_to(APP_ROOT).as_posix()):
                self.assertNotIn("apps.builtins", text)

    def test_the_scan_sees_each_import_form(self) -> None:
        source = (
            "import kiro_crew\n"
            "import kiro_crew.apps as a\n"
            "from kiro_crew.hooks import safe_read_prefix\n"
            "import importlib\n"
            "importlib.import_module('kiro_crew.sandbox')\n"
            "__import__('kiro_crew')\n"
            "importlib.import_module(NAME)\n"
            "from . import kiro_crew_like\n"
            "import kiro_crewish\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(
                _imports(_tree(path)),
                [
                    "kiro_crew",
                    "kiro_crew.apps",
                    "kiro_crew.hooks",
                    "kiro_crew.sandbox",
                    "kiro_crew",
                    "<computed import at line 7>",
                ],
            )


def _real_sdk():
    try:
        from kiro_crew.apps import backend_sdk
    except Exception:  # noqa: BLE001 -- no Kiro Crew in this environment
        return None
    return backend_sdk


@unittest.skipUnless(
    _real_sdk() is not None or os.environ.get("FE_REQUIRE_HOST") == "1",
    "Kiro Crew is not importable here; the host contract job runs this",
)
class TestEachNameIsPublicAtItsLevel(unittest.TestCase):
    """Against the real SDK: each name is published, at the level pinned above."""

    def test_each_pin_is_the_sdks(self) -> None:
        sdk = _real_sdk()
        self.assertIsNotNone(sdk, "FE_REQUIRE_HOST is set but Kiro Crew is not importable")
        self.assertGreaterEqual(sdk.SDK_LEVEL, max(SDK_LEVELS.values()))
        levels = getattr(sdk, "_EXPORT_LEVELS", {})
        for name, level in SDK_LEVELS.items():
            with self.subTest(name=name):
                self.assertIn(name, sdk.__all__)
                self.assertEqual(levels.get(name, sdk.BACKEND_SDK_LEVEL), level)

    def test_the_bridge_binds_every_name_from_the_installed_host(self) -> None:
        from backend import _host

        self.assertEqual(_host.HOST_GAPS, [])


if __name__ == "__main__":
    unittest.main()
