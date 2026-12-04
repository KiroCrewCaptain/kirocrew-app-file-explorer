"""Make the app root importable so ``backend`` resolves as a package, and keep the
run's temp base out of a Kiro Crew data home.

The gateway runs ``backend/server.py`` as a script, so it never needs to be on
``sys.path`` there. A plain pytest run imports it as ``backend.server`` instead,
so the app root is put on the path for the test session only.

No Kiro Crew is installed for these tests (CI's host contract job installs one
for the few that hold the backend to it): ``backend/_host.py`` then binds its
fail-closed stand-ins, and each test that exercises a host function patches in a
stand-in of its own (see ``test_server.py``'s autouse fixture).

A Kiro Crew agent runs with ``TMPDIR`` at its session scratch under ``~/.kiro/crew``.
The server treats every path below a data home as part of that home, so a
``tmp_path`` there turns the fake homes and files the tests build into parts of the
real one: refusals they expect do not happen, and reads they expect are refused. CI's
temp base is ``/tmp``, so the run's base moves there when it would sit inside a home.
"""

import os
import sys
import tempfile
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

#: The path segments that mark a Kiro Crew data home, matched case-blind, as
#: ``backend.server._CREW_HOME_MARKERS`` does. Not imported from there: importing the
#: server reads the temp dir into its allow-list, which has to happen after the move.
_CREW_HOME_MARKERS: tuple[tuple[str, ...], ...] = ((".kiro", "crew"), (".kirocrew",))

#: Where a base inside a data home moves to: the temp base CI already uses.
_NEUTRAL_TEMP_BASE = Path("/tmp")

#: The variables ``tempfile`` reads, so a child process a test starts moves too.
_TEMP_ENV_VARS = ("TMPDIR", "TEMP", "TMP")


def _inside_a_crew_home(path: Path) -> bool:
    parts = tuple(part.casefold() for part in path.parts)
    return any(
        parts[start : start + len(marker)] == marker
        for marker in _CREW_HOME_MARKERS
        for start in range(len(parts) - len(marker) + 1)
    )


def _temp_base_outside_crew_homes(base: Path, neutral: Path) -> Path | None:
    """The temp base to use instead of *base*, or ``None`` to keep *base*.

    shortcut: only an existing *neutral* outside every data home is used, so on
    Windows, which has no ``/tmp``, a base inside a home stays where it is. CI's
    Windows runner keeps its temp dir outside any home; add a fallback here if a
    Windows agent run ever needs one.
    """
    if not _inside_a_crew_home(base.resolve()):
        return None
    if neutral.is_dir() and not _inside_a_crew_home(neutral.resolve()):
        return neutral
    return None


def pytest_configure() -> None:
    """Move the temp base before any test module or fixture reads it.

    pytest resolves ``tmp_path``'s base from ``tempfile.gettempdir()`` on first use,
    and the server reads the temp dir into its allow-list when a test module imports
    it; both happen after this hook. ``gettempdir()`` memoises into
    ``tempfile.tempdir``, and a child process reads the environment, so both are set.
    """
    target = _temp_base_outside_crew_homes(Path(tempfile.gettempdir()), _NEUTRAL_TEMP_BASE)
    if target is None:
        return
    tempfile.tempdir = str(target)
    for name in _TEMP_ENV_VARS:
        os.environ[name] = str(target)
