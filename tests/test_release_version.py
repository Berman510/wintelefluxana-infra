import importlib.util
import io
import json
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

    def test_write_updates_links_to_versioned_release_files(self):
        self.assertIn("download.html", crv.write("9.8.7", self.site))
        text = (self.site / "download.html").read_text(encoding="utf-8")
        for name in ("wintelefluxana-9.8.7.msi\"", "wintelefluxana-9.8.7.msi.sha256\""):
            self.assertIn(f"/releases/download/v9.8.7/{name}", text)
        self.assertNotRegex(text, r"/releases/download/v(?!9\.8\.7/)")


class FakeJsonOpener:
    def __init__(self, payload=None, error=None):
        self.payload, self.error, self.urls = payload, error, []

    def open(self, req, timeout=None):
        self.urls.append(req.full_url)
        if self.error:
            raise self.error
        return io.BytesIO(json.dumps(self.payload).encode())


class SourceMapTests(unittest.TestCase):
    def test_source_map_read_from_content_doc(self):
        smap = crv.source_map()
        self.assertIn("get-started.html", smap)
        self.assertIn("src/scripts/Install-Wizard.ps1", smap["get-started.html"])
        self.assertIn("docs/images/*", smap["index.html"])
        self.assertIn("docs/roadmap.md", smap["roadmap.html"])
        for page in smap:
            self.assertTrue((ROOT / "site" / page).is_file(), page)

    def test_changed_files_from_compare_api_without_token(self):
        opener = FakeJsonOpener({"files": [{"filename": "docs/roadmap.md"},
                                           {"filename": "docs/new.md", "previous_filename": "docs/old.md"}]})
        files = crv.changed_files("1.0.0", "1.1.0", opener=opener)
        self.assertEqual(files, ["docs/roadmap.md", "docs/new.md", "docs/old.md"])
        self.assertEqual(opener.urls, ["https://api.github.com/repos/Berman510/wintelefluxana/compare/v1.0.0...v1.1.0"])

    def test_pages_to_review_matches_paths_and_globs(self):
        smap = {"a.html": ["docs/roadmap.md"], "b.html": ["docs/images/*", "README.md"], "c.html": ["src/x.ps1"]}
        review = crv.pages_to_review(["docs/roadmap.md", "docs/images/cpu.png", "tests/t.ps1"], smap)
        self.assertEqual(review, {"a.html": ["docs/roadmap.md"], "b.html": ["docs/images/cpu.png"]})

    def test_report_lists_pages_and_unmapped_docs(self):
        opener = FakeJsonOpener({"files": [{"filename": "docs/roadmap.md"}, {"filename": "docs/unknown-guide.md"},
                                           {"filename": ".github/workflows/ci.yml"}]})
        text = crv.report_changes("1.0.0", "1.1.0", opener=opener)
        self.assertIn("roadmap.html: docs/roadmap.md", text)
        self.assertIn("no page maps: docs/unknown-guide.md", text)
        self.assertNotIn("ci.yml", text.split("no page maps:")[1])

    def test_report_survives_network_errors(self):
        text = crv.report_changes("1.0.0", "1.1.0", opener=FakeJsonOpener(error=urllib.error.URLError("offline")))
        self.assertIn("Could not list the application changes", text)


if __name__ == "__main__":
    unittest.main()
