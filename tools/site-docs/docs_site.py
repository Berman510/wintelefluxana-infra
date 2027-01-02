"""The Documentation pages (/docs/) from the application's guides, and the links to them on the other pages.

Nothing here writes a file: tools/site-sync/site_sync.py asks for the planned pages, compares and writes them.
Shared head, header and footer come from tools/site-pages/pages.py.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "site-pages"))
import pages  # noqa: E402  (tools/site-pages/pages.py: this repository's own)

import docs_markdown as md  # noqa: E402
from docs_list import GROUPS, DocsError, Guide  # noqa: E402

REPO = "Berman510/wintelefluxana"
BLOB = f"https://github.com/{REPO}/blob/"
TREE = f"https://github.com/{REPO}/tree/"
# Hosts a guide may link to (https only, no user name or port). An address elsewhere is shown as text, not linked.
LINK_HOSTS = {"github.com", "www.hwinfo.com", "pawnio.eu", "semver.org", "cli.github.com"}
REPO_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")
UNTOUCHED = {"privacy.html", "404.html"}          # hand-written pages whose links are never rewritten
# Pictures that exist only for the Documentation pages; only these are removed when no page shows them any more.
OWN_PICTURE = re.compile(r"assets/img/doc-[a-z0-9-]+\.(?:png|webp)")
REVIEWED = "security/reviewed-images.json"
GITHUB_GUIDE = r'href="https://github\.com/Berman510/wintelefluxana/blob/(?:master|{tag})/docs/([a-z0-9][a-z0-9.-]*)\.md(#[^"]*)?"'
SITE_GUIDE = re.compile(r'href="/docs/([a-z0-9][a-z0-9.-]*)\.html(#[^"]*)?"')
NARROW = 520    # pictures no wider than this keep their own size
INDEX = "docs/index.html"


def _image_size():
    spec = importlib.util.spec_from_file_location("check_site", HERE.parents[1] / "scripts" / "check-site.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HERE.parents[1] / "scripts"))
    spec.loader.exec_module(module)
    return module.image_size


def page_of(name: str) -> str:
    return f"docs/{name}.html"


class Pictures:
    """The pictures already published on the site with a review of exactly their bytes. A guide's picture is shown only
    when one of them is the same file (by SHA-256): nothing from the application is copied into the site."""

    def __init__(self, root: Path):
        self.site = root / "site"
        self.size = _image_size()
        self.reviewed = json.loads((root / REVIEWED).read_text(encoding="utf-8"))["images"]
        self.by_hash: dict[str, str] = {}
        # The hand-written pages' own picture wins over a documentation-only copy of the same bytes, which can then go.
        for path in sorted(self.site.glob("assets/img/*.png"), key=lambda p: (p.name.startswith("doc-"), p.name)):
            key = path.relative_to(self.site).as_posix()
            digest = self.digest(key)
            if digest and digest not in self.by_hash:
                self.by_hash[digest] = key

    def digest(self, key: str) -> str | None:
        """The file's hash, if it has a review of exactly these bytes."""
        path = self.site / key
        if not path.is_file():
            return None
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return digest if self.reviewed.get(key, {}).get("sha256") == digest else None

    def find(self, digest: str) -> tuple[str, str, int, int] | None:
        """(the PNG to open, the file to show, its width, its height)."""
        png = self.by_hash.get(digest)
        if not png:
            return None
        size = self.size(self.site / png)
        stem = png.removesuffix(".png").removeprefix("assets/img/")
        for copy in (f"assets/img/{stem}.webp", f"assets/img/doc-{stem.removeprefix('doc-')}.webp"):
            if self.digest(copy) and self.size(self.site / copy) == size:      # a crop of the same name is another size
                return png, copy, *size
        return png, png, *size


class Builder:
    def __init__(self, root: Path, content: dict):
        self.root = root
        self.guides: list[Guide] = content["docs"]
        self.version: str = content["version"]
        self.tag = "v" + self.version
        self.hashes = {f["path"]: f["sha256"] for f in content["manifest"]["files"]}
        self.pictures = Pictures(root)
        self.tokens = {g.name: md.parse(content["markdown"][g.path]) for g in self.guides}
        self.anchors = {name: {md.anchor_id(h.anchor) for h in md.headings(t)} for name, t in self.tokens.items()}
        self.notes: list[str] = []

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # ------------------------------------------------------------ links and pictures

    def link(self, href: str, guide: Guide) -> str | None:
        """The address a guide's link gets on the site, or None to leave its text unlinked."""
        try:
            u = urlsplit(href)
        except ValueError:
            return None
        fragment = unquote(u.fragment)
        if u.scheme or u.netloc:
            if u.scheme != "https" or u.netloc not in LINK_HOSTS:
                self.note(f"{guide.path}: not linked (not an https address on an allowed host): {href[:120]}")
                return None
            for ref in ("master", self.tag):
                prefix = f"/{REPO}/blob/{ref}/docs/"
                if u.netloc == "github.com" and u.path.startswith(prefix) and u.path.endswith(".md"):
                    name = u.path[len(prefix):-3]
                    if name in self.anchors and (not fragment or fragment in self.anchors[name]):
                        return f"/{page_of(name)}" + (f"#{fragment}" if fragment else "")
            return href
        if not u.path:
            if fragment in self.anchors[guide.name]:
                return f"#{fragment}"
            self.note(f"{guide.path}: no heading for the link #{fragment}")
            return None
        path = unquote(u.path)
        target = posixpath.normpath(posixpath.join("docs", path))
        if path.startswith("/") or target in (".", "..") or target.startswith("../") or not REPO_PATH.match(target):
            self.note(f"{guide.path}: link leaves the repository: {href[:120]}")
            return None
        name = target[5:-3] if target.startswith("docs/") and target.endswith(".md") else None
        if name in self.anchors:
            if fragment and fragment not in self.anchors[name]:
                self.note(f"{guide.path}: no heading for the link {href}")
                fragment = ""
            return f"/{page_of(name)}" + (f"#{fragment}" if fragment else "")
        if target.startswith("docs/images/") and target in self.hashes:
            shown = self.pictures.find(self.hashes[target])
            if shown:
                return f"/{shown[0]}"
        if path.endswith("/"):
            return f"{TREE}{self.tag}/{target}"
        return f"{BLOB}{self.tag}/{target}" + (f"#{fragment}" if fragment else "")

    def image(self, src: str, alt: str, block: bool, guide: Guide) -> str:
        label = md.esc(alt or "Picture")
        try:
            u = urlsplit(src)
        except ValueError:
            return label
        target = posixpath.normpath(posixpath.join("docs", unquote(u.path)))
        if u.scheme or u.netloc or not target.startswith("docs/") or not REPO_PATH.match(target):
            self.note(f"{guide.path}: picture from outside the release, not shown: {src[:120]}")
            return f"<p>{label}</p>\n" if block else label
        digest = self.hashes.get(target)
        found = self.pictures.find(digest) if digest else None
        if not found:
            self.note(f"{guide.path}: picture `{target}` is not shown: " + (
                f"no reviewed file on this site has its bytes (sha256 {digest[:12]})" if digest else "it is not in the release's website content"))
            link = f'<a href="{md.esc(f"{BLOB}{self.tag}/{target}", True)}">Picture: {label}</a> (on GitHub)'
            return f'<p class="note">{link}</p>\n' if block else link
        png, shown, width, height = found
        img = (f'<img src="/{shown}" width="{width}" height="{height}" alt="{md.esc(alt or "Screenshot", True)}" '
               'loading="lazy" decoding="async">')
        if not block:
            return f'<a href="/{png}">{img}</a>'
        narrow = " narrow" if width <= NARROW else ""
        return (f'<figure class="shot{narrow}"><a href="/{png}" data-caption="{md.esc(alt, True)}">{img}'
                '<span class="sr-only">Enlarge this screenshot</span></a></figure>\n')

    # ------------------------------------------------------------ pages

    def release_line(self, words: str) -> str:
        # Not a data-release marker: these pages always say which release they were generated from, also while the
        # hand-written pages are maintained by hand for a newer one.
        return f'{words} wintelefluxana <b>v{self.version}</b>'

    def sidebar(self, current: str) -> str:
        out = ['<nav class="guides" aria-label="All guides">', "<details><summary>All guides</summary>", '<div class="guides-list">',
               f'<a class="guides-home" href="/{INDEX}">Documentation home</a>']
        for group in GROUPS:
            inside = [g for g in self.guides if g.group == group]
            if not inside:
                continue
            out.append(f"<p>{group}</p>\n<ul>")
            for g in inside:
                here = ' aria-current="page"' if g.name == current else ""
                out.append(f'<li><a href="/{page_of(g.name)}"{here}>{md.esc(g.title)}</a></li>')
            out.append("</ul>")
        return "\n".join(out + ["</div></details>", "</nav>"]) + "\n"

    def pager(self, i: int) -> str:
        out = ['<nav class="pager" aria-label="Previous and next guide">']
        if i:
            prev = self.guides[i - 1]
            out.append(f'<a class="prev" href="/{page_of(prev.name)}"><span>Previous</span>{md.esc(prev.title)}</a>')
        if i + 1 < len(self.guides):
            nxt = self.guides[i + 1]
            out.append(f'<a class="next" href="/{page_of(nxt.name)}"><span>Next</span>{md.esc(nxt.title)}</a>')
        return "\n".join(out + ["</nav>"]) + "\n"

    def guide_page(self, i: int) -> str:
        g = self.guides[i]
        writer = md.Writer(lambda href: self.link(href, g), lambda src, alt, block: self.image(src, alt, block, g))
        doc = writer.render(self.tokens[g.name])
        page = page_of(g.name)
        description = f"{g.title}: {g.description}"
        if len(description) < 50:
            description += " Part of the WTFA documentation."
        if len(description) > 170:
            description = description[:167].rsplit(" ", 1)[0] + "..."
        meta = (g.title, "Documentation", f"{g.title} | WTFA documentation", description)
        heading = f'<h1 id="{md.esc(doc.title_id, True)}">{doc.title}</h1>' if doc.title else f"<h1>{md.esc(g.title)}</h1>"
        words = "From the documentation of" if g.group == "Releases" else "Describes"
        release = (f'<p class="release">{self.release_line(words)} · '
                   f'<a href="{BLOB}master/{g.path}">Edit on GitHub</a></p>')
        article = f'<article class="prose">\n{doc.body}{self.pager(i)}</article>\n'
        toc = pages.toc(page, article) if doc.sections >= 3 else ""
        body = (f'<div class="wrap guide">\n{self.sidebar(g.name)}{toc}{article}</div>\n')
        crumbs = [("Home", "/"), ("Documentation", f"/{INDEX}")]
        hero = f'{trail(crumbs, g.title)}{heading}\n<p class="lede">{md.esc(g.description)}</p>\n{release}\n'
        return pages.responsive(document(page, meta, hero, body), self.root / "site")

    def index_page(self) -> str:
        meta = ("Documentation", "Documentation", "Documentation: every guide | WTFA",
                "The WTFA guides for installing, using and analyzing, with reference pages and release notes, for one release.")
        hero = (trail([("Home", "/")], "Documentation") + "<h1>Documentation</h1>\n"
                '<p class="lede">The application\'s own guides, as published with its release. New to WTFA? Start with '
                '<a href="/get-started.html">Getting started</a>, then the <a href="/faq.html">FAQ</a> and the '
                '<a href="/glossary.html">Glossary</a>.</p>\n'
                f'<p class="release">{self.release_line("Describes")}</p>\n')
        body = ['<div class="wrap page guide-index">']
        for group in GROUPS:
            inside = [g for g in self.guides if g.group == group]
            if not inside:
                continue
            body.append(f'<section>\n<h2 id="{md.slug(group)}">{group}</h2>\n<ul class="links">')
            body += [f'<li><a href="/{page_of(g.name)}"><b>{md.esc(g.title)}</b><span>{md.esc(g.description)}</span></a></li>'
                     for g in inside]
            body.append("</ul>\n</section>")
        return document(INDEX, meta, hero, "\n".join(body) + "\n</div>\n")

    def build(self) -> dict[str, str]:
        out = {page_of(g.name): self.guide_page(i) for i, g in enumerate(self.guides)}
        out[INDEX] = self.index_page()
        return out


def trail(before: list[tuple[str, str]], current: str) -> str:
    """Breadcrumbs, marked up as on the hand-written pages."""
    out = ['<nav class="crumbs" aria-label="Breadcrumb"><ol itemscope itemtype="https://schema.org/BreadcrumbList">']
    item = '<li itemprop="itemListElement" itemscope itemtype="https://schema.org/ListItem">'
    for n, (name, href) in enumerate(before, 1):
        out.append(f'{item}<a itemprop="item" href="{href}"><span itemprop="name">{name}</span></a>'
                   f'<meta itemprop="position" content="{n}"></li>')
    out.append(f'{item}<span itemprop="name" aria-current="page">{md.esc(current)}</span>'
               f'<meta itemprop="position" content="{len(before) + 1}"></li>')
    return "\n".join(out) + "\n</ol></nav>\n"


def document(page: str, meta: tuple, hero: str, body: str) -> str:
    return ("<!doctype html>\n"
            "<!-- Generated by tools/site-sync from the application's Markdown. Do not edit: change the guide there. -->\n"
            f'<html lang="en">\n<head>\n{pages.head(page, "", meta)}</head>\n<body>\n{pages.header(page, "", meta)}'
            f'<main id="main">\n<div class="page-hero"><div class="wrap">\n{hero}</div></div>\n{body}</main>\n'
            f'{pages.footer(page, "")}</body>\n</html>\n')


def published_on_disk(root: Path) -> dict[str, set]:
    """Guide name -> ids, from the pages in the checkout."""
    return {p.stem: set(re.findall(r'\bid="([^"]+)"', p.read_text(encoding="utf-8")))
            for p in (root / "site/docs").glob("*.html") if p.name != "index.html"}


def relink(text: str, anchors: dict[str, set], tag: str) -> str:
    """A link to a guide's Markdown becomes a link to its page when it is published (and has that heading); a link to a
    page that is no longer published, or lost the heading, goes back to GitHub."""
    def to_site(m: re.Match) -> str:
        name, fragment = m.group(1), m.group(2) or ""
        if name in anchors and (not fragment or fragment[1:] in anchors[name]):
            return f'href="/{page_of(name)}{fragment}"'
        return m.group(0)

    def to_github(m: re.Match) -> str:
        name, fragment = m.group(1), m.group(2) or ""
        if name == "index" or (name in anchors and (not fragment or fragment[1:] in anchors[name])):
            return m.group(0)
        return f'href="{BLOB}master/docs/{name}.md{fragment}"'

    return re.sub(GITHUB_GUIDE.format(tag=re.escape(tag)), to_site, SITE_GUIDE.sub(to_github, text))


def unused_pictures(root: Path, pages_after: list[str]) -> tuple[list[str], str | None]:
    """Documentation-only pictures no page shows: (their paths under site/, the review list without them). Entries are
    only ever removed, never added or changed."""
    shown = set()
    for text in pages_after:
        shown |= set(OWN_PICTURE.findall(text))
    unused = sorted(k for p in (root / "site/assets/img").glob("doc-*")
                    if OWN_PICTURE.fullmatch(k := p.relative_to(root / "site").as_posix()) and k not in shown)
    if not unused:
        return [], None
    doc = json.loads((root / REVIEWED).read_text(encoding="utf-8"))
    for key in unused:
        doc["images"].pop(key, None)
    return unused, json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def review_removals_only(root: Path, before: bytes) -> list[str]:
    """Problems with a change to the review list made by the sync: it may only drop entries of documentation pictures
    that are no longer in the site."""
    old = json.loads(before)
    new = json.loads((root / REVIEWED).read_bytes())
    problems = [f"{REVIEWED}: {k!r} changed" for k in sorted(set(old) | set(new)) if k != "images" and old.get(k) != new.get(k)]
    o, n = old.get("images", {}), new.get("images", {})
    problems += [f"{REVIEWED}: entry {k!r} was added or changed" for k in sorted(n) if o.get(k) != n[k]]
    problems += [f"{REVIEWED}: entry {k!r} was removed but is not an unused documentation picture"
                 for k in sorted(set(o) - set(n)) if not OWN_PICTURE.fullmatch(k) or (root / "site" / k).exists()]
    return problems


__all__ = ["Builder", "DocsError", "published_on_disk", "relink", "unused_pictures", "review_removals_only", "page_of"]
