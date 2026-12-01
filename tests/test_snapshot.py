"""Snapshot persistence: saved on shutdown, never on startup; roundtrip works."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app import clock
from app.snapshot import SNAPSHOT_FILE, load_snapshot, save_snapshot
from app.models import Borrower, StoreIndex


def test_snapshot_roundtrip(tmp_path: Path):
    store = StoreIndex()
    store.add(Borrower(id="brw_snap", first_name="Snap", last_name="Shot",
                       credit_score=700))
    path = save_snapshot(store, tmp_path)
    assert path is not None
    assert path.name == SNAPSHOT_FILE
    assert path.exists()

    restored = load_snapshot(tmp_path)
    assert restored is not None
    assert restored.borrowers[0].id == "brw_snap"
    assert restored.borrowers[0].first_name == "Snap"


def test_snapshot_saved_on_shutdown_not_startup(tmp_path: Path, monkeypatch):
    """The fix: with LOS_SNAPSHOT=1, no file is written at startup; it is
    written when the app shuts down (lifespan exits)."""
    import app.main as main

    monkeypatch.setenv("LOS_SNAPSHOT", "1")
    monkeypatch.setattr(main, "_DATA_DIR", tmp_path)
    clock.set_today(date(2026, 5, 1))
    try:
        with TestClient(main.app) as client:
            snapshot_path = tmp_path / SNAPSHOT_FILE
            # During startup/lifespan-enter, nothing has been saved yet.
            assert not snapshot_path.exists()

            r = client.post(
                "/api/v1/intake/borrowers",
                json={
                    "first_name": "Shut",
                    "last_name": "Down",
                    "email": "shutdown@example.com",
                    "dob": "2003-01-01",
                    "credit_score": 710,
                    "annual_income": "55000.00",
                },
            )
            assert r.status_code == 200, r.text
            # Even after writing data, no snapshot mid-run.
            assert not snapshot_path.exists()
            borrower_id = r.json()["id"]

        # TestClient context exited -> lifespan shutdown ran -> snapshot saved.
        assert snapshot_path.exists(), "snapshot should be saved at shutdown"
        content = snapshot_path.read_text(encoding="utf-8")
        assert borrower_id in content
    finally:
        clock.set_today(None)
