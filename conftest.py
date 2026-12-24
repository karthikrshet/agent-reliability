"""Shared pytest configuration for Agent Reliability Lab test suites."""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest

# The output of the command line must not depend on the size of the terminal
os.environ["COLUMNS"] = "200"
os.environ["NO_COLOR"] = "1"
os.environ.pop("FORCE_COLOR", None)
# The server opens its database when it is imported. Tests must not use the one of a developer.
_DATABASE = tempfile.TemporaryDirectory(prefix="arl-tests-", ignore_cleanup_errors=True)
os.environ["DATABASE_URL"] = os.getenv(
    "ARL_TEST_POSTGRES_URL", f"sqlite+aiosqlite:///{Path(_DATABASE.name).as_posix()}/test.db"
)

# Ensure all workspace packages, adapters, environments, and apps are on sys.path
_REPO_ROOT = Path(__file__).resolve().parent
for _pattern in ("packages/*/src", "adapters/*/src", "apps/*/src", "environments/*/src"):
    for _src_dir in sorted(_REPO_ROOT.glob(_pattern)):
        if "dashboard" in _src_dir.parts:
            continue
        _str_path = str(_src_dir)
        if _str_path not in sys.path:
            sys.path.insert(0, _str_path)

if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def pytest_configure(config: pytest.Config) -> None:
    """Register custom marks to suppress PytestUnknownMarkWarning."""
    config.addinivalue_line("markers", "unit: fast unit tests (no I/O, no network)")
    config.addinivalue_line("markers", "integration: tests requiring external services")
    config.addinivalue_line("markers", "e2e: full end-to-end scenario execution tests")
    config.addinivalue_line("markers", "slow: tests that take more than 1 second")


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty current directory, so that a test never writes runs into the repository."""
    monkeypatch.chdir(tmp_path)
    for name in ("ARL_ENVIRONMENT", "ARL_ALLOW_LOCALHOST_TARGETS"):
        monkeypatch.setenv(name, "")  # --allow-local sets them, this puts them back afterwards
        monkeypatch.delenv(name)
    return tmp_path


@pytest.fixture
def scenario_file() -> Callable[[str], Path]:
    """Finds the file of a scenario by a part of its name."""

    def find(name: str) -> Path:
        (found,) = (_REPO_ROOT / "scenarios").rglob(f"*{name}*.yaml")
        return found

    return find
