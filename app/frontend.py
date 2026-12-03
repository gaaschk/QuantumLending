"""Release identity and cache-safe URLs for the browser shell."""

import re
from hashlib import sha256
from pathlib import Path

from fastapi.responses import FileResponse, HTMLResponse


ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
ASSET_NAMES = (
    "styles.css", "app.js", "auth-ui.js", "users.js", "dashboard.js",
    "applications.js", "loans.js", "loan.js", "audit.js",
)


def release_label(root: Path) -> str:
    if root.parent.name == "releases":
        if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", root.name):
            return root.name
        if re.fullmatch(r"[a-f0-9]{40}", root.name):
            return f"Build {root.name[:8]}"
    return "Development build"


def asset_prefix(directory: Path) -> str:
    digest = sha256()
    for name in ASSET_NAMES:
        digest.update(name.encode("ascii") + b"\x00")
        digest.update(sha256((directory / name).read_bytes()).digest())
    return f"/assets/{digest.hexdigest()[:24]}"


ASSET_PREFIX = asset_prefix(STATIC)
PUBLIC_ASSETS = {
    "/": "index.html",
    **{f"/{name}": name for name in ASSET_NAMES},
    **{f"{ASSET_PREFIX}/{name}": name for name in ASSET_NAMES},
}
REVALIDATE = {"Cache-Control": "no-cache, max-age=0, must-revalidate",
              "CDN-Cache-Control": "no-store"}


def render_shell():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        html.replace("__QL_ASSET_PREFIX__", ASSET_PREFIX)
            .replace("__QL_RELEASE__", release_label(ROOT)),
        headers=REVALIDATE,
    )


def static_asset(url: str, name: str):
    headers = {"Cache-Control": "public, max-age=31536000, immutable"} if (
        url.startswith(f"{ASSET_PREFIX}/")
    ) else REVALIDATE

    def serve():
        return FileResponse(STATIC / name, headers=headers)
    return serve
