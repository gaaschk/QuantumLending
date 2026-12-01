"""Optional JSON snapshot persistence under data/ (gitignored).

``save`` writes the full StoreIndex as JSON (money as strings); ``load``
restores it. Snapshots are best-effort: any error is logged, never raised, so
a corrupt snapshot cannot take the demo down.
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.json import dumps
from app.models import StoreIndex

log = logging.getLogger("los.snapshot")

SNAPSHOT_FILE = "snapshot.json"


def save_snapshot(store: StoreIndex, data_dir: Path) -> Path | None:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / SNAPSHOT_FILE
        path.write_text(dumps(store.model_dump()), encoding="utf-8")
        return path
    except Exception:  # noqa: BLE001 - snapshots are best-effort
        log.exception("failed to save snapshot")
        return None


def load_snapshot(data_dir: Path) -> StoreIndex | None:
    path = data_dir / SNAPSHOT_FILE
    if not path.exists():
        return None
    try:
        return StoreIndex.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a corrupt snapshot must not block boot
        log.exception("failed to load snapshot from %s", path)
        return None
