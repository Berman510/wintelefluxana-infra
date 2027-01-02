import importlib.util
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

spec = importlib.util.spec_from_file_location("check_site", ROOT / "scripts" / "check-site.py")
check_site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_site)


class CheckSiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.site = Path(self.tmp) / "site"
        shutil.copytree(ROOT / "site", self.site)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def errors(self):
        return "\n".join(check_site.check(self.site))

    def inject(self, html):
        p = self.site / "404.html"
        p.write_text(p.read_text(encoding="utf-8").replace("</main>", html + "</main>"), encoding="utf-8")

    def test_current_site_passes(self):
        self.assertEqual(self.errors(), "")

    def test_csp_breaking_content_rejected(self):
        cases = {
            "<script>alert(1)</script>": "Inline <script>",
            '<p style="color:red">x</p>': "Inline style",
            "<style>p{}</style>": "Inline <style>",
            '<button onclick="x()">x</button>': "event handler",
            '<script src="https://cdn.example.com/x.js"></script>': "external subresource",
            '<img src="https://example.com/x.png" alt="">': "external subresource",
            '<link rel="stylesheet" href="https://fonts.example.com/x.css">': "external subresource",
            '<a href="http://example.com">x</a>': "non-HTTPS",
            '<a href="javascript:alert(1)">x</a>': "unsafe URL",
            '<a href="/missing.html">x</a>': "missing local asset",
            '<a href="#nope">x</a>': "missing anchor",
            '<a href="https://example.com" target="_blank">x</a>': "noopener",
            "<p>" + "AK" + "IA" + "ABCDEFGHIJKLMNOP" + "</p>": "AWS access key ID",
            "<p>192.168.1.10</p>": "private or loopback IPv4 address",
        }
        original = (self.site / "404.html").read_text(encoding="utf-8")
        for html, contains in cases.items():
            with self.subTest(html):
                (self.site / "404.html").write_text(original, encoding="utf-8")
                self.inject(html)
                self.assertIn(contains, self.errors())

    def test_unsafe_svg_rejected(self):
        logo = self.site / "assets" / "logo.svg"
        original = logo.read_text(encoding="utf-8")
        for snippet, contains in {
            "<script>alert(1)</script>": "<script>",
            '<image href="https://example.com/x.png"/>': "external reference",
            '<rect onload="x()"/>': "event handler",
            "<foreignObject></foreignObject>": "foreignObject",
        }.items():
            with self.subTest(snippet):
                logo.write_text(original.replace("</svg>", snippet + "</svg>"), encoding="utf-8")
                self.assertIn(contains, self.errors())

    def test_unexpected_files_rejected(self):
        for name in (".env", "backup.tfstate", "crash.log", "assets/.hidden.css", "Upper.html"):
            with self.subTest(name):
                p = self.site / name
                p.write_text("x")
                self.assertNotEqual(self.errors(), "")
                p.unlink()

    def test_canonical_url_required(self):
        p = self.site / "index.html"
        p.write_text(p.read_text(encoding="utf-8").replace("https://wtfa.bermanoc.net/\">", "https://example.com/\">", 1),
                     encoding="utf-8")
        self.assertIn("canonical", self.errors())


class SiteWideChecksTests(unittest.TestCase):
    """Metadata, accessibility and inventory checks added for the launch pass."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.site = Path(self.tmp) / "site"
        shutil.copytree(ROOT / "site", self.site)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, name, old, new, count=1):
        p = self.site / name
        text = p.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture text not found in {name}")
        p.write_text(text.replace(old, new, count), encoding="utf-8")

    def errors(self):
        return "\n".join(check_site.check(self.site))

    def assertRejected(self, contains):
        self.assertIn(contains, self.errors())

    def test_every_page_has_its_own_canonical_and_social_metadata(self):
        self.edit("features.html", '<link rel="canonical" href="https://wtfa.bermanoc.net/features.html">',
                  '<link rel="canonical" href="https://wtfa.bermanoc.net/">')
        self.assertRejected("features.html: canonical URL must be https://wtfa.bermanoc.net/features.html")

    def test_social_image_must_be_local_and_present(self):
        (self.site / "assets" / "social-card.png").unlink()
        self.assertRejected("og:image must be a file on this site")

    def test_duplicate_titles_and_descriptions_rejected(self):
        index = (self.site / "index.html").read_text(encoding="utf-8")
        title = re.search(r"<title>.*?</title>", index).group(0)
        p = self.site / "features.html"
        p.write_text(re.sub(r"<title>.*?</title>", title, p.read_text(encoding="utf-8")), encoding="utf-8")
        self.assertRejected("title duplicates")

    def test_missing_open_graph_rejected(self):
        self.edit("dashboards.html", '<meta name="twitter:card" content="summary_large_image">', "")
        self.assertRejected("dashboards.html: missing twitter:card")

    def test_heading_structure(self):
        self.edit("benchmarking.html", "<h2 ", "<h4 ")
        self.assertRejected("heading level jumps")
        shutil.copy(ROOT / "site" / "benchmarking.html", self.site / "benchmarking.html")
        self.edit("benchmarking.html", "</h1>", "</h1><h1>Second</h1>")
        self.assertRejected("exactly one <h1>")

    def test_images_need_alt_and_dimensions(self):
        self.edit("index.html", '<img src="/assets/img/dashboard-overview.webp" width="1584" height="762" alt=',
                  '<img src="/assets/img/dashboard-overview.webp" alt=')
        self.assertRejected("without width and height")

    def test_scrollable_regions_are_keyboard_accessible(self):
        self.edit("get-started.html", '<pre tabindex="0">', "<pre>")
        self.assertRejected("<pre> without tabindex")
        shutil.copy(ROOT / "site" / "get-started.html", self.site / "get-started.html")
        self.edit("get-started.html", 'tabindex="0" role="region"', 'role="region"')
        self.assertRejected("table-wrap needs")

    def test_empty_table_header_rejected(self):
        self.edit("how-it-works.html", "<th>", "<th></th><th>")
        self.assertRejected("empty <th>")

    def test_sitemap_matches_pages(self):
        self.edit("sitemap.xml", "<url><loc>https://wtfa.bermanoc.net/benchmarking.html</loc></url>", "")
        self.assertRejected("sitemap.xml: missing https://wtfa.bermanoc.net/benchmarking.html")

    def test_release_markers_must_agree(self):
        self.edit("index.html", 'data-release="version">v', 'data-release="version">v9', 1)
        self.assertRejected("Release version markers disagree")

    def test_duplicate_table_region_labels_rejected(self):
        p = self.site / "configuration.html"
        text = p.read_text(encoding="utf-8")
        labels = re.findall(r'class="table-wrap"[^>]*aria-label="([^"]+)"', text)
        self.assertGreater(len(labels), 1)
        p.write_text(text.replace(f'aria-label="{labels[1]}"', f'aria-label="{labels[0]}"'), encoding="utf-8")
        self.assertRejected("share the label")

    def test_cross_page_anchor_must_exist(self):
        self.edit("index.html", 'href="/dashboards.html#gaming-gpu"', 'href="/dashboards.html#no-such-section"')
        self.assertRejected("points to a missing anchor in dashboards.html")

    def test_srcset_files_must_exist_and_count_as_used(self):
        (self.site / "assets/img/gaming-800.webp").unlink()
        self.assertRejected("missing local asset /assets/img/gaming-800.webp")

    def test_image_dimensions_must_match_the_file(self):
        self.edit("index.html", 'dashboard-overview.webp" width="1584"', 'dashboard-overview.webp" width="1600"')
        self.assertRejected("dashboard-overview.webp is 1584x762 pixels, but the page says 1600x762")

    def test_image_size_agrees_with_every_published_format(self):
        sizes = {p.name: check_site.image_size(p) for p in sorted((ROOT / "site/assets").rglob("*")) if p.suffix in (".png", ".webp")}
        self.assertTrue(all(sizes.values()), sizes)

    def test_external_srcset_rejected(self):
        self.edit("index.html", 'srcset="/assets/img/gaming-800.webp', 'srcset="https://example.com/a.webp')
        self.assertRejected("external subresource https://example.com/a.webp")

    def test_stylesheet_files_must_be_local_and_exist(self):
        css = self.site / "assets/site.css"
        original = css.read_text(encoding="utf-8")
        for link, contains in {"https://example.com/x.svg": "must be a root-relative file", "//example.com/x.svg": "must be a root-relative file",
                               "data:image/svg+xml,x": "must be a root-relative file", "/assets/none.svg": "missing local asset"}.items():
            with self.subTest(link):
                css.write_text(original + f"\n.x{{background:url('{link}')}}", encoding="utf-8")
                self.assertRejected(contains)

    def test_release_file_links_must_match_the_shown_version(self):
        self.edit("download.html", "/releases/download/v", "/releases/download/v9")
        self.assertRejected("Release version markers disagree")

    def test_newest_release_links_must_name_a_published_file(self):
        self.edit("linux.html", "latest/download/wintelefluxana-linux-x64.tar.gz\"", "latest/download/wintelefluxana-linux.tar.gz\"")
        self.assertRejected("no release file is called 'wintelefluxana-linux.tar.gz'")

    def test_unreferenced_publishable_file_rejected(self):
        (self.site / "assets" / "img" / "stray.png").write_bytes(
            (self.site / "assets" / "img" / "gpu-row.png").read_bytes())
        self.assertRejected("assets/img/stray.png: published but not referenced")


if __name__ == "__main__":
    unittest.main()
