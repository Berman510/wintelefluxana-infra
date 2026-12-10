#!/usr/bin/env python3
"""Verify the live site serves exactly the published revision, with the expected security behaviour.

Checks every manifest file by SHA-256 over HTTPS, the deployed revision, the HTTP->HTTPS redirect,
the security response headers and the custom 404 page.

Usage: smoke_test.py [--base-url https://wtfa.bermanoc.net] MANIFEST_JSON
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

from wtfa_common import EXPECTED_HEADERS, HOSTNAME, MANIFEST_KEY, GuardError, require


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


def verify(base_url: str, manifest: dict, fetch: Fetch = http_fetch, http_url: str | None = None) -> list[str]:
    base = base_url.rstrip("/")
    results = []
    files = manifest["files"]

    for key, meta in sorted(files.items()):
        url = f"{base}/" if key == "index.html" else f"{base}/{key}"
        r = fetch(url)
        require(r.status == 200, f"{url} returned HTTP {r.status}.")
        require(hashlib.sha256(r.body).hexdigest() == meta["sha256"], f"{url} does not match the published file.")
        if key == "index.html":
            check_headers(r, url)
    results.append(f"{len(files)} files match the published SHA-256 hashes.")

    r = fetch(f"{base}/{MANIFEST_KEY}")
    require(r.status == 200, f"{MANIFEST_KEY} returned HTTP {r.status}.")
    live = json.loads(r.body or b"{}")
    require(live.get("revision") == manifest["revision"],
            f"Live revision {live.get('revision')!r} is not the published revision {manifest['revision']!r}.")
    results.append(f"Live revision is {manifest['revision']}.")

    missing = f"{base}/wtfa-smoke-{secrets.token_hex(6)}"
    r = fetch(missing)
    require(r.status == 404, f"Missing page returned HTTP {r.status}, expected 404.")
    require(hashlib.sha256(r.body).hexdigest() == files["404.html"]["sha256"], "Missing page is not the custom 404.")
    results.append("Unknown paths return the custom 404 page.")

    insecure = http_url or base.replace("https://", "http://", 1)
    r = fetch(f"{insecure}/")
    location = r.headers.get("location", "")
    require(r.status in (301, 308) and location == f"{base}/", f"HTTP is not redirected to HTTPS ({r.status} {location!r}).")
    results.append("HTTP redirects to HTTPS.")
    return results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("manifest")
    p.add_argument("--base-url", default=f"https://{HOSTNAME}")
    a = p.parse_args(argv)
    try:
        with open(a.manifest, encoding="utf-8") as fh:
            for line in verify(a.base_url, json.load(fh)):
                print(line)
    except (GuardError, OSError, ValueError) as e:
        print(f"Smoke test failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
