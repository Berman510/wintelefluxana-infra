"""The application's Markdown to this site's HTML.

markdown-it-py (pinned in requirements.txt) only parses; every tag and attribute below is written here, from an
explicit list of token types, so nothing the parser was not asked for can reach a page. The Markdown is verified
(attested release assets) but still untrusted input:

- raw HTML is switched off, and everything is escaped;
- a link is kept only when `link()` (the caller's allow-list) returns an address for it;
- a picture is shown only when `image()` returns markup for an already reviewed file of this site;
- there are no inline styles, scripts or event handlers (the production CSP forbids them).
"""
from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import unquote

from docs_list import DocsError

# The documentation writes two local addresses as examples. The site never publishes a private or loopback address
# (scripts/content_scan.py), so the pages say the same thing the way the hand-written pages do. The loopback address
# inside a URL or before a port is "localhost"; standing alone it is named in words, because a guide may compare it
# with "localhost". Any other private address stays as it is, and the content scan refuses it.
_LOOPBACK = r"127\.0\.0\.1(?!\d|\.\d)"
ADDRESSES = ((re.compile(r"(?<![\d.])192\.168\.1\.10(?!\d|\.\d)"), "influx.example.lan"),
             (re.compile(rf"(?<=//){_LOOPBACK}|(?<![\d.]){_LOOPBACK}(?=:\d)"), "localhost"),
             (re.compile(rf"(?<![\d.]){_LOOPBACK}"), "the numeric loopback address"))
ALERTS = {"NOTE": ("Note", ""), "TIP": ("Tip", " good"), "IMPORTANT": ("Important", ""),
          "WARNING": ("Warning", " warn"), "CAUTION": ("Caution", " danger")}
ALERT = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$", re.I)
ALIGN = {"text-align:left": "", "text-align:right": "right", "text-align:center": "center"}
BARE_URL = re.compile(r"https://[^\s<>()\[\]`\"']*[^\s<>()\[\]`\"'.,;:!?*_~]")
HTML_TAG = re.compile(r"<[A-Za-z/!][^<>]*>")
COMMENT = re.compile(r"<!--.*?-->", re.S)
RESERVED_IDS = {"main", "site-menu"}  # ids every page already has
CONTENTS_FROM = 3   # second-level headings from which a page has the "On this page" list
BACK_LINK = "back to the readme"
CONTENTS_LABELS = {"contents", "table of contents", "in this guide", "in this document", "on this page"}
LISTS = ("bullet_list_open", "ordered_list_open")


def substitute(text: str) -> str:
    for pattern, replacement in ADDRESSES:
        text = pattern.sub(replacement, text)
    return text


def esc(text: str, quote: bool = False) -> str:
    """Escape for HTML. "http://" in text is written the way the hand-written pages write it (&#x3A; for the colon):
    it is a command or an address to read, never a link (links must be https)."""
    return html.escape(substitute(text), quote=quote).replace("http://", "http&#x3A;//")


def slug(text: str) -> str:
    """GitHub's heading anchor: lowercase; keep letters, marks, numbers (decimal and letter), connector punctuation,
    spaces and hyphens; spaces become hyphens."""
    kept = [c for c in text.lower() if c in " -" or unicodedata.category(c)[0] in "LM"
            or unicodedata.category(c) in ("Nd", "Nl", "Pc")]
    return "".join(kept).replace(" ", "-")


class Slugger:
    """Repeated headings get -1, -2, ... exactly as GitHub numbers them."""

    def __init__(self):
        self.seen: dict[str, int] = {}

    def __call__(self, text: str) -> str:
        base = result = slug(text)
        while result in self.seen:
            self.seen[base] += 1
            result = f"{base}-{self.seen[base]}"
        self.seen[result] = 0
        return result


def parse(text: str) -> list:
    from markdown_it import MarkdownIt  # pinned in requirements.txt; only needed to make or check the pages
    return MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"]).parse(text)


def plain(inline) -> str:
    """The text of an inline token, as a reader sees it: what GitHub builds the anchor from."""
    out = []
    for child in inline.children or []:
        if child.type == "text":
            out.append(HTML_TAG.sub("", child.content))
        elif child.type == "code_inline":
            out.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            out.append(" ")
    return "".join(out)   # not stripped: GitHub keeps the space a leading picture leaves behind ("-picture")


@dataclass
class Heading:
    token: int      # index of its heading_open token
    level: int      # in the Markdown
    anchor: str
    text: str


def page_anchors(tokens: list) -> set:
    """The ids of the headings the page will have: what a link may point at."""
    found = headings(tokens)
    title = found[0] if found and found[0].level == 1 else None
    skip = repeated_navigation(tokens, found, title)
    return {anchor_id(h.anchor) for h in found if h.token not in skip}


def headings(tokens: list) -> list[Heading]:
    slugger, out = Slugger(), []
    for i, t in enumerate(tokens):
        if t.type == "heading_open":
            text = plain(tokens[i + 1])
            out.append(Heading(i, int(t.tag[1]), slugger(text), text))
    return out


def anchor_id(anchor: str) -> str:
    if not anchor:  # a heading of symbols only: GitHub gives it no usable anchor, the page still needs an id
        return "untitled-section"
    return f"{anchor}-section" if anchor in RESERVED_IDS else anchor


@dataclass
class Document:
    title: str = ""            # HTML of the first H1, or empty
    title_id: str = ""
    body: str = ""
    ids: set = field(default_factory=set)
    sections: int = 0          # second-level headings, which the "On this page" list shows


def page_levels(found: list[Heading], title: Heading | None) -> dict[int, int]:
    """heading_open token -> its level on the page: second level at the top, never skipping one."""
    out, stack = {}, []
    for h in found:
        if h is title:
            continue
        while stack and stack[-1][0] >= h.level:
            stack.pop()
        level = min(stack[-1][1] + 1 if stack else 2, 6)
        stack.append((h.level, level))
        out[h.token] = level
    return out


def words(inline) -> list:
    """The children of an inline token that show something."""
    return [c for c in inline.children or [] if not (c.type == "text" and not c.content.strip())
            and c.type not in ("softbreak", "hardbreak")]


def only_heading_links(tokens: list, anchors: set) -> bool:
    """Whether a list (its tokens) holds nothing but links to headings of this page, nested lists included."""
    links = 0
    for t in tokens:
        if t.type == "inline":
            c = words(t)
            if (len(c) < 2 or c[0].type != "link_open" or c[-1].type != "link_close"
                    or any(x.type not in ("text", "code_inline", "em_open", "em_close", "strong_open", "strong_close",
                                          "s_open", "s_close", "softbreak") for x in (c[1:-1]))):
                return False
            href = c[0].attrGet("href") or ""
            if not href.startswith("#") or unquote(href[1:]) not in anchors:
                return False
            links += 1
        elif t.type not in (*LISTS, "bullet_list_close", "ordered_list_close", "list_item_open", "list_item_close",
                            "paragraph_open", "paragraph_close"):
            return False
    return links > 0


def repeated_navigation(tokens: list, found: list[Heading], title: Heading | None) -> set[int]:
    """Tokens that help on GitHub and only repeat the page's own navigation here, so they are left out:
    a "Back to the README" paragraph directly under the title (the breadcrumbs), and a contents list before the first
    section that only links to this page's headings, with its label (the "On this page" list, when the page has one).
    The label is a line such as "Contents" directly above the list, or such a heading whose section is only the list."""
    skip: set[int] = set()
    first = title.token + 3 if title else None
    if first is not None and first + 2 < len(tokens) and tokens[first].type == "paragraph_open":
        c = words(tokens[first + 1])
        if (len(c) == 3 and c[0].type == "link_open" and c[1].type == "text" and c[2].type == "link_close"
                and c[1].content.strip().casefold() == BACK_LINK):
            skip.update(range(first, first + 3))
    anchors = {h.anchor for h in found}
    headings_at = [h.token for h in found if h is not title]
    contents: set[int] = set()
    for i, t in enumerate(tokens):
        if t.type not in LISTS or t.level != 0:
            continue
        close = next(j for j in range(i + 1, len(tokens))
                     if tokens[j].level == 0 and tokens[j].type == t.type.replace("_open", "_close"))
        above = None
        if i >= 3 and tokens[i - 3].type in ("paragraph_open", "heading_open") and tokens[i - 3].level == 0 \
                and not (title and i - 3 == title.token) \
                and plain(tokens[i - 2]).strip().rstrip(":").strip().casefold() in CONTENTS_LABELS:
            above = i - 3
        if any(h < i and h != above for h in headings_at) or not only_heading_links(tokens[i:close + 1], anchors):
            continue
        if above is not None and tokens[above].type == "heading_open" and close + 1 < len(tokens) and not (
                tokens[close + 1].type == "heading_open" and tokens[close + 1].tag <= tokens[above].tag):
            continue        # the "Contents" section says more than the list
        contents.update(range(i if above is None else above, close + 1))
    levels = page_levels(found, title)
    if sum(level == 2 for token, level in levels.items() if token not in contents) >= CONTENTS_FROM:
        skip |= contents
    return skip


class Writer:
    """link(href) -> the address to use, or None to leave the text unlinked.
    image(src, alt, block) -> markup; `block` means the picture stands in a paragraph of its own."""

    def __init__(self, link: Callable[[str], str | None], image: Callable[[str, str, bool], str]):
        self.link, self.image = link, image
        self.in_table = False

    def render(self, tokens: list) -> Document:
        doc = Document()
        found = headings(tokens)
        by_token = {h.token: h for h in found}
        title = found[0] if found and found[0].level == 1 else None
        if title:
            doc.title = self.inline(tokens[title.token + 1].children or [])
            doc.title_id = anchor_id(title.anchor)
            doc.ids.add(doc.title_id)
        out: list[str] = []
        levels = page_levels(found, title)
        skip = repeated_navigation(tokens, found, title)
        closers: list[str] = []                     # one per open blockquote
        section, labels = "", {}
        i = 0
        while i < len(tokens):
            if i in skip:
                i += 1
                continue
            t = tokens[i]
            kind = t.type
            if kind == "heading_open":
                h = by_token[i]
                if h is not title:
                    level = levels[i]
                    name = anchor_id(h.anchor)
                    doc.ids.add(name)
                    doc.sections += level == 2
                    section = h.text
                    out.append(f'<h{level} id="{esc(name, True)}">{self.inline(tokens[i + 1].children or [])}</h{level}>\n')
                i += 3
                continue
            if kind == "paragraph_open":
                inline = tokens[i + 1]
                children = inline.children or []
                images = [c for c in children if c.type == "image"]
                if COMMENT.fullmatch(inline.content.strip()):
                    pass
                elif images and all(c.type in ("image", "softbreak", "hardbreak") or (c.type == "text" and not c.content.strip())
                                    for c in children):
                    shown = "".join(self.image(c.attrGet("src") or "", c.content, True) for c in images)
                    out.append(f'<div class="shot-row">\n{shown}</div>\n' if len(images) > 1 else shown)
                else:
                    body = self.inline(children)
                    out.append(body if t.hidden else f"<p>{body}</p>\n")
                i += 3
                continue
            if kind == "inline":
                out.append(self.inline(t.children or []))
            elif kind == "bullet_list_open":
                out.append("<ul>\n")
            elif kind == "bullet_list_close":
                out.append("</ul>\n")
            elif kind == "ordered_list_open":
                start = t.attrGet("start")
                out.append(f'<ol start="{int(start)}">\n' if start is not None else "<ol>\n")
            elif kind == "ordered_list_close":
                out.append("</ol>\n")
            elif kind == "list_item_open":
                out.append("<li>")
            elif kind == "list_item_close":
                out.append("</li>\n")
            elif kind == "blockquote_open":
                alert = self.alert(tokens, i)
                if alert:
                    label, style = ALERTS[alert]
                    out.append(f'<div class="callout{style}">\n<b>{label}</b>\n')
                    closers.append("</div>\n")
                    children = tokens[i + 2].children or []
                    rest = children[2:]
                    if rest:
                        out.append(f"<p>{self.inline(rest)}</p>\n")
                    i += 4          # blockquote_open, paragraph_open, inline, paragraph_close
                    continue
                out.append("<blockquote>\n")
                closers.append("</blockquote>\n")
            elif kind == "blockquote_close":
                out.append(closers.pop())
            elif kind in ("fence", "code_block"):
                out.append(f'<pre tabindex="0"><code>{esc(t.content.rstrip(chr(10)))}</code></pre>\n')
            elif kind == "hr":
                out.append("<hr>\n")
            elif kind == "table_open":
                base = f"{section or 'Overview'} (table)"
                labels[base] = labels.get(base, 0) + 1
                label = base if labels[base] == 1 else f"{base} {labels[base]}"
                self.in_table = True
                out.append(f'<div class="table-wrap" tabindex="0" role="region" aria-label="{esc(label, True)}"><table>\n')
            elif kind == "table_close":
                self.in_table = False
                out.append("</table></div>\n")
            elif kind in ("thead_open", "tbody_open", "tr_open"):
                out.append(f"<{t.tag}>")
            elif kind in ("thead_close", "tbody_close", "tr_close"):
                out.append(f"</{t.tag}>\n")
            elif kind in ("th_open", "td_open"):
                align = ALIGN.get(t.attrGet("style") or "", "")
                attrs = (' scope="col"' if t.tag == "th" else "") + (f' class="{align}"' if align else "")
                out.append(f"<{t.tag}{attrs}>")
                if t.tag == "th" and not tokens[i + 1].content.strip():
                    out.append('<span class="sr-only">Item</span>')
            elif kind in ("th_close", "td_close"):
                out.append(f"</{t.tag}>")
            elif kind != "paragraph_close":
                raise DocsError(f"Markdown: unsupported element {kind!r}")
            i += 1
        doc.body = "".join(out)
        return doc

    @staticmethod
    def alert(tokens: list, i: int) -> str | None:
        """GitHub alert: a top-level quote whose first line is [!NOTE] and the like."""
        if tokens[i].level != 0 or i + 2 >= len(tokens) or tokens[i + 1].type != "paragraph_open":
            return None
        children = tokens[i + 2].children or []
        if not children or children[0].type != "text" or (len(children) > 1 and children[1].type not in ("softbreak", "hardbreak")):
            return None
        m = ALERT.match(children[0].content.strip())
        return m.group(1).upper() if m else None

    def inline(self, children: list) -> str:
        out: list[str] = []
        links: list[str] = []          # what to write when each open link closes
        for c in children:
            if c.type == "text":
                out.append(self.text(COMMENT.sub("", c.content), linked=bool(links)))
            elif c.type == "code_inline":
                # A short parameter or name in a table cell stays in one piece on a narrow screen.
                whole = ' class="nowrap"' if self.in_table and len(c.content) <= 20 else ""
                out.append(f"<code{whole}>{esc(c.content)}</code>")
            elif c.type == "softbreak":
                out.append("\n")
            elif c.type == "hardbreak":
                out.append("<br>\n")
            elif c.type in ("em_open", "strong_open", "s_open"):
                out.append(f"<{c.tag}>")
            elif c.type in ("em_close", "strong_close", "s_close"):
                out.append(f"</{c.tag}>")
            elif c.type == "link_open":
                href = c.attrGet("href") or ""
                target = self.link(href)
                if target is not None:
                    out.append(f'<a href="{esc(target, True)}">')
                    links.append("</a>")
                else:
                    # An address the site does not link to is still worth reading.
                    shown = href if href.startswith(("http://", "https://")) and c.markup != "autolink" else ""
                    links.append(f" ({esc(shown)})" if shown else "")
            elif c.type == "link_close":
                out.append(links.pop())
            elif c.type == "image":
                out.append(esc(c.content) if links else self.image(c.attrGet("src") or "", c.content, False))
            else:
                raise DocsError(f"Markdown: unsupported element {c.type!r}")
        return "".join(out)

    def text(self, text: str, linked: bool) -> str:
        """Text, with bare https addresses linked as GitHub links them."""
        if linked:
            return esc(text)
        out, pos = [], 0
        for m in BARE_URL.finditer(text):
            target = self.link(m.group(0))
            if target is None:
                continue
            out.append(f'{esc(text[pos:m.start()])}<a href="{esc(target, True)}">{esc(m.group(0))}</a>')
            pos = m.end()
        out.append(esc(text[pos:]))
        return "".join(out)
