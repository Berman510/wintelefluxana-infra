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


if __name__ == "__main__":
    unittest.main()
