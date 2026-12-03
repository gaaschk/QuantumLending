from pathlib import Path

from fastapi.testclient import TestClient

from app import frontend
from app.main import app


def test_public_shell_and_assets_use_one_versioned_module_graph(monkeypatch):
    monkeypatch.setattr(frontend, "ROOT", Path("/opt/quantumlending/releases/v1.7.3"))
    client = TestClient(app)
    shell = client.get("/")
    assert shell.status_code == 200
    assert "no-cache" in shell.headers["Cache-Control"]
    assert shell.headers["CDN-Cache-Control"] == "no-store"
    assert 'aria-label="App version">v1.7.3</span>' in shell.text
    prefix = frontend.ASSET_PREFIX
    assert f'src="{prefix}/app.js"' in shell.text
    assert f'href="{prefix}/styles.css"' in shell.text

    for name in frontend.ASSET_NAMES:
        fresh = client.get(f"{prefix}/{name}")
        assert fresh.status_code == 200
        assert "immutable" in fresh.headers["Cache-Control"]
        legacy = client.get(f"/{name}")
        assert legacy.content == fresh.content
        assert legacy.headers["CDN-Cache-Control"] == "no-store"
    assert client.get(f"{prefix}/unlisted.txt").status_code == 404
    assert "formatAuditEntryDetail(e)" in client.get(f"{prefix}/audit.js").text
    assert "formatAuditEntryDetail(e)" in client.get(f"{prefix}/dashboard.js").text


def test_changing_a_child_module_changes_the_entire_asset_namespace(tmp_path):
    for name in frontend.ASSET_NAMES:
        (tmp_path / name).write_bytes((frontend.STATIC / name).read_bytes())
    old_prefix = frontend.asset_prefix(tmp_path)
    assert old_prefix == frontend.ASSET_PREFIX
    with (tmp_path / "audit.js").open("ab") as module:
        module.write(b"\n// next release")
    assert frontend.asset_prefix(tmp_path) != old_prefix
