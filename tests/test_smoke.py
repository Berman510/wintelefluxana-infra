import hashlib
import unittest

from helpers import ROOT

import site_manifest
import smoke_test
from smoke_test import Response
from wtfa_common import EXPECTED_HEADERS, GuardError, MANIFEST_KEY

BASE = "https://wtfa.bermanoc.net"
REV = "c" * 40


class FakeSite:
    """Serves the real site/ files with production-like behaviour; tests then break one thing at a time."""

    def __init__(self):
        entries = site_manifest.build(ROOT / "site")
        self.manifest = site_manifest.manifest_document(entries, REV)
        self.files = {e["key"]: open(e["path"], "rb").read() for e in entries}
        self.headers = dict(EXPECTED_HEADERS)
        self.live_revision = REV
        self.redirect = (301, f"{BASE}/")
        self.not_found_status = 404
        self.tamper = None

    def __call__(self, url):
        if url.startswith("http://"):
            status, loc = self.redirect
            return Response(status, {"location": loc}, b"")
        path = url[len(BASE) + 1:] or "index.html"
        if path == MANIFEST_KEY:
            import json
            return Response(200, {}, json.dumps({**self.manifest, "revision": self.live_revision}).encode())
        if path in self.files:
            body = self.files[path]
            if path == self.tamper:
                body += b"<!-- tampered -->"
            return Response(200, dict(self.headers), body)
        return Response(self.not_found_status, dict(self.headers), self.files["404.html"])


class SmokeTests(unittest.TestCase):
    def check(self, site):
        return smoke_test.verify(BASE, site.manifest, fetch=site)

    def assertFails(self, site, contains):
        with self.assertRaises(GuardError) as ctx:
            self.check(site)
        self.assertIn(contains, str(ctx.exception))

    def test_healthy_site_passes(self):
        results = self.check(FakeSite())
        self.assertTrue(any("Live revision" in r for r in results))

    def test_changed_asset_detected(self):
        for key in ("assets/site.css", "assets/site.js", "assets/logo.svg", "index.html"):
            with self.subTest(key):
                site = FakeSite()
                site.tamper = key
                self.assertFails(site, "does not match")

    def test_old_revision_detected(self):
        site = FakeSite()
        site.live_revision = "d" * 40
        self.assertFails(site, "not the published revision")

    def test_missing_security_headers_detected(self):
        for header in EXPECTED_HEADERS:
            with self.subTest(header):
                site = FakeSite()
                del site.headers[header]
                self.assertFails(site, "")

    def test_hsts_must_not_include_subdomains(self):
        site = FakeSite()
        site.headers["strict-transport-security"] = "max-age=31536000; includeSubDomains"
        self.assertFails(site, "Strict-Transport-Security")

    def test_weakened_csp_detected(self):
        site = FakeSite()
        site.headers["content-security-policy"] = EXPECTED_HEADERS["content-security-policy"].replace(
            "script-src 'self'", "script-src 'self' 'unsafe-inline'")
        self.assertFails(site, "content-security-policy")

    def test_missing_https_redirect_detected(self):
        site = FakeSite()
        site.redirect = (200, "")
        self.assertFails(site, "HTTPS")

    def test_custom_404_required(self):
        site = FakeSite()
        site.not_found_status = 200
        self.assertFails(site, "404")


class ManifestTests(unittest.TestCase):
    def test_manifest_hashes_match_files(self):
        for e in site_manifest.build(ROOT / "site"):
            self.assertEqual(hashlib.sha256(open(e["path"], "rb").read()).hexdigest(), e["sha256"])

    def test_upload_order_puts_index_last(self):
        order = [e["key"] for e in site_manifest.upload_order(site_manifest.build(ROOT / "site"))]
        self.assertEqual(order[-1], "index.html")
        first_html = next(i for i, k in enumerate(order) if k.endswith(".html"))
        self.assertTrue(all(not k.endswith(".html") for k in order[:first_html]))
        self.assertTrue(all(k.endswith(".html") for k in order[first_html:]))


if __name__ == "__main__":
    unittest.main()
