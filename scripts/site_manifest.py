#!/usr/bin/env python3
"""Build the publish manifest for site/: the only files that may be uploaded, with hashes and headers.

Fails on symlinks, hidden files, unexpected extensions, unsafe names, oversized files or anything that
resolves outside site/. The manifest (deploy-manifest.json) is uploaded last and lets the smoke test prove
which revision is live.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path

from wtfa_common import MANIFEST_KEY, GuardError, require

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".xml": "application/xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}
CACHE_HTML = "public, max-age=60"
CACHE_ASSET = "public, max-age=300"
CACHE_MANIFEST = "no-cache"
MAX_FILE_BYTES = 5 * 1024 * 1024
SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
DEFAULT_ROOT = Path(__file__).resolve().parents[1] / "site"


def build(root: Path = DEFAULT_ROOT) -> list[dict]:
    root = Path(root)
    require(root.is_dir() and not root.is_symlink(), f"Site root {root} is missing or a symlink.")
    real_root = root.resolve()
    entries = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        require(not path.is_symlink(), f"Symlink in public root: {rel.as_posix()}")
        require(path.resolve().is_relative_to(real_root), f"Path escapes site/: {rel.as_posix()}")
        if path.is_dir():
            continue
        require(path.is_file(), f"Not a regular file: {rel.as_posix()}")
        parts = rel.parts
        require(all(SAFE_NAME.match(p) for p in parts), f"Unexpected or hidden file name: {rel.as_posix()}")
        require(path.suffix.lower() in CONTENT_TYPES, f"Unexpected file type in site/: {rel.as_posix()}")
        require(rel.as_posix() != MANIFEST_KEY, f"{MANIFEST_KEY} is generated at publish time.")
        data = path.read_bytes()
        require(len(data) <= MAX_FILE_BYTES, f"File too large for this site: {rel.as_posix()}")
        digest = hashlib.sha256(data)
        entries.append({
            "key": rel.as_posix(),
            "path": str(path),
            "sha256": digest.hexdigest(),
            "sha256_b64": base64.b64encode(digest.digest()).decode(),
            "size": len(data),
            "content_type": CONTENT_TYPES[path.suffix.lower()],
            "cache_control": CACHE_HTML if path.suffix.lower() == ".html" else CACHE_ASSET,
        })
    require(any(e["key"] == "index.html" for e in entries), "site/index.html is missing.")
    require(any(e["key"] == "404.html" for e in entries), "site/404.html is missing.")
    return entries


def upload_order(entries: list[dict]) -> list[dict]:
    """Assets first, then HTML pages, index.html last: new pages never reference assets not yet uploaded."""
    def rank(e: dict) -> tuple:
        is_html = e["key"].endswith(".html")
        return (is_html, e["key"] == "index.html", e["key"])
    return sorted(entries, key=rank)


def manifest_document(entries: list[dict], revision: str) -> dict:
    require(bool(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision or "")), "Revision must be a full git SHA.")
    return {"schema": 1, "revision": revision,
            "files": {e["key"]: {"sha256": e["sha256"], "size": e["size"]} for e in entries}}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        entries = build(Path(argv[0]) if argv else DEFAULT_ROOT)
    except GuardError as e:
        print(f"Site manifest check failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps([{k: e[k] for k in ("key", "sha256", "size")} for e in entries], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
