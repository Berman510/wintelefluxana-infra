#!/usr/bin/env python3
"""Dependency-free checks for the public document root (site/).

- Only allowlisted, non-hidden, non-symlinked files (same rules the publisher uses).
- Local links and anchors resolve; external links are HTTPS.
- Content works under the production CSP: no inline scripts, inline styles or event handlers,
  no external scripts, styles, images or fonts.
- SVGs contain no scripts, event handlers, foreignObject or external references.
- Canonical URLs point at the production hostname; no obvious secrets or private addresses.
"""
from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_manifest  # noqa: E402
from wtfa_common import HOSTNAME, GuardError  # noqa: E402

SECRET_PATTERNS = [re.compile(p) for p in (
    r"AKIA[0-9A-Z]{16}", r"ASIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b(?:10|127)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", r"\b192\.168\.\d{1,3}\.\d{1,3}\b",
    r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b", r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}")]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[tuple[str, str, str, str]] = []
        self.errors: list[str] = []
        self.canonical: str | None = None
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            if a["id"] in self.ids:
                self.errors.append(f"Duplicate id: {a['id']}")
            self.ids.add(a["id"])
        for name in a:
            if name.startswith("on"):
                self.errors.append(f"Inline event handler {name} on <{tag}> (blocked by CSP)")
        if "style" in a:
            self.errors.append(f"Inline style attribute on <{tag}> (blocked by CSP)")
        if tag == "style":
            self.errors.append("Inline <style> block (blocked by CSP)")
        if tag == "script":
            if not a.get("src"):
                self.errors.append("Inline <script> (blocked by CSP)")
            self._in_script = True
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "a" and a.get("target") == "_blank" and "noopener" not in (a.get("rel") or ""):
            self.errors.append("target=_blank link without rel=noopener")
        for key in ("href", "src"):
            if key in a:
                self.links.append((tag, key, a[key] or "", (a.get("rel") or "").lower()))

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False


def check_html(path: Path, root: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    p = Page()
    p.feed(text)
    errors = [f"{path.name}: {e}" for e in p.errors]
    for tag, key, link, rel in p.links:
        u = urlsplit(link)
        if u.scheme.lower() in ("javascript", "data", "vbscript", "file"):
            errors.append(f"{path.name}: unsafe URL {link}")
            continue
        if u.scheme or u.netloc:
            if u.scheme != "https":
                errors.append(f"{path.name}: non-HTTPS link {link}")
            # CSP only allows same-origin subresources; external ones would silently break.
            loads = tag in ("script", "img", "iframe", "source", "video", "audio", "embed", "object") or (
                tag == "link" and any(r in rel.split() for r in ("stylesheet", "icon", "preload", "modulepreload", "manifest")))
            if loads:
                errors.append(f"{path.name}: external subresource {link}")
            continue
        if not u.path:
            if u.fragment and u.fragment not in p.ids:
                errors.append(f"{path.name}: missing anchor #{u.fragment}")
            continue
        target = (root / unquote(u.path).lstrip("/")).resolve()
        if not target.is_relative_to(root.resolve()):
            errors.append(f"{path.name}: path escapes site/: {link}")
            continue
        if target.is_dir():
            target /= "index.html"
        if not target.is_file():
            errors.append(f"{path.name}: missing local asset {link}")
    if path.name == "index.html" and p.canonical != f"https://{HOSTNAME}/":
        errors.append(f"index.html: canonical URL must be https://{HOSTNAME}/")
    return errors


def check_svg(path: Path) -> list[str]:
    errors = []
    tree = ET.parse(path)
    for el in tree.iter():
        tag = el.tag.split("}")[-1]
        if tag in ("script", "foreignObject"):
            errors.append(f"{path.name}: <{tag}> is not allowed in SVG")
        for name, value in el.attrib.items():
            local = name.split("}")[-1]
            if local.startswith("on"):
                errors.append(f"{path.name}: event handler {local} in SVG")
            if local == "href" and not value.startswith("#"):
                errors.append(f"{path.name}: external reference {value} in SVG")
    return errors


def check(root: Path) -> list[str]:
    root = Path(root)
    try:
        entries = site_manifest.build(root)
    except GuardError as e:
        return [str(e)]
    errors: list[str] = []
    for e in entries:
        path = Path(e["path"])
        if path.suffix == ".html":
            errors += check_html(path, root)
        elif path.suffix == ".svg":
            errors += check_svg(path)
        elif path.suffix == ".xml":
            ET.parse(path)
        if path.suffix in (".html", ".css", ".js", ".svg", ".txt", ".xml"):
            text = path.read_text(encoding="utf-8")
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    errors.append(f"{e['key']}: matches sensitive pattern {pat.pattern}")
            # XML namespace URIs (xmlns="http://...") are identifiers, not links.
            if re.search(r'(?<!xmlns=")(?<!xmlns:xlink=")http://', text):
                errors.append(f"{e['key']}: contains an http:// URL")
    for required in ("index.html", "404.html", "robots.txt", "sitemap.xml"):
        if not (root / required).is_file():
            errors.append(f"Missing {required}")
    return errors


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0]) if argv else Path(__file__).resolve().parents[1] / "site"
    errors = check(root)
    if errors:
        print("Static site checks failed:\n" + "\n".join(f"- {e}" for e in errors), file=sys.stderr)
        return 1
    print("Static site checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
