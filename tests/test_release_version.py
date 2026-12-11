import importlib.util
import shutil
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path

from helpers import ROOT

spec = importlib.util.spec_from_file_location("check_release_version", ROOT / "scripts" / "check_release_version.py")
crv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crv)


class FakeOpener:
    def __init__(self, location, code=302):
        self.location, self.code = location, code

    def open(self, req, timeout=None):
        headers = Message()
        headers["Location"] = self.location
        raise urllib.error.HTTPError(req.full_url, self.code, "Found", headers, None)


class ReleaseVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT / "site", self.tmp / "site")
        self.site = self.tmp / "site"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_latest_release_read_from_redirect(self):
        v = crv.latest_release(opener=FakeOpener("https://github.com/Berman510/wintelefluxana/releases/tag/v2.3.4"))
        self.assertEqual(v, "2.3.4")

    def test_unexpected_redirect_fails_closed(self):
        with self.assertRaises(RuntimeError):
            crv.latest_release(opener=FakeOpener("https://github.com/login"))

    def test_site_has_consistent_markers_on_homepage(self):
        found = crv.markers(self.site)
        self.assertIn("index.html", found)
        self.assertEqual(len(set().union(*found.values())), 1)
        text = (self.site / "index.html").read_text(encoding="utf-8")
        self.assertIn('itemprop="softwareVersion"', text)

    def test_write_updates_text_and_meta_markers(self):
        changed = crv.write("9.8.7", self.site)
        self.assertIn("index.html", changed)
        self.assertEqual(set().union(*crv.markers(self.site).values()), {"9.8.7"})
        text = (self.site / "index.html").read_text(encoding="utf-8")
        self.assertIn('content="9.8.7" data-release="version"', text)
        self.assertIn('data-release="version">v9.8.7<', text)


if __name__ == "__main__":
    unittest.main()
