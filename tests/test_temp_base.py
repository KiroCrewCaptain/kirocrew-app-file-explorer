"""The run's temp base is kept out of a Kiro Crew data home (``tests/conftest.py``)."""

from pathlib import Path

import pytest

from backend import server
from tests import conftest


@pytest.mark.parametrize(
    "path",
    [
        Path("home", "sam", ".kiro", "crew", "scratch", "s1"),
        Path("home", "sam", ".KIRO", "Crew", "workspace"),
        Path("home", "sam", ".kirocrew", "tmp"),
        Path("home", "sam", ".kiro", "agents"),
        Path("var", "tmp", "crew"),
        Path("tmp"),
    ],
    ids=lambda path: path.as_posix(),
)
def test_the_conftest_and_the_server_agree_on_what_is_inside_a_data_home(path: Path) -> None:
    assert conftest._inside_a_crew_home(path) == server._under_crew_home(path)


def test_a_base_inside_a_data_home_moves_to_a_neutral_base_outside_one(tmp_path: Path) -> None:
    scratch = tmp_path / "home" / ".kiro" / "crew" / "scratch" / "s1"
    neutral = tmp_path / "neutral"
    neutral_inside_a_home = scratch / "neutral"
    for directory in (neutral, neutral_inside_a_home):
        directory.mkdir(parents=True)

    assert conftest._temp_base_outside_crew_homes(scratch, neutral) == neutral
    assert conftest._temp_base_outside_crew_homes(neutral, neutral) is None
    assert conftest._temp_base_outside_crew_homes(scratch, neutral_inside_a_home) is None
    assert conftest._temp_base_outside_crew_homes(scratch, tmp_path / "missing") is None
