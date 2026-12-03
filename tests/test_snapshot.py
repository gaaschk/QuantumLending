"""Legacy demo snapshot format still round-trips for export tooling."""

from __future__ import annotations

from pathlib import Path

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
