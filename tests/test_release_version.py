import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_version.py"


@pytest.fixture
def repository(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    git("commit", "--allow-empty", "-qm", "Initial")

    def version(mode, run_id="123"):
        return subprocess.run(
            [sys.executable, str(SCRIPT), mode, git("rev-parse", "HEAD"), "--run-id", run_id],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )

    return git, version


def test_build_versions_increment_and_do_not_retag(repository):
    git, version = repository
    assert version("build").stdout.strip() == "v0.0.1"
    git("tag", "v0.0.1")
    assert version("build").stdout == "\n"
    git("commit", "--allow-empty", "-qm", "Next")
    assert version("build").stdout.strip() == "v0.0.2"


def test_release_bumps_retry_and_next_build(repository):
    git, version = repository
    for tag in ["v1.9.80", "v1.10.7", "v99.0.0-rc1"]:
        git("tag", tag)
    assert version("minor").stdout.strip() == "v1.11.0"
    assert version("major").stdout.strip() == "v2.0.0"
    git("tag", "-a", "v2.0.0", "-m", "QuantumLending release run 123")
    assert version("major").stdout.strip() == "v2.0.0"
    assert version("minor", "456").stdout.strip() == "v2.1.0"
    assert version("build").stdout == "\n"
    git("commit", "--allow-empty", "-qm", "Next")
    assert version("build").stdout.strip() == "v2.0.1"


def test_release_waits_for_current_main_build(repository):
    git, version = repository
    git("tag", "v1.0.1")
    git("commit", "--allow-empty", "-qm", "Next")
    result = version("minor")
    assert result.returncode != 0
    assert "no build tag yet" in result.stderr
