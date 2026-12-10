import importlib.util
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
            "<p>" + "AK" + "IA" + "ABCDEFGHIJKLMNOP" + "</p>": "sensitive pattern",
            "<p>192.168.1.10</p>": "sensitive pattern",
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


if __name__ == "__main__":
    unittest.main()
