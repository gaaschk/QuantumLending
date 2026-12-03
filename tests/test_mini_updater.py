from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest


@pytest.fixture
def updater():
    script = Path(__file__).resolve().parents[1] / "scripts/update-release"
    return runpy.run_path(str(script))["confirm_safe_restart"]


def test_postgres_release_does_not_require_empty_portfolio(updater, monkeypatch):
    monkeypatch.setitem(updater.__globals__, "sys", SimpleNamespace(
        stdin=SimpleNamespace(isatty=lambda: False),
    ))
    updater({"status": "ok", "db": "ok", "lending_storage": "postgresql"})


def test_legacy_release_still_fails_closed_without_confirmation(updater, monkeypatch):
    monkeypatch.setitem(updater.__globals__, "sys", SimpleNamespace(
        stdin=SimpleNamespace(isatty=lambda: False),
    ))
    with pytest.raises(RuntimeError, match="Rerun with ssh -t"):
        updater({"status": "ok", "db": "ok"})
    with pytest.raises(RuntimeError, match="nonzero or incomplete"):
        updater({"status": "ok", "db": "ok", "loans": 1})


def test_legacy_cutover_requires_fresh_confirmation(updater, monkeypatch):
    health = {"status": "ok", "db": "ok"}
    monkeypatch.setitem(updater.__globals__, "sys", SimpleNamespace(
        stdin=SimpleNamespace(isatty=lambda: True),
    ))
    monkeypatch.setitem(updater.__globals__, "health", lambda: health)
    monkeypatch.setattr("builtins.input", lambda _: "EMPTY")
    updater(health)
    monkeypatch.setattr("builtins.input", lambda _: "")
    with pytest.raises(RuntimeError, match="not confirmed"):
        updater(health)
