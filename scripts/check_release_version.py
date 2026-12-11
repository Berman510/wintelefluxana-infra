#!/usr/bin/env python3
"""Keep the application version shown on the website equal to the latest published release.

The site shows the version in elements marked data-release="version" (text, or the content attribute of a
<meta>). This compares them with the latest release of the application repository, found by following
https://github.com/<repo>/releases/latest (no API call, no token).

  python3 scripts/check_release_version.py           # exit 1 when the site is behind (CI, weekly schedule)
  python3 scripts/check_release_version.py --write   # update every marker to the latest release
  python3 scripts/check_release_version.py --offline # only check that the markers agree (no network)
"""
from __future__ import annotations

import argparse
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "Berman510/wintelefluxana"
SITE = Path(__file__).resolve().parents[1] / "site"
TEXT_MARKER = re.compile(r'(data-release="version">v?)(\d+\.\d+\.\d+)(<)')
META_MARKER = re.compile(r'(content=")(\d+\.\d+\.\d+)("\s+data-release="version")')
TAG = re.compile(r"/releases/tag/v?(\d+\.\d+\.\d+)$")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def latest_release(repo: str = REPO, opener=None) -> str:
    opener = opener or urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(f"https://github.com/{repo}/releases/latest", method="HEAD",
                                 headers={"User-Agent": "wtfa-site-release-check"})
    try:
        resp = opener.open(req, timeout=20)
        location = resp.headers.get("Location", "")
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            raise
        location = e.headers.get("Location", "")
    m = TAG.search(location)
    if not m:
        raise RuntimeError(f"Could not read the latest release from the redirect: {location!r}")
    return m.group(1)


def markers(site: Path = SITE) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for page in sorted(site.glob("*.html")):
        text = page.read_text(encoding="utf-8")
        versions = {m.group(2) for m in TEXT_MARKER.finditer(text)} | {m.group(2) for m in META_MARKER.finditer(text)}
        if versions:
            found[page.name] = versions
    return found


def write(version: str, site: Path = SITE) -> list[str]:
    changed = []
    for page in sorted(site.glob("*.html")):
        text = page.read_text(encoding="utf-8")
        new = TEXT_MARKER.sub(lambda m: m.group(1) + version + m.group(3), text)
        new = META_MARKER.sub(lambda m: m.group(1) + version + m.group(3), new)
        if new != text:
            page.write_text(new, encoding="utf-8", newline="\n")
            changed.append(page.name)
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args(argv)
    shown = set().union(*markers().values()) if markers() else set()
    if not shown:
        print("No release version markers found on the site.", file=sys.stderr)
        return 1
    if len(shown) > 1:
        print(f"Release version markers disagree: {sorted(shown)}", file=sys.stderr)
        if not a.write:
            return 1
    if a.offline:
        print(f"Site shows release {shown.pop()} consistently.")
        return 0
    latest = latest_release()
    if a.write:
        changed = write(latest)
        print(f"Set the release version to {latest} in: {', '.join(changed) or 'nothing (already current)'}")
        return 0
    if shown != {latest}:
        print(f"The site shows release {sorted(shown)[0]} but the latest release is {latest}. Run "
              "python3 scripts/check_release_version.py --write and review the release notes against "
              "docs/website-content.md.", file=sys.stderr)
        return 1
    print(f"Site shows the latest release, {latest}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
