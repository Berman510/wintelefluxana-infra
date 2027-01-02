"""The Documentation pages: which guides are published, the Markdown converter (anchors, links, alerts, tables,
hostile input) and the sync that keeps the pages in step with the application's releases.

Needs the pinned parser: tools/site-docs/requirements.txt. No network.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import unittest

from helpers import ROOT
from test_site_sync import Attest, Checkout, build, commit, content, world, ss

sys.path.insert(0, str(ROOT / "tools" / "site-docs"))
import docs_list  # noqa: E402
import docs_markdown as md  # noqa: E402
import docs_site  # noqa: E402

spec = importlib.util.spec_from_file_location("check_site", ROOT / "scripts" / "check-site.py")
check_site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_site)


def entry(name, title=None, group="Use", description=None, **extra):
    return {"path": f"docs/{name}.md", "title": title or name.replace("-", " ").title(),
            "site": {"group": group, "description": description or f"About {name}."}, **extra}


def parsed(html):
    """The page parser check-site uses: its errors, accessibility problems and links."""
    p = check_site.Page()
    p.feed(html)
    return p


def render(markdown, link=lambda href: None, image=lambda src, alt, block: md.esc(alt)):
    return md.Writer(link, image).render(md.parse(markdown))


class ListTests(unittest.TestCase):
    def test_entries_with_site_are_published_by_group_then_list_order(self):
        docs = [{"path": "README.md", "title": "Read me"}, entry("zulu", group="Use"), {"path": "docs/roadmap.md", "title": "Roadmap"},
                entry("alpha", group="Reference"), entry("mike", group="Set up"), entry("bravo", group="Use")]
        guides, temporary = docs_list.select({"docs": docs})
        self.assertFalse(temporary)
        self.assertEqual([g.name for g in guides], ["mike", "zulu", "bravo", "alpha"])
        self.assertEqual(guides[0], docs_list.Guide("docs/mike.md", "mike", "Mike", "Set up", "About mike."))

    def test_without_any_site_field_the_temporary_list_is_used(self):
        names = [p for p, _, _ in docs_list.TEMPORARY_DEFAULT]
        left_out = ["README.md", "LICENSE", "docs/roadmap.md", "docs/sensor-mapping.md", "docs/acceptance-checklist.md",
                    "docs/overhead-protocol.md", "docs/website-content.md"]
        docs = [{"path": p, "title": p} for p in [*left_out, *reversed(names), "docs/release-notes-2.9.0.md",
                                                  "docs/release-notes-2.10.0.md"]]
        guides, temporary = docs_list.select({"docs": docs})
        self.assertTrue(temporary)
        paths = [g.path for g in guides]
        self.assertEqual(sorted(paths), sorted([*names, "docs/release-notes-2.9.0.md", "docs/release-notes-2.10.0.md"]))
        releases = [g for g in guides if g.group == "Releases"]
        self.assertEqual([g.name for g in releases], ["release-notes-2.10.0", "release-notes-2.9.0"])
        self.assertEqual(releases[0].description, "What changed in 2.10.0.")
        # a guide the package does not list is not invented
        self.assertEqual([g.path for g in docs_list.select({"docs": [{"path": names[0], "title": "x"}]})[0]], names[:1])

    def test_the_default_list_matches_the_request(self):
        self.assertEqual({p[5:-3] for p, _, _ in docs_list.TEMPORARY_DEFAULT},
                         {"installation", "features", "dashboard", "canvas-dashboard", "tray", "customization", "alerting",
                          "troubleshooting", "benchmarks", "incidents", "annotations", "performance", "operations", "security"})

    def test_no_docs_key_publishes_nothing(self):
        self.assertEqual(docs_list.select({}), ([], False))

    def test_invalid_entries_are_refused(self):
        bad = {
            "group": [entry("a", group="Misc")],
            "readme": [dict(entry("a"), path="README.md")],
            "outside docs": [dict(entry("a"), path="docs/../x.md")],
            "uppercase": [dict(entry("a"), path="docs/A.md")],
            "index": [entry("index")],
            "title lines": [entry("a", title="one\ntwo")],
            "title bidi": [entry("a", title="abc\u202edef")],
            "title long": [entry("a", title="x" * 81)],
            "no description": [dict(entry("a"), site={"group": "Use"})],
            "site not object": [dict(entry("a"), site="Use")],
            "same title": [entry("a", title="Same"), entry("b", title="same")],
            "same path": [entry("a"), entry("a")],
        }
        for what, docs in bad.items():
            with self.subTest(what), self.assertRaises(docs_list.DocsError):
                docs_list.select({"docs": docs})


class AnchorTests(unittest.TestCase):
    """Anchors must equal GitHub's, or existing #anchor links break (fixture: what github.com renders)."""

    fixture = json.loads((ROOT / "tests/fixtures/site-docs/github-anchors.json").read_text(encoding="utf-8"))

    def anchors(self, markdown):
        return [h.anchor for h in md.headings(md.parse(markdown))]

    def test_edge_cases(self):
        edge = self.fixture["edge"]
        self.assertEqual(self.anchors(edge["markdown"]), edge["anchors"])

    def test_every_heading_of_the_guides(self):
        self.assertGreater(len(self.fixture["guides"]), 15)
        for name, headings in self.fixture["guides"].items():
            with self.subTest(name):
                self.assertEqual(self.anchors("\n\n".join(line for line, _ in headings)), [a for _, a in headings])

    def test_a_heading_cannot_take_an_id_of_the_page(self):
        doc = render("# T\n\n## Main\n\n## Site menu\n")
        self.assertEqual(doc.ids, {"t", "main-section", "site-menu-section"})

    def test_headings_of_symbols_only_still_make_a_contents_list(self):
        doc = render("# T\n\n## \u2713\n\n## \u2714\n\n## [Linked](x.md) `a<b>`\n", link=lambda h: h)
        self.assertEqual(doc.ids, {"t", "untitled-section", "-1", "linked-ab"})
        toc = docs_site.pages.toc("docs/x.html", doc.body)
        self.assertEqual(toc.count("<li>"), 3)
        self.assertIn('<a href="#linked-ab">Linked a&lt;b&gt;</a>', toc)


class ConverterTests(unittest.TestCase):
    def test_hostile_markdown_stays_text(self):
        source = '''# "><script>alert(1)</script>

<script>alert(1)</script> <img src=x onerror=alert(1)>

<div style="x" onclick="y">block</div>

[a](javascript:alert(1)) [b](JaVaScRiPt:alert(1)) [c](data:text/html,x) [d](http://github.com/x)
[e](https://github.com@evil.example/x) [f](//evil.example/x) [g](https://github.com:8443/x) <javascript:alert(1)>
[h](vbscript:x) [i](&#106;avascript:alert(1)) [j](https://evil.example/x "onmouseover=x")

![k" onerror="alert(1)](https://evil.example/p.png)

```"><script>
</code></pre><script>alert(1)</script>
```

| <th> | `</td><script>` |
|---|---|
| x | y |
'''
        guide = docs_list.Guide("docs/x.md", "x", "X", "Use", "About x.")
        builder = docs_site.Builder.__new__(docs_site.Builder)
        builder.anchors, builder.hashes, builder.tag, builder.notes = {"x": set()}, {}, "v1.0.0", []
        doc = md.Writer(lambda h: builder.link(h, guide), lambda s, a, b: builder.image(s, a, b, guide)).render(md.parse(source))
        html = doc.title + doc.body
        page = parsed(html)
        self.assertEqual(page.errors, [])
        self.assertEqual(page.a11y, [])
        for forbidden in ("<script", "<img", "<div style", "<a href=\"javascript", "<a href=\"data", "<a href=\"http:",
                          "<a href=\"//", "evil.example/p.png\""):
            self.assertNotIn(forbidden, html.lower())
        self.assertEqual([link for tag, key, link, _ in page.links], [])
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_alerts(self):
        for kind, style in (("NOTE", ""), ("TIP", " good"), ("IMPORTANT", ""), ("WARNING", " warn"), ("CAUTION", " danger")):
            with self.subTest(kind):
                body = render(f"> [!{kind}]\n> Read **this**.\n>\n> - and that\n").body
                self.assertTrue(body.startswith(f'<div class="callout{style}">\n<b>{kind.title()}</b>\n<p>Read <strong>this</strong>.</p>'), body)
                self.assertIn("<li>and that</li>", body)
                self.assertTrue(body.rstrip().endswith("</div>"), body)
                self.assertNotIn("[!", body)
        for source in ("> [!NOTE] on the same line\n", "> quoted\n", "- item\n\n  > [!NOTE]\n  > nested\n"):
            with self.subTest(source):
                body = render(source).body
                self.assertNotIn("callout", body)
                self.assertIn("<blockquote>", body)

    def test_tables_are_focusable_labelled_regions(self):
        source = "## Flags\n\n| | Value |\n|:--|--:|\n| a | 1 |\n\n| A | B |\n|:-:|---|\n| 1 | 2 |\n"
        body = render(source).body
        self.assertIn('<div class="table-wrap" tabindex="0" role="region" aria-label="Flags (table)"><table>', body)
        self.assertIn('aria-label="Flags (table) 2"', body)
        self.assertIn('<th scope="col"><span class="sr-only">Item</span></th>', body)
        self.assertIn('<td class="right">1</td>', body)
        self.assertIn('<th scope="col" class="center">A</th>', body)
        self.assertEqual(parsed(body).a11y, [])

    def test_lists_code_and_headings(self):
        body = render("# T\n\n3. three\n4. four\n   - nested\n\n```\na < b\n```\n\n### Skipped level\n\n# Second H1\n")
        self.assertEqual(body.title, "T")
        self.assertIn('<ol start="3">', body.body)
        self.assertIn("<li>four<ul>\n<li>nested</li>\n</ul>", body.body)
        self.assertIn('<pre tabindex="0"><code>a &lt; b</code></pre>', body.body)
        self.assertIn('<h2 id="skipped-level">', body.body)  # never a jump from the page's h1
        self.assertIn('<h2 id="second-h1">', body.body)
        self.assertNotIn("<h1", body.body)

    def test_documented_example_addresses(self):
        body = render("`http://192.168.1.10:8086` and 127.0.0.1, but not 192.168.1.100\n").body
        self.assertIn("http&#x3A;//influx.example.lan:8086", body)
        self.assertIn("the numeric loopback address", body)
        self.assertIn("192.168.1.100", body)  # any other private address is left for the content scan to refuse
        body = render("`localhost` instead of `127.0.0.1` matters; 127.0.0.1:3000 and http://127.0.0.1/x\n").body
        self.assertIn("<code>localhost</code> instead of <code>the numeric loopback address</code>", body)
        self.assertIn("localhost:3000 and http&#x3A;//localhost/x", body)

    def test_bare_https_addresses_are_linked_when_allowed(self):
        body = render("See https://github.com/a/b. Not https://evil.example/x.\n",
                      link=lambda h: h if "github.com" in h else None).body
        self.assertIn('<a href="https://github.com/a/b">https://github.com/a/b</a>.', body)
        self.assertNotIn('href="https://evil.example', body)


class RepeatedNavigationTests(unittest.TestCase):
    """What helps on GitHub and repeats the page's own navigation on the web is left out."""

    SECTIONS = "## One\n\ntext\n\n## Two (a `b`)\n\n### Deep ünder\n\n## Three\n"
    CONTENTS = "- [One](#one)\n- [Two (a `b`)](#two-a-b)\n  - [**Deep**](#deep-ünder)\n- [Three](#three)\n"

    def body(self, markdown):
        return render(markdown, link=lambda h: h).body

    def test_back_to_the_readme_under_the_title(self):
        body = self.body("# T\n\n[Back to the README](../README.md)\n\nIntro.\n")
        self.assertEqual(body, "<p>Intro.</p>\n")

    def test_back_to_the_readme_stays_anywhere_else_or_with_company(self):
        for source in ("# T\n\nIntro.\n\n[Back to the README](../README.md)\n",
                       "# T\n\n[Back to the README](../README.md) · [Download](https://github.com/x)\n",
                       "# T\n\n[Back to the app design](app-design.md)\n",
                       "# T\n\n## S\n\n[Back to the README](../README.md)\n"):
            with self.subTest(source):
                self.assertIn(">Back to the ", self.body(source))

    def test_a_contents_list_before_the_first_section(self):
        for label in ("", "Contents\n\n", "**Contents:**\n\n", "In this guide:\n\n"):
            with self.subTest(label):
                doc = render(f"# T\n\n[Back to the README](../README.md)\n\nIntro.\n\n{label}{self.CONTENTS}\n{self.SECTIONS}",
                             link=lambda h: h)
                self.assertTrue(doc.body.startswith('<p>Intro.</p>\n<h2 id="one">'), doc.body)
                self.assertNotIn("<li>", doc.body)
        # a numbered list, and percent-encoded fragments, count too
        body = self.body(f"# T\n\n1. [One](#one)\n2. [Deep](#deep-%C3%BCnder)\n\n{self.SECTIONS}")
        self.assertTrue(body.startswith('<h2 id="one">'), body)

    def test_a_contents_heading_over_only_the_list(self):
        source = f"# T\n\nIntro.\n\n- a note\n\n## Contents\n\n{self.CONTENTS}\n{self.SECTIONS}"
        body = self.body(source)
        self.assertTrue(body.startswith('<p>Intro.</p>\n<ul>\n<li>a note</li>\n</ul>\n<h2 id="one">'), body[:200])
        self.assertNotIn("Contents", body)
        # nothing can link to a heading the page no longer has
        self.assertEqual(md.page_anchors(md.parse(source)), {"t", "one", "two-a-b", "deep-ünder", "three"})
        # a section that holds more than the list, or a heading that is not a label, stays with its list
        for heading, after in (("Contents", "And more."), ("Contents", "### Below it"), ("Index", "")):
            source = f"# T\n\n## {heading}\n\n{self.CONTENTS}\n{after}\n\n{self.SECTIONS}"
            with self.subTest(heading=heading, after=after):
                self.assertIn('<li><a href="#one">One</a></li>', self.body(source))
                self.assertIn(heading.lower(), md.page_anchors(md.parse(source)))

    def test_other_lists_and_labels_stay(self):
        for what, extra in {"another page": "- [Installation](installation.md)\n",
                            "an outside link": "- [HWiNFO](https://www.hwinfo.com/)\n",
                            "no such heading": "- [Gone](#gone)\n",
                            "text after the link": "- [One](#one): read this first\n",
                            "plain text": "- plain\n",
                            "nested text": "  - and this\n",
                            "code in the item": "\n  ```\n  x\n  ```\n"}.items():
            with self.subTest(what):
                body = self.body(f"# T\n\nContents\n\n{self.CONTENTS}{extra}\n{self.SECTIONS}")
                self.assertTrue(body.startswith("<p>Contents</p>\n<ul>"), body[:200])
                self.assertIn('<a href="#three">', body)
        # after the first section it is ordinary content
        self.assertIn("<li>", self.body(f"# T\n\n{self.SECTIONS}\n{self.CONTENTS}"))
        # a sentence above the list is not a label
        body = self.body(f"# T\n\nRead these:\n\n{self.CONTENTS}\n{self.SECTIONS}")
        self.assertTrue(body.startswith('<p>Read these:</p>\n<h2 id="one">'), body[:200])

    def test_a_page_without_on_this_page_keeps_its_list(self):
        body = self.body("# T\n\n- [One](#one)\n- [Two](#two)\n\n## One\n\n## Two\n")
        self.assertIn('<li><a href="#one">One</a></li>', body)


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.builder = docs_site.Builder.__new__(docs_site.Builder)
        self.builder.anchors = {"tray": {"menu", "limits"}, "dashboard": {"gpu"}}
        self.builder.hashes, self.builder.tag, self.builder.notes = {}, "v2.0.0", []
        self.guide = docs_list.Guide("docs/tray.md", "tray", "Tray", "Use", "About.")

    def link(self, href):
        return self.builder.link(href, self.guide)

    def test_links_from_a_guide(self):
        blob = "https://github.com/Berman510/wintelefluxana/blob/v2.0.0/"
        cases = {
            "dashboard.md": "/docs/dashboard.html",
            "dashboard.md#gpu": "/docs/dashboard.html#gpu",
            "./dashboard.md#no-such": "/docs/dashboard.html",
            "#menu": "#menu",
            "#nowhere": None,
            "data-model.md#x": blob + "docs/data-model.md#x",
            "../README.md": blob + "README.md",
            "../deploy/": "https://github.com/Berman510/wintelefluxana/tree/v2.0.0/deploy",
            "../.github/SECURITY.md": blob + ".github/SECURITY.md",
            "../../outside.md": None,
            "/etc/passwd": None,
            "https://github.com/Berman510/wintelefluxana/blob/master/docs/dashboard.md#gpu": "/docs/dashboard.html#gpu",
            "https://github.com/Berman510/wintelefluxana/blob/v1.0.0/docs/dashboard.md":
                "https://github.com/Berman510/wintelefluxana/blob/v1.0.0/docs/dashboard.md",
            "https://www.hwinfo.com/download/": "https://www.hwinfo.com/download/",
            "https://example.net/": None,
        }
        for href, want in cases.items():
            with self.subTest(href):
                self.assertEqual(self.link(href), want)

    def test_links_on_the_other_pages_follow_the_published_guides(self):
        repo = "https://github.com/Berman510/wintelefluxana/blob"
        page = (f'<a href="{repo}/master/docs/tray.md">a</a><a href="{repo}/v2.0.0/docs/tray.md#menu">b</a>'
                f'<a href="{repo}/master/docs/tray.md#gone">c</a><a href="{repo}/master/docs/data-model.md">d</a>'
                f'<a href="{repo}/v1.0.0/docs/tray.md">e</a>')
        done = docs_site.relink(page, self.builder.anchors, "v2.0.0")
        self.assertEqual(done, f'<a href="/docs/tray.html">a</a><a href="/docs/tray.html#menu">b</a>'
                               f'<a href="{repo}/master/docs/tray.md#gone">c</a><a href="{repo}/master/docs/data-model.md">d</a>'
                               f'<a href="{repo}/v1.0.0/docs/tray.md">e</a>')
        self.assertEqual(docs_site.relink(done, self.builder.anchors, "v2.0.0"), done)
        back = docs_site.relink(done + '<a href="/docs/index.html">i</a>', {}, "v2.0.0")  # nothing is published any more
        self.assertIn(f'<a href="{repo}/master/docs/tray.md">a</a>', back)
        self.assertIn(f'<a href="{repo}/master/docs/tray.md#menu">b</a>', back)
        self.assertIn('<a href="/docs/index.html">i</a>', back)


REPO_BLOB = "https://github.com/Berman510/wintelefluxana/blob/master/docs"
SHOT = (ROOT / "site/assets/img/setup-start.png").read_bytes()  # a picture the site already publishes and has reviewed


def release(version, docs, revision=0, source=None, listed=None, images=None, mutate=None):
    """A release whose content.json lists `listed` (default: an entry with `site` for every file in docs)."""
    entries = listed if listed is not None else [entry(p[5:-3]) for p in sorted(docs) if p.startswith("docs/")]
    data = content(version, lambda c: c.__setitem__("docs", entries))
    return build(version, data, revision, source, images=images, docs={k: v.encode() for k, v in docs.items()}, mutate=mutate)


ALPHA = "# Alpha guide\n\nSee [beta](beta.md#part) and [design](data-model.md).\n\n## Start\n\nText.\n"
BETA = "# Beta guide\n\n## Part\n\nBack to [alpha](alpha.md#start).\n\n![Setup window](images/setup-start.png)\n"


class SyncTests(Checkout):
    def setUp(self):
        super().setUp()
        for suffix in ("png", "webp"):
            shutil.copyfile(ROOT / f"site/assets/img/setup-start.{suffix}", self.put(f"site/assets/img/setup-start.{suffix}"))
        self.put("site/faq.html").write_text(f'<a href="{REPO_BLOB}/alpha.md">Alpha</a> <a href="{REPO_BLOB}/beta.md">Beta</a>\n',
                                             encoding="utf-8")
        self.put("site/privacy.html").write_text(f'<a href="{REPO_BLOB}/alpha.md">Alpha</a>\n', encoding="utf-8")

    def put(self, rel):
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        return self.root / rel

    def text(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")

    def first(self, docs=None, **kw):
        a = release("1.13.0", docs or {"docs/alpha.md": ALPHA, "docs/beta.md": BETA}, images={"docs/images/setup-start.png": SHOT}, **kw)
        fake, attest = world({"v1.13.0": {}}, {"v1.13.0": a}), Attest(a)
        return a, self.sync(fake, attest)

    def test_guides_are_published_from_the_verified_package(self):
        _, (plan, changed) = self.first()
        self.assertLessEqual({"content/app/docs/alpha.md", "content/app/docs/beta.md", "site/docs/alpha.html",
                              "site/docs/beta.html", "site/docs/index.html", "site/sitemap.xml", "site/faq.html"}, set(changed))
        self.assertEqual((self.root / "content/app/docs/alpha.md").read_bytes(), ALPHA.encode())
        alpha, beta, index = (self.text(f"site/docs/{n}.html") for n in ("alpha", "beta", "index"))
        for html in (alpha, beta, index):
            page = parsed(html)
            self.assertEqual((page.errors, page.a11y), ([], []))
        self.assertIn('<a href="/docs/beta.html#part">beta</a>', alpha)
        self.assertIn('/blob/v1.13.0/docs/data-model.md">design</a>', alpha)
        self.assertIn('/blob/master/docs/alpha.md">Edit on GitHub</a>', alpha)
        self.assertIn("Describes wintelefluxana <b>v1.13.0</b>", alpha)
        self.assertIn('<a class="next" href="/docs/beta.html">', alpha)
        self.assertIn('<a class="prev" href="/docs/alpha.html">', beta)
        self.assertIn('<a href="/docs/alpha.html" aria-current="page">Alpha</a>', alpha)
        self.assertIn('<img src="/assets/img/setup-start.webp" width="', beta)
        self.assertIn('<a href="/docs/alpha.html"><b>Alpha</b><span>About alpha.</span></a>', index)
        self.assertIn("https://wtfa.bermanoc.net/docs/alpha.html</loc>", self.text("site/sitemap.xml"))
        self.assertIn('href="/docs/alpha.html">Alpha</a> <a href="/docs/beta.html">Beta</a>', self.text("site/faq.html"))
        self.assertIn(REPO_BLOB, self.text("site/privacy.html"))  # never rewritten
        self.assertEqual(ss.check(self.root), [])
        self.assertEqual(ss.main(["render", "--check", "--repo", str(self.root)]), 0)

    def test_changed_added_and_removed_guides(self):
        a = release("1.13.0", {"docs/alpha.md": ALPHA, "docs/beta.md": BETA})
        docs = {"docs/alpha.md": ALPHA.replace("Text.", "New text."), "docs/gamma.md": "# Gamma\n\nHello.\n"}
        b = release("1.13.1", docs)
        fake, attest = world({"v1.13.0": {}, "v1.13.1": {}}, {"v1.13.0": a, "v1.13.1": b}), Attest(a, b)
        self.sync(fake, attest, ref="v1.13.0")
        ss.fetch(self.gh(fake), self.root, self.out, None, attest)
        report = {}
        changed = ss.apply(self.root, self.out, report)
        self.assertEqual((report["added"], report["changed"], report["removed"]), (["gamma"], ["alpha"], ["beta"]))
        self.assertLessEqual({"content/app/docs/beta.md", "site/docs/beta.html", "site/docs/gamma.html", "site/faq.html"}, set(changed))
        self.assertFalse((self.root / "site/docs/beta.html").exists())
        self.assertFalse((self.root / "content/app/docs/beta.md").exists())
        self.assertIn("New text.", self.text("site/docs/alpha.html"))
        self.assertIn(f'<a href="{REPO_BLOB}/beta.md">Beta</a>', self.text("site/faq.html"))  # back to GitHub
        self.assertNotIn("beta", self.text("site/sitemap.xml"))
        body = ss.pr_body(json.loads((self.out / "plan.json").read_text(encoding="utf-8")), changed, report)
        for line in ("- Added: `gamma`", "- Changed: `alpha`", "- Removed: `beta`"):
            self.assertIn(line, body)
        self.assertEqual(ss.check(self.root), [])

    def test_a_documentation_revision_updates_the_page(self):
        a0 = release("1.13.0", {"docs/alpha.md": ALPHA})
        a1 = release("1.13.0", {"docs/alpha.md": ALPHA + "\nCorrected.\n"}, 1, source=commit("website-v1.13.0-r1"))
        self.sync(world({"v1.13.0": {}}, {"v1.13.0": a0}), Attest(a0))
        fake = world({"v1.13.0": {}, "website-v1.13.0-r1": {"prerelease": True}}, {"v1.13.0": a0, "website-v1.13.0-r1": a1})
        self.sync(fake, Attest(a0, a1))
        self.assertIn("Corrected.", self.text("site/docs/alpha.html"))

    def test_check_finds_a_stale_page_and_altered_sources(self):
        self.first()
        page = self.root / "site/docs/alpha.html"
        good = page.read_bytes()
        page.write_bytes(good.replace(b"Text.", b"Edited by hand."))
        self.assertEqual(ss.check(self.root), ["site/docs/alpha.html"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ss.main(["render", "--check", "--repo", str(self.root)]), 1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ss.main(["render", "--repo", str(self.root)]), 0)
        self.assertEqual(page.read_bytes(), good)
        extra = self.put("site/docs/old.html")
        extra.write_text("x", encoding="utf-8")
        self.assertEqual(ss.check(self.root), ["site/docs/old.html"])
        extra.unlink()
        source = self.root / "content/app/docs/alpha.md"
        for change in (lambda: source.write_bytes(ALPHA.encode() + b"more"), source.unlink,
                       lambda: self.put("content/app/docs/extra.md").write_bytes(b"x")):
            change()
            with self.assertRaises(ss.SyncError):
                ss.check(self.root)
            source.write_bytes(ALPHA.encode())

    def test_missing_stored_guides_are_fetched_again(self):
        a, _ = self.first()
        fake = world({"v1.13.0": {}}, {"v1.13.0": a})
        self.assertEqual(ss.fetch(self.gh(fake), self.root, self.out, attest=Attest())["state"], "up-to-date")
        (self.root / "content/app/docs/alpha.md").unlink()
        shutil.rmtree(self.out, ignore_errors=True)
        plan, changed = self.sync(fake, Attest(a))
        self.assertEqual(plan["state"], "update")
        self.assertIn("content/app/docs/alpha.md", changed)

    def test_packages_that_must_not_be_published(self):
        cases = {
            "listed but not shipped": release("1.13.0", {"docs/alpha.md": ALPHA}, listed=[entry("alpha"), entry("missing")]),
            "control characters": release("1.13.0", {"docs/alpha.md": ALPHA + "\x00"}),
            "bidirectional override": release("1.13.0", {"docs/alpha.md": ALPHA + "\u202e"}),
            "bad group": release("1.13.0", {"docs/alpha.md": ALPHA}, listed=[entry("alpha", group="Nope")]),
        }
        for what, assets in cases.items():
            with self.subTest(what):
                self.refused(world({"v1.13.0": {}}, {"v1.13.0": assets}), Attest(assets))

    def test_the_snapshot_artifact_is_not_trusted(self):
        a = release("1.13.0", {"docs/alpha.md": ALPHA})
        ss.fetch(self.gh(world({"v1.13.0": {}}, {"v1.13.0": a})), self.root, self.out, None, Attest(a))
        original = (self.out / "docs/alpha.md").read_bytes()
        for change in (lambda: (self.out / "docs/alpha.md").write_bytes(original + b"x"),
                       lambda: (self.out / "docs/extra.md").write_bytes(b"x"),
                       lambda: (self.out / "docs/alpha.md").unlink()):
            before = self.files()
            change()
            with self.assertRaises(ss.SyncError):
                ss.apply(self.root, self.out)
            self.assertEqual(before, self.files())
            (self.out / "docs/extra.md").unlink(missing_ok=True)
            (self.out / "docs/alpha.md").write_bytes(original)

    def test_a_list_that_publishes_nothing_keeps_the_last_good_pages(self):
        a = release("1.13.0", {"docs/alpha.md": ALPHA})
        b = release("1.13.1", {"docs/alpha.md": ALPHA}, listed=[])
        fake, attest = world({"v1.13.0": {}, "v1.13.1": {}}, {"v1.13.0": a, "v1.13.1": b}), Attest(a, b)
        self.sync(fake, attest, ref="v1.13.0")
        ss.fetch(self.gh(fake), self.root, self.out, None, attest)
        before = self.files()
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)
        self.assertEqual(before, self.files())

    def test_a_picture_without_a_review_is_a_link(self):
        a = release("1.13.0", {"docs/beta.md": BETA}, images={"docs/images/setup-start.png": SHOT + b"changed"})
        ss.fetch(self.gh(world({"v1.13.0": {}}, {"v1.13.0": a})), self.root, self.out, None, Attest(a))
        report = {}
        ss.apply(self.root, self.out, report)
        page = self.text("site/docs/beta.html")
        self.assertNotIn("<img src=\"/assets/img/setup", page)
        self.assertIn('/blob/v1.13.0/docs/images/setup-start.png">Picture: Setup window</a> (on GitHub)', page)
        self.assertTrue(any("docs/images/setup-start.png` is not shown" in n for n in report["notes"]), report["notes"])

    def test_unused_documentation_pictures_are_removed_with_their_review(self):
        reviews = self.root / "security/reviewed-images.json"
        doc = json.loads(reviews.read_text(encoding="utf-8"))
        doc["images"]["assets/img/doc-old.png"] = {"sha256": hashlib.sha256(SHOT).hexdigest(), "reviewed": "2027-01-01",
                                                   "reviewed_by": "agent", "notes": "test"}
        reviews.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        self.put("site/assets/img/doc-old.png").write_bytes(SHOT)
        before = reviews.read_bytes()
        _, (_, changed) = self.first()
        self.assertFalse((self.root / "site/assets/img/doc-old.png").exists())
        self.assertIn("security/reviewed-images.json", changed)
        self.assertTrue((self.root / "site/assets/img/setup-start.png").exists())
        self.assertEqual(docs_site.review_removals_only(self.root, before), [])
        kept = self.put("before.json")
        kept.write_bytes(before)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ss.main(["check-reviews", "--repo", str(self.root), "--before", str(kept)]), 0)

    def test_review_changes_other_than_removals_are_refused(self):
        reviews = self.root / "security/reviewed-images.json"
        before = reviews.read_bytes()
        for change in (lambda d: d["images"].__setitem__("assets/img/new.png", {"reviewed_by": "owner"}),
                       lambda d: next(iter(d["images"].values())).__setitem__("reviewed_by", "owner2"),
                       lambda d: d["images"].pop(next(iter(d["images"]))),
                       lambda d: d.__setitem__("_about", "x")):
            doc = json.loads(before)
            change(doc)
            reviews.write_text(json.dumps(doc), encoding="utf-8")
            self.assertTrue(docs_site.review_removals_only(self.root, before))

    def test_only_allowed_paths_are_written_or_deleted(self):
        for writes in ({"site/privacy.html": b"x"}, {"infra/main.tf": b"x"}, {"content/app/docs/../../x.md": b"x"},
                       {"site/assets/site.css": b"x"}, {"site/faq.html": None}, {"site/assets/img/setup-start.png": None}):
            with self.subTest(writes), self.assertRaises(ss.SyncError):
                ss.write_files(self.root, writes)


class RepositoryPageTests(unittest.TestCase):
    """The committed pages. Read from the files, so they also hold while the content is maintained by hand."""

    def test_git_keeps_the_snapshot_byte_for_byte(self):
        # A guide with CRLF line endings must be committed as released, or its hash no longer matches.
        out = subprocess.run(["git", "check-attr", "text", "content/app/docs/x.md", "content/app/manifest.json"],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout
        self.assertEqual([line.rsplit(": ", 1)[1] for line in out.splitlines()], ["unset", "unset"])

    def test_every_stored_guide_has_its_page(self):
        names = {p.stem for p in (ROOT / "content/app/docs").glob("*.md")}
        self.assertIn("installation", names)
        self.assertEqual({p.stem for p in (ROOT / "site/docs").glob("*.html")}, names | {"index"})

    def test_site_pages_link_to_published_guides_on_the_site(self):
        published = docs_site.published_on_disk(ROOT)
        tag = "v" + ss.read_lock(ROOT)["app_version"]
        for page in sorted((ROOT / "site").glob("*.html")):
            if page.name not in docs_site.UNTOUCHED:
                text = page.read_text(encoding="utf-8")
                self.assertEqual(text, docs_site.relink(text, published, tag), page.name)


if __name__ == "__main__":
    unittest.main()
