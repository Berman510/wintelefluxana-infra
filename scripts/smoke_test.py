#!/usr/bin/env python3
"""Verify the live site serves exactly the published revision, with the expected security behaviour.

Checks every manifest file over HTTPS by SHA-256, Content-Type and security response headers; the deployed
revision; the custom 404 page (body and headers); and the HTTP->HTTPS redirect.

Usage: smoke_test.py [--base-url https://wtfa.bermanoc.net] MANIFEST_JSON
       smoke_test.py --live    # verify the live site against the manifest it publishes itself (weekly, no AWS)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("manifest", nargs="?")
    p.add_argument("--base-url", default=f"https://{HOSTNAME}")
    p.add_argument("--live", action="store_true", help="use the live site's own deploy-manifest.json")
    a = p.parse_args(argv)
    try:
        if a.live:
            r = http_fetch(f"{a.base_url.rstrip('/')}/{MANIFEST_KEY}")
            require(r.status == 200, f"{MANIFEST_KEY} returned HTTP {r.status}.")
            manifest = json.loads(r.body)
        else:
            require(bool(a.manifest), "Give MANIFEST_JSON or --live.")
            with open(a.manifest, encoding="utf-8") as fh:
                manifest = json.load(fh)
        for line in verify(a.base_url, manifest):
            print(line)
    except (GuardError, OSError, ValueError) as e:
        print(f"Smoke test failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
