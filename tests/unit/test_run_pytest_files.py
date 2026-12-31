import subprocess
import sys
from pathlib import Path

import pytest

from scripts import run_pytest_files
from scripts.run_pytest_files import discover_test_files

ROOT = Path(__file__).resolve().parents[2]


def test_discover_test_files_accepts_explicit_files_and_directory_roots(tmp_path: Path) -> None:
    explicit = tmp_path / "test_explicit.py"
    nested = tmp_path / "nested" / "test_nested.py"
    ignored = tmp_path / "nested" / "__pycache__" / "test_ignored.py"
    explicit.touch()
    nested.parent.mkdir()
    nested.touch()
    ignored.parent.mkdir()
    ignored.touch()

    assert discover_test_files([explicit, nested.parent]) == sorted([explicit, nested])


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "scripts/run_pytest_files.py", *args], cwd=ROOT,
                          capture_output=True, text=True, check=False)


@pytest.mark.parametrize("mode", [[], ["--spawn"]])
def test_each_file_runs_in_its_own_process_and_a_failure_is_reported(tmp_path: Path, mode: list[str]) -> None:
    for name in ("one", "two"):  # each would see the other's change in a shared process
        (tmp_path / f"test_{name}.py").write_text(
            "import os, sys\n"
            "def test_starts_clean():\n"
            "    assert not hasattr(sys, 'leaked') and 'LEAKED' not in os.environ\n"
            "    sys.leaked = True\n"
            "    os.environ['LEAKED'] = '1'\n")
    assert _run(str(tmp_path), "--workers", "1", *mode).returncode == 0

    (tmp_path / "test_bad.py").write_text("def test_bad():\n    assert 'needle' == 'hay'\n")
    (tmp_path / "test_crash.py").write_text("import os\ndef test_crash():\n    os.abort()\n")
    failed = _run(str(tmp_path), "--workers", "2", *mode)
    assert failed.returncode == 1
    assert "2 passed, 2 failed" in failed.stdout
    assert "needle" in failed.stdout and "test_crash.py" in failed.stdout


def test_forked_files_see_the_import_path_of_a_fresh_interpreter(tmp_path: Path) -> None:
    (tmp_path / "test_path.py").write_text(
        "import os, sys\n"
        f"ROOT = {str(ROOT)!r}\n"
        "def test_path():\n"
        "    api = os.path.join(ROOT, 'services', 'api')\n"
        "    assert os.getcwd() == ROOT\n"
        "    assert [p for p in sys.path if p in (ROOT, api)][:2] == [ROOT, api]\n"
        "    assert os.path.join(ROOT, 'scripts') not in sys.path\n"
        "    assert os.environ['PYTHONPATH'].split(os.pathsep)[0] == api\n")
    for mode in ([], ["--spawn"]):
        result = _run(str(tmp_path), *mode)
        assert result.returncode == 0, result.stdout


def test_the_preloading_parent_holds_no_repository_module() -> None:
    code = ("import sys; sys.path[:0] = ['services/api', '.']\n"
            "from scripts import run_pytest_files as r\n"
            "r.preload()\n"
            "print([n for n, m in sys.modules.items() if str(r.ROOT) in str(getattr(m, '__file__', None))\n"
            "       and 'site-packages' not in str(m.__file__) and n not in ('scripts', 'scripts.run_pytest_files')])")
    out = subprocess.run([sys.executable, "-c", code], cwd=run_pytest_files.ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
