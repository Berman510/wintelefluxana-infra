#!/usr/bin/env python3
"""Compare the application version the website is verified against with the latest published release.

The site shows the version in elements marked data-release="version" (text, or the content attribute of a
<meta>). They must equal the version recorded in content/app-content.lock.json: the release the site's content
was verified against (by tools/site-sync, or by hand). This compares that with the latest release of the
application repository, found by following https://github.com/<repo>/releases/latest (no token).

When the site is behind, it also lists which pages may need review: the application files that changed between
the release the site shows and the latest one (GitHub's public compare API, unauthenticated, read-only), matched
against the source map in docs/website-content.md. The list is a reading aid; the exit code does not depend on it.

  python3 scripts/check_release_version.py           # exit 1 when the site is behind (CI, daily schedule)
  python3 scripts/check_release_version.py --write   # set every marker to the verified version in the lock
  python3 scripts/check_release_version.py --offline # markers agree with each other and the lock (no network)
  python3 scripts/check_release_version.py --changes 1.11.0 1.12.1   # only list the pages to review
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "Berman510/wintelefluxana"
SITE = Path(__file__).resolve().parents[1] / "site"
CONTENT_DOC = Path(__file__).resolve().parents[1] / "docs" / "website-content.md"
LOCK = Path(__file__).resolve().parents[1] / "content" / "app-content.lock.json"


def verified_version(lock: Path = LOCK) -> str:
    """The application version the website content is verified against."""
    return json.loads(lock.read_text(encoding="utf-8"))["app_version"]
TEXT_MARKER = re.compile(r'(data-release="version">v?)(\d+\.\d+\.\d+)(<)')
META_MARKER = re.compile(r'(content=")(\d+\.\d+\.\d+)("\s+data-release="version")')
# Release files that carry the version in their name: .../releases/download/v2.1.1/wintelefluxana-2.1.1.msi
FILE_LINK = re.compile(r'(/releases/download/v)(\d+\.\d+\.\d+)(/wintelefluxana-)(\d+\.\d+\.\d+)(?=\.(?:msi|zip)\b)')


def set_markers(text: str, version: str) -> str:
    """The page text with every version marker and versioned release link set to this version."""
    for pattern in (TEXT_MARKER, META_MARKER):
        text = pattern.sub(lambda m: m.group(1) + version + m.group(3), text)
    return FILE_LINK.sub(lambda m: m.group(1) + version + m.group(3) + version, text)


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


def source_map(doc: Path = CONTENT_DOC) -> dict[str, list[str]]:
    """Page -> application paths or glob patterns, from the source map table in docs/website-content.md."""
    pages: dict[str, list[str]] = {}
    for line in doc.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or not re.fullmatch(r"`[\w.-]+\.html`", cells[0]):
            continue
        pages[cells[0].strip("`")] = re.findall(r"`([^`\s]+)`", cells[1])
    return pages


def changed_files(old: str, new: str, repo: str = REPO, opener=None) -> list[str]:
    """Application files changed between two release tags (public compare API, no token; renames count twice)."""
    opener = opener or urllib.request.build_opener()
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/compare/v{old}...v{new}",
                                 headers={"User-Agent": "wtfa-site-release-check",
                                          "Accept": "application/vnd.github+json"})
    with opener.open(req, timeout=30) as resp:
        data = json.load(resp)
    files: list[str] = []
    for f in data.get("files") or []:
        for key in ("filename", "previous_filename"):
            if f.get(key) and f[key] not in files:
                files.append(f[key])
    return files


def pages_to_review(changed: list[str], smap: dict[str, list[str]]) -> dict[str, list[str]]:
    """Page -> the changed application files it depends on (exact paths or glob patterns)."""
    out: dict[str, list[str]] = {}
    for page, patterns in smap.items():
        hits = [f for f in changed if any(fnmatch.fnmatchcase(f, p) for p in patterns)]
        if hits:
            out[page] = hits
    return out


def report_changes(old: str, new: str, opener=None, doc: Path = CONTENT_DOC) -> str:
    """Readable list of the pages to review for a release update. Never raises for network or API errors."""
    try:
        changed = changed_files(old, new, opener=opener)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return f"Could not list the application changes {old} -> {new} ({e}); diff them by hand (docs/website-content.md)."
    smap = source_map(doc)
    review = pages_to_review(changed, smap)
    mapped = {f for files in review.values() for f in files}
    lines = [f"Application changes {old} -> {new}: {len(changed)} files. Pages to review (docs/website-content.md source map):"]
    lines += [f"  {page}: {', '.join(files)}" for page, files in review.items()] or ["  none"]
    unmapped = [f for f in changed if f not in mapped and (f == "README.md" or f.startswith(("docs/", "src/")))]
    if unmapped:
        lines.append(f"Changed docs and sources no page maps: {', '.join(unmapped)}")
    return "\n".join(lines)


def markers(site: Path = SITE) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for page in sorted(site.glob("*.html")):
        text = page.read_text(encoding="utf-8")
        versions = {m.group(2) for m in TEXT_MARKER.finditer(text)} | {m.group(2) for m in META_MARKER.finditer(text)}
        versions |= {m.group(g) for m in FILE_LINK.finditer(text) for g in (2, 4)}
        if versions:
            found[page.name] = versions
    return found


def write(version: str, site: Path = SITE) -> list[str]:
    changed = []
    for page in sorted(site.glob("*.html")):
        text = page.read_text(encoding="utf-8")
        new = set_markers(text, version)
        if new != text:
            page.write_text(new, encoding="utf-8", newline="\n")
            changed.append(page.name)
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--changes", nargs=2, metavar=("OLD", "NEW"), help="only list the pages to review between two releases")
    a = ap.parse_args(argv)
    if a.changes:
        print(report_changes(*(v.lstrip("v") for v in a.changes)))
        return 0
    shown = set().union(*markers().values()) if markers() else set()
    if not shown:
        print("No release version markers found on the site.", file=sys.stderr)
        return 1
    if len(shown) > 1:
        print(f"Release version markers disagree: {sorted(shown)}", file=sys.stderr)
        if not a.write:
            return 1
    verified = verified_version()
    if a.write:
        changed = write(verified)
        print(f"Set the release version to the verified {verified} in: {', '.join(changed) or 'nothing (already current)'}")
        return 0
    if shown != {verified}:
        print(f"The site shows release {sorted(shown)} but its content is verified against {verified} "
              "(content/app-content.lock.json). Run python3 scripts/check_release_version.py --write.", file=sys.stderr)
        return 1
    if a.offline:
        print(f"Site shows release {verified} consistently, the version its content is verified against.")
        return 0
    latest = latest_release()
    if verified != latest:
        print(f"The site's content is verified against {verified}; the latest release is {latest}. The content sync "
              "(.github/workflows/site-sync.yml) opens a pull request when the release publishes website content; "
              "otherwise update the pages by hand (docs/website-content.md).", file=sys.stderr)
        print(report_changes(verified, latest))
        return 1
    print(f"Site content is verified against the latest release, {latest}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
