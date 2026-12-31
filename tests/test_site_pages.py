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


class SetupFolder(unittest.TestCase):
    def test_pages_do_not_send_installer_users_to_the_folder_of_the_one_line_command(self):
        """The Windows installer uses wintelefluxana-setup and removes wintelefluxana\\setup, so only the pages that explain both may name it."""
        old = "C:\\Program Files\\wintelefluxana\\setup"
        named = {p.name: p.read_text(encoding="utf-8").count(old) for p in (ROOT / "site").glob("*.html")}
        self.assertEqual({k: v for k, v in named.items() if v}, {"configuration.html": 1, "get-started.html": 1})


if __name__ == "__main__":
    unittest.main()
