#!/usr/bin/env python3
"""Verify the live site serves exactly the published revision, with the expected security behaviour.

Checks every manifest file over HTTPS by SHA-256, Content-Type and security response headers; the deployed
revision; the custom 404 page (body and headers); and the HTTP->HTTPS redirect.

Usage: smoke_test.py [--base-url https://wtfa.bermanoc.net] MANIFEST_JSON
       smoke_test.py --live [--from-repository]

--live alone checks the live site against the manifest it serves itself: that detects an inconsistent site,
not tampering, because whoever can change the files can change the manifest. --from-repository (weekly, no
AWS) adds provenance: the revision the live manifest names must be a commit in this checkout's history (the
weekly run checks out master), and the expected files and hashes are rebuilt from that commit's site/, so every
live file must match the repository, not just the manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import site_manifest
from site_manifest import CONTENT_TYPES
from wtfa_common import EXPECTED_HEADERS, HOSTNAME, MANIFEST_KEY, GuardError, require

MANIFEST_CONTENT_TYPE = "application/json"


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes


Fetch = Callable[[str], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - keep redirects visible to the caller
        return None


def content_provenance(revision: str, repo: str | Path = ".") -> str:
    """The application release and content snapshot the live revision's pages were verified against."""
    try:
        lock = json.loads(subprocess.run(["git", "-C", str(repo), "show", f"{revision}:content/app-content.lock.json"],
                                         check=True, capture_output=True, text=True).stdout)
    except (subprocess.CalledProcessError, ValueError):
        return "Live revision records no application content lock (published before tools/site-sync)."
    return (f"Live content is verified against wintelefluxana {lock['app_version']} ({lock['origin']}; "
            f"{lock['content_release']} from {lock['source_commit'] or 'an unresolved commit'}; "
            f"archive {lock['archive_sha256'] or 'none'}; content {lock['content_sha256']}).")


def http_fetch(url: str, timeout: float = 20) -> Response:
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "wtfa-deploy-smoke-test", "Accept-Encoding": "identity"})
    try:
        with opener.open(req, timeout=timeout) as r:
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, {k.lower(): v for k, v in e.headers.items()}, e.read() or b"")


def check_headers(resp: Response, what: str) -> None:
    for name, want in EXPECTED_HEADERS.items():
        got = resp.headers.get(name, "")
        if name == "strict-transport-security":
            require(want in got and "includesubdomains" not in got.lower(),
                    f"{what}: Strict-Transport-Security is {got!r}.")
        else:
            require(got == want, f"{what}: header {name} is {got!r}, expected {want!r}.")


def check_content_type(resp: Response, key: str, what: str) -> None:
    want = MANIFEST_CONTENT_TYPE if key == MANIFEST_KEY else CONTENT_TYPES["." + key.rsplit(".", 1)[-1].lower()]
    got = resp.headers.get("content-type", "")
    require(got == want, f"{what}: Content-Type is {got!r}, expected {want!r}.")


def verify(base_url: str, manifest: dict, fetch: Fetch = http_fetch, http_url: str | None = None) -> list[str]:
    base = base_url.rstrip("/")
    results = []
    files = manifest["files"]

    for key, meta in sorted(files.items()):
        url = f"{base}/" if key == "index.html" else f"{base}/{key}"
        r = fetch(url)
        require(r.status == 200, f"{url} returned HTTP {r.status}.")
        require(hashlib.sha256(r.body).hexdigest() == meta["sha256"], f"{url} does not match the published file.")
        check_content_type(r, key, url)
        check_headers(r, url)
    results.append(f"{len(files)} files match the published SHA-256 hashes, MIME types and security headers.")

    r = fetch(f"{base}/{MANIFEST_KEY}")
    require(r.status == 200, f"{MANIFEST_KEY} returned HTTP {r.status}.")
    check_content_type(r, MANIFEST_KEY, MANIFEST_KEY)
    check_headers(r, MANIFEST_KEY)
    live = json.loads(r.body or b"{}")
    require(live.get("revision") == manifest["revision"],
            f"Live revision {live.get('revision')!r} is not the published revision {manifest['revision']!r}.")
    results.append(f"Live revision is {manifest['revision']}.")

    missing = f"{base}/wtfa-smoke-{secrets.token_hex(6)}"
    r = fetch(missing)
    require(r.status == 404, f"Missing page returned HTTP {r.status}, expected 404.")
    require(hashlib.sha256(r.body).hexdigest() == files["404.html"]["sha256"], "Missing page is not the custom 404.")
    check_content_type(r, "404.html", missing)
    check_headers(r, missing)
    results.append("Unknown paths return the custom 404 page with the security headers.")

    insecure = http_url or base.replace("https://", "http://", 1)
    r = fetch(f"{insecure}/")
    location = r.headers.get("location", "")
    require(r.status in (301, 308) and location == f"{base}/", f"HTTP is not redirected to HTTPS ({r.status} {location!r}).")
    results.append("HTTP redirects to HTTPS.")
    return results


def repository_manifest(revision: str, repo: str | Path = ".") -> dict:
    """The manifest publish.py would have produced from `revision`, rebuilt from git, not from the website."""
    require(isinstance(revision, str) and bool(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision)),
            f"Live revision {revision!r} is not a full git commit ID.")
    ancestor = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", revision, "HEAD"],
                              capture_output=True)
    require(ancestor.returncode == 0, f"Live revision {revision} is not a commit in this repository's history.")
    archive = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", revision, "site"],
                             capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        return site_manifest.manifest_document(site_manifest.build(Path(tmp) / "site"), revision)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("manifest", nargs="?")
    p.add_argument("--base-url", default=f"https://{HOSTNAME}")
    p.add_argument("--live", action="store_true", help="use the live site's own deploy-manifest.json")
    p.add_argument("--from-repository", action="store_true",
                   help="with --live: expect the files of the commit the live manifest names, rebuilt from git")
    a = p.parse_args(argv)
    try:
        if a.live:
            r = http_fetch(f"{a.base_url.rstrip('/')}/{MANIFEST_KEY}")
            require(r.status == 200, f"{MANIFEST_KEY} returned HTTP {r.status}.")
            manifest = json.loads(r.body)
            if a.from_repository:
                expected = repository_manifest(manifest.get("revision"))
                require(manifest.get("files") == expected["files"],
                        f"The live manifest does not list exactly the files and hashes of commit "
                        f"{expected['revision']}'s site/.")
                manifest = expected
                print(f"Live revision {expected['revision']} is a commit on this branch; expecting its site/ files.")
                print(content_provenance(expected["revision"]))
        else:
            require(bool(a.manifest), "Give MANIFEST_JSON or --live.")
            with open(a.manifest, encoding="utf-8") as fh:
                manifest = json.load(fh)
        for line in verify(a.base_url, manifest):
            print(line)
    except (GuardError, OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as e:
        print(f"Smoke test failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
