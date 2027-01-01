"""The frontend date check reads the folders the web apps really live in."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import validate_temporal_integrity as check  # noqa: E402


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    for root in check.FRONTEND_ROOTS:
        (tmp_path / root).mkdir(parents=True)
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["validate_temporal_integrity.py"])
    return tmp_path


def test_every_frontend_folder_exists():
    assert [r for r in check.FRONTEND_ROOTS if not (check.ROOT / r).is_dir()] == []


@pytest.mark.parametrize("root", check.FRONTEND_ROOTS)
def test_a_new_offender_is_found_in_every_folder(tree, root):
    (tree / root / "a.tsx").write_text("new Date(t).toLocaleDateString()")
    (tree / root / "a.test.tsx").write_text("new Date(t).toLocaleDateString()")
    assert check.scan_frontend() == {f"{root}/a.tsx"}


def test_the_shared_time_folder_is_the_one_place_allowed(tree):
    time = tree / "packages/ui/core/src/time"
    time.mkdir()
    (time / "format.ts").write_text("new Intl.DateTimeFormat('en')")
    assert check.scan_frontend() == set()


def test_a_missing_folder_fails_instead_of_passing(tree, capsys):
    (tree / check.FRONTEND_ROOTS[0]).rmdir()
    assert check.main() == 1
    assert check.FRONTEND_ROOTS[0] in capsys.readouterr().err


def test_the_repository_itself_is_clean(monkeypatch, capsys):
    """Every pull request runs this suite, so a new offender fails there and not in a later full check."""
    monkeypatch.setattr(sys, "argv", ["validate_temporal_integrity.py"])
    assert check.main() == 0, capsys.readouterr().err
