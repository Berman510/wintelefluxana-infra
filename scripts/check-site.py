#!/usr/bin/env python3
"""Dependency-free checks for the public document root (site/).

- Only allowlisted, non-hidden, non-symlinked files (same rules the publisher uses).
- Local links and anchors resolve; external links are HTTPS. A link to a folder is accepted only for "/": the
  hosting serves index.html for the root alone, so /docs/ would be a 404 (link /docs/index.html).
- Content works under the production CSP: no inline scripts, inline styles or event handlers,
  no external scripts, styles, images or fonts.
- SVGs contain no scripts, event handlers, foreignObject or external references.
- Canonical URLs point at the production hostname; no obvious secrets or private addresses.
- Every indexable page: unique title and description, self-canonical URL, Open Graph and Twitter card metadata
  with a local social image, one <h1> and no skipped heading levels.
- Accessibility basics the browser audit found: images have alt, width and height; scrollable code blocks and
  tables are keyboard-focusable (tables as labelled regions); no empty table header cells.
- sitemap.xml lists exactly the indexable pages; robots.txt points to it; release-version markers agree;
  links to files of the newest release use the names a release publishes;
  every published file is referenced by a page (no stray publishable files).
"""
from __future__ import annotations

import posixpath
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import content_scan  # noqa: E402
import site_manifest  # noqa: E402
from wtfa_common import HOSTNAME, GuardError  # noqa: E402



class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self._in_title = False
        self.meta: dict[str, str] = {}
        self.headings: list[int] = []
        self.imgs: list[dict] = []
        self.sized: list[tuple[str, str, str]] = []
        self.a11y: list[str] = []
        self.region_labels: set[str] = set()
        self.release: list[str] = []
        self._th_text: list[str] | None = None
        self.ids: set[str] = set()
        self.links: list[tuple[str, str, str, str]] = []
        self.errors: list[str] = []
        self.canonical: str | None = None
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "meta" and a.get("content") is not None:
            key = a.get("property") or a.get("name")
            if key:
                self.meta[key] = a["content"]
        if "data-release" in a:
            if a.get("content") is not None:
                self.release.append(a["content"].strip())
            else:
                self._release_next = True
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        if tag == "img":
            self.imgs.append(a)
        if tag in ("img", "source") and a.get("width") and a.get("height"):
            self.sized.append((a.get("src") or (a.get("srcset") or " ").split()[0], a["width"], a["height"]))
        if tag == "pre" and a.get("tabindex") != "0":
            self.a11y.append("<pre> without tabindex=\"0\" (scrollable code must be keyboard-focusable)")
        if tag == "div" and "table-wrap" in (a.get("class") or "").split():
            if a.get("tabindex") != "0" or a.get("role") != "region" or not a.get("aria-label"):
                self.a11y.append("table-wrap needs tabindex=\"0\", role=\"region\" and an aria-label")
            elif a.get("aria-label") in self.region_labels:
                self.a11y.append(f"two scrollable regions share the label \"{a.get('aria-label')}\" (labels must be unique)")
            else:
                self.region_labels.add(a.get("aria-label"))
        if tag == "th":
            self._th_text = []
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
        for candidate in (a.get("srcset") or "").split(","):
            if candidate.strip():
                self.links.append((tag, "srcset", candidate.split()[0], ""))

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_script = False
        if tag == "title":
            self._in_title = False
        if tag == "th" and self._th_text is not None:
            if not "".join(self._th_text).strip():
                self.a11y.append("empty <th> (add text, visually hidden if needed)")
            self._th_text = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._th_text is not None:
            self._th_text.append(data)
        if self._release_next:
            self.release.append(data.strip())
            self._release_next = False

    _release_next = False


def image_size(path: Path) -> tuple[int, int] | None:
    """Pixel size of a PNG or WebP file, from its header; None for other formats."""
    data = path.read_bytes()[:40]
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8 ":
            return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
        if kind == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        if kind == b"VP8X":
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    return None


def local_path(link_path: str, page: str) -> str:
    """The site file a local link from this page names, as a path under site/ ("" or "../x" when it names none)."""
    path = unquote(link_path)
    if path == "/":
        return "index.html"
    base = "" if path.startswith("/") else posixpath.dirname(page)
    joined = posixpath.normpath(posixpath.join(base, path.lstrip("/")))
    return joined + "/" if path.endswith("/") and joined != "." else joined


def check_html(path: Path, root: Path, name: str) -> list[str]:
    """name: the page's path under site/, which is also how errors call it."""
    text = path.read_text(encoding="utf-8")
    p = Page()
    p.feed(text)
    errors = [f"{name}: {e}" for e in p.errors]
    for tag, key, link, rel in p.links:
        u = urlsplit(link)
        if u.scheme.lower() in ("javascript", "data", "vbscript", "file"):
            errors.append(f"{name}: unsafe URL {link}")
            continue
        if u.scheme or u.netloc:
            if u.scheme != "https":
                errors.append(f"{name}: non-HTTPS link {link}")
            # CSP only allows same-origin subresources; external ones would silently break.
            loads = tag in ("script", "img", "iframe", "source", "video", "audio", "embed", "object") or (
                tag == "link" and any(r in rel.split() for r in ("stylesheet", "icon", "preload", "modulepreload", "manifest")))
            if loads:
                errors.append(f"{name}: external subresource {link}")
            continue
        if not u.path:
            if u.fragment and u.fragment not in p.ids:
                errors.append(f"{name}: missing anchor #{u.fragment}")
            continue
        wanted = local_path(u.path, name)
        target = (root / wanted).resolve()
        if not target.is_relative_to(root.resolve()):
            errors.append(f"{name}: path escapes site/: {link}")
        elif target.is_dir():
            errors.append(f"{name}: link to a folder, which the hosting does not serve: {link} (link its index.html)")
        elif not target.is_file():
            errors.append(f"{name}: missing local asset {link}")
    if name == "index.html" and p.canonical != f"https://{HOSTNAME}/":
        errors.append(f"index.html: canonical URL must be https://{HOSTNAME}/")
    for img in p.imgs:
        if "alt" not in img:
            errors.append(f"{name}: <img src={img.get('src')}> without alt text")
        if not (img.get("width") and img.get("height")):
            errors.append(f"{name}: <img src={img.get('src')}> without width and height (layout shift)")
    for link, width, height in p.sized:
        file = root / unquote(urlsplit(link).path).lstrip("/")
        size = image_size(file) if link.startswith("/") and file.is_file() else None
        if size and (width, height) != tuple(map(str, size)):
            errors.append(f"{name}: {link} is {size[0]}x{size[1]} pixels, but the page says {width}x{height}")
    errors += [f"{name}: {e}" for e in sorted(set(p.a11y))]
    PAGES[name] = p
    return errors


PAGES: dict[str, "Page"] = {}
RELEASE_FILE = re.compile(r"/releases/download/v(\d+\.\d+\.\d+)/")
SEMVER = re.compile(r"^v?\d+\.\d+\.\d+$")
# Links to the newest release carry no version, only a file name, so a wrong name is a 404 nothing else would notice.
# These are the names a release publishes. The Linux package is published from the first release with LTFA on.
LATEST_FILE = re.compile(r"^https://github\.com/Berman510/wintelefluxana/releases/latest/download/([^?#]*)")
LATEST_NAMES = frozenset({"get.ps1", "wintelefluxana.zip", "wintelefluxana.zip.sha256",
                          "wintelefluxana-linux-x64.tar.gz", "wintelefluxana-linux-x64.tar.gz.sha256"})


def page_url(name: str) -> str:
    return f"https://{HOSTNAME}/" if name == "index.html" else f"https://{HOSTNAME}/{name}"


def check_site_wide(root: Path, entries: list[dict]) -> list[str]:
    errors: list[str] = []
    indexable = {n: p for n, p in PAGES.items() if n != "404.html"}
    titles: dict[str, str] = {}
    descriptions: dict[str, str] = {}
    for name, p in sorted(indexable.items()):
        title, desc = p.title.strip(), p.meta.get("description", "")
        if not title:
            errors.append(f"{name}: missing <title>")
        if not 50 <= len(desc) <= 170:
            errors.append(f"{name}: meta description must be 50-170 characters (has {len(desc)})")
        if title in titles:
            errors.append(f"{name}: title duplicates {titles[title]}")
        if desc in descriptions:
            errors.append(f"{name}: description duplicates {descriptions[desc]}")
        titles.setdefault(title, name)
        descriptions.setdefault(desc, name)
        if p.canonical != page_url(name):
            errors.append(f"{name}: canonical URL must be {page_url(name)}")
        for key in ("og:title", "og:description", "og:url", "og:image", "og:image:alt", "twitter:card"):
            if not p.meta.get(key):
                errors.append(f"{name}: missing {key} metadata")
        if p.meta.get("og:url") and p.meta["og:url"] != page_url(name):
            errors.append(f"{name}: og:url must be {page_url(name)}")
        image = p.meta.get("og:image", "")
        if image and not (image.startswith(f"https://{HOSTNAME}/") and (root / image.split(HOSTNAME + "/", 1)[1]).is_file()):
            errors.append(f"{name}: og:image must be a file on this site: {image}")
        if p.headings.count(1) != 1:
            errors.append(f"{name}: needs exactly one <h1> (has {p.headings.count(1)})")
        for prev, cur in zip(p.headings, p.headings[1:]):
            if cur > prev + 1:
                errors.append(f"{name}: heading level jumps from h{prev} to h{cur}")
                break
    try:
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = {e.text.strip() for e in ET.parse(root / "sitemap.xml").getroot().findall("s:url/s:loc", ns)}
        expected = {page_url(n) for n in indexable}
        for missing in sorted(expected - locs):
            errors.append(f"sitemap.xml: missing {missing}")
        for extra in sorted(locs - expected):
            errors.append(f"sitemap.xml: lists {extra}, which is not an indexable page")
    except (ET.ParseError, FileNotFoundError) as e:
        errors.append(f"sitemap.xml: {e}")
    robots = (root / "robots.txt").read_text(encoding="utf-8") if (root / "robots.txt").is_file() else ""
    if f"Sitemap: https://{HOSTNAME}/sitemap.xml" not in robots:
        errors.append("robots.txt must point to the sitemap")
    for name, p in sorted(PAGES.items()):
        for _, _, link, _ in p.links:
            latest = LATEST_FILE.match(link)
            if latest and latest.group(1) not in LATEST_NAMES:
                errors.append(f"{name}: no release file is called {latest.group(1)!r}: {link}")
    versions = {v.lstrip("v") for p in PAGES.values() for v in p.release}
    # A link to a release file with its version in the name must be of the release the site shows
    # (the Documentation pages are left out: release notes link the files of their own, older, release)
    versions |= {v for n, p in PAGES.items() if not n.startswith("docs/") for _, _, link, _ in p.links
                 for v in RELEASE_FILE.findall(link)}
    if len(versions) > 1:
        errors.append(f"Release version markers disagree: {sorted(versions)}")
    for v in versions:
        if not SEMVER.match(v):
            errors.append(f"Release version marker is not a version: {v!r}")
    # Every published file must be used: linked or loaded by a page, or a well-known file.
    referenced = {"index.html", "404.html", "robots.txt", "sitemap.xml"}
    for name, p in PAGES.items():
        for _, _, link, _ in p.links:
            u = urlsplit(link)
            if not (u.scheme or u.netloc) and u.path:
                referenced.add(local_path(u.path, name))
        image = p.meta.get("og:image", "")
        if image.startswith(f"https://{HOSTNAME}/"):
            referenced.add(image.split(HOSTNAME + "/", 1)[1])
    for e in entries:
        if e["key"].endswith(".css"):
            referenced |= {unquote(urlsplit(link).path).lstrip("/") for link in css_links(Path(e["path"]))}
    for name, p in PAGES.items():
        for _, _, link, _ in p.links:
            u = urlsplit(link)
            if u.scheme or u.netloc or not u.path or not u.fragment:
                continue
            target = local_path(u.path, name)
            if target in PAGES and u.fragment not in PAGES[target].ids:
                errors.append(f"{name}: link {link} points to a missing anchor in {target}")
    for e in entries:
        if e["key"] not in referenced:
            errors.append(f"{e['key']}: published but not referenced by any page")
    return errors


CSS_URL = re.compile(r"""url\(\s*['"]?([^'")\s]+)['"]?\s*\)""")


def css_links(path: Path) -> list[str]:
    return CSS_URL.findall(re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S))


def check_css(path: Path, root: Path) -> list[str]:
    """url() in a stylesheet: only root-relative files of this site (the CSP blocks everything else)."""
    errors = []
    for link in css_links(path):
        if not link.startswith("/") or link.startswith("//"):
            errors.append(f"{path.name}: url({link}) must be a root-relative file of this site")
        elif not (root / unquote(urlsplit(link).path).lstrip("/")).is_file():
            errors.append(f"{path.name}: missing local asset {link}")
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
    PAGES.clear()
    for e in entries:
        path = Path(e["path"])
        if path.suffix == ".html":
            errors += check_html(path, root, e["key"])
        elif path.suffix == ".css":
            errors += check_css(path, root)
        elif path.suffix == ".svg":
            errors += check_svg(path)
        elif path.suffix == ".xml":
            ET.parse(path)
    if not errors:
        errors += check_site_wide(root, entries)
    # The same final-content scan publish.py runs on the exact bytes it uploads (secrets, private data, images).
    errors += content_scan.scan_entries(entries)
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
    notice = content_scan.owner_notice(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    if notice:
        print(notice)
    return 0


if __name__ == "__main__":
    sys.exit(main())
