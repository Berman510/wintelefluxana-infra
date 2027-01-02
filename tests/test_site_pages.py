import json
import re
import subprocess
import sys
import unittest

from helpers import ROOT

SITE = ROOT / "site"


class SharedPartsTests(unittest.TestCase):
    def test_shared_regions_and_sitemap_are_current(self):
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "tools/site-pages/pages.py"), "--check"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_links_from_before_the_redesign_still_work(self):
        for page, ids in json.loads((ROOT / "tests/fixtures/site-anchors.json").read_text(encoding="utf-8")).items():
            present = set(re.findall(r'\bid="([^"]+)"', (SITE / page).read_text(encoding="utf-8")))
            self.assertEqual(sorted(set(ids) - present), [], page)

    def test_no_unfinished_text(self):
        for page in SITE.glob("*.html"):
            self.assertNotRegex(page.read_text(encoding="utf-8"), r"\b(STUB|TODO|FIXME|Lorem)\b", page.name)


class PlatformDownloads(unittest.TestCase):
    TARBALL = "https://github.com/Berman510/wintelefluxana/releases/latest/download/wintelefluxana-linux-x64.tar.gz"

    @staticmethod
    def icons():
        sys.path.insert(0, str(ROOT / "tools/site-pages"))
        import pages
        return pages.WINDOWS_ICON, pages.LINUX_ICON

    def test_platform_icons_are_the_shared_drawings_and_never_stand_alone(self):
        windows, linux = self.icons()
        for page in [*SITE.glob("*.html"), *SITE.glob("docs/*.html")]:
            text = page.read_text(encoding="utf-8")
            for svg in re.findall(r'<svg class="os-icon".*?</svg>', text, re.S):
                self.assertIn(svg, (windows, linux), page.name)
            for link in re.findall(r'<a [^>]*>(?:(?!</a>).)*class="os-icon"(?:(?!</a>).)*</a>', text, re.S):
                label = re.sub(r"<[^>]+>", "", link).strip()
                self.assertRegex(label, r"Windows|Linux", f"{page.name}: {link[:80]}")
        self.assertIn('aria-hidden="true"', windows)
        self.assertIn('aria-hidden="true"', linux)

    def test_download_pages_offer_both_systems_with_an_installation_guide(self):
        for name in ("index.html", "download.html", "get-started.html"):
            text = (SITE / name).read_text(encoding="utf-8")
            for words, guide in (("Windows", r'(/get-started\.html|#requirements)'), ("Linux", r'/linux\.html#install')):
                self.assertRegex(text, rf'<div class="platform"><a class="button [a-z]+" href="[^"]+"><svg class="os-icon"(?:(?!</a>).)*<span>[^<]*{words}[^<]*</span></a>'
                                       rf'<a class="more" href="{guide}">', name)

    def test_only_tested_linux_systems_are_listed_as_tested(self):
        text = (SITE / "linux.html").read_text(encoding="utf-8")
        tested, planned = text.split('<h2 id="tested">')[1].split('<h3 id="planned">')
        self.assertEqual(re.findall(r'<span class="status ok">([^<]+)</span>', text), ["SteamOS with AMD graphics"])
        for name in ("CachyOS", "Bazzite"):
            self.assertNotIn(name, tested)
            self.assertIn(name, planned)
        self.assertIn(self.TARBALL, text)


class SetupFolder(unittest.TestCase):
    def test_pages_do_not_send_installer_users_to_the_folder_of_the_one_line_command(self):
        """The Windows installer uses wintelefluxana-setup and removes wintelefluxana\\setup, so only the pages that explain both may name it."""
        old = "C:\\Program Files\\wintelefluxana\\setup"
        named = {p.name: p.read_text(encoding="utf-8").count(old) for p in (ROOT / "site").glob("*.html")}
        self.assertEqual({k: v for k, v in named.items() if v}, {"configuration.html": 1, "get-started.html": 1})


if __name__ == "__main__":
    unittest.main()
