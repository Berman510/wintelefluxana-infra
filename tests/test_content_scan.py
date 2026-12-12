import hashlib
import struct
import unittest
import zlib

from helpers import ROOT  # noqa: F401  (adds scripts/ to sys.path)
import content_scan


def png(extra_chunks=()):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", ihdr) + b"".join(chunk(k, d) for k, d in extra_chunks)
    return b"\x89PNG\r\n\x1a\n" + body + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + chunk(b"IEND", b"")


def webp(*kinds):
    chunks = b"".join(k + struct.pack("<I", 2) + b"\x00\x00" for k in kinds)
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WEBP" + chunks


class TextRulesTests(unittest.TestCase):
    def rules(self, text):
        return [p.split(": ", 1)[1] for p in content_scan.scan_text("page.html", text)]

    def test_each_rule_fires(self):
        cases = {
            "AK" + "IA" + "ABCDEFGHIJKLMNOP": "AWS access key ID",
            "-----BEGIN RSA PRIVATE" + " KEY-----": "private key",
            "gh" + "p_" + "a" * 36: "GitHub token",
            "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + ".sig": "JSON web token",
            "arn:aws:iam::" + "1234567890" + "12:role/x": "AWS ARN with an account ID",
            "account " + "1234567890" + "12 here": "12-digit number (AWS account ID?)",
            "server 192.168.1.20 at home": "private or loopback IPv4 address",
            "http://169.254.169.254/latest": "private or loopback IPv4 address",
            "write to someone" + "@" + "example.com": "e-mail address",
            r"C:\Users\alice\AppData": "Windows user profile path",
            '<a href="http://example.com">': "plain http:// link",
        }
        for text, rule in cases.items():
            with self.subTest(rule):
                self.assertIn(rule, self.rules(text))

    def test_reports_line_but_never_the_match(self):
        secret = "AK" + "IA" + "ZZZZZZZZZZZZZZZZ"
        found = content_scan.scan_text("a.txt", "one\ntwo " + secret)
        self.assertEqual(found, ["a.txt:2: AWS access key ID"])
        self.assertNotIn(secret, "".join(found))

    def test_ordinary_site_text_passes(self):
        text = ('<svg xmlns="http://www.w3.org/2000/svg"></svg> %LOCALAPPDATA%\\wintelefluxana\\exports '
                'C:\\Program Files\\wintelefluxana sha256 0f3a1234567890123456789abcdef 1600 x 496 '
                'C:\\Users\\Public\\x @media(max-width:760px) v1.11.0 10.5 GB')
        self.assertEqual(content_scan.scan_text("x.html", text), [])


class ImageTests(unittest.TestCase):
    def test_clean_png_and_webp_have_no_metadata(self):
        self.assertEqual(content_scan.image_metadata("a.png", png([(b"sRGB", b"\x00")])), [])
        self.assertEqual(content_scan.image_metadata("a.webp", webp(b"VP8 ")), [])

    def test_metadata_is_refused(self):
        self.assertIn("tEXt", content_scan.image_metadata("a.png", png([(b"tEXt", b"Author\x00alice")]))[0])
        self.assertIn("eXIf", content_scan.image_metadata("a.png", png([(b"eXIf", b"MM")]))[0])
        self.assertIn("EXIF", content_scan.image_metadata("a.webp", webp(b"VP8X", b"EXIF"))[0])
        jpeg = b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", 8) + b"Exif\x00\x00" + b"\xff\xda"
        self.assertIn("APP1", content_scan.image_metadata("a.jpg", jpeg)[0])
        self.assertIn("unrecognised", content_scan.image_metadata("a.png", b"GIF89a")[0])

    def test_unreviewed_or_changed_image_fails(self):
        data = png()
        digest = hashlib.sha256(data).hexdigest()
        ok = {"assets/a.png": {"sha256": digest, "reviewed": "2026-12-12", "notes": "n"}}
        self.assertEqual(content_scan.scan_files([("assets/a.png", data)], ok), [])
        self.assertIn("has not been reviewed", content_scan.scan_files([("assets/a.png", data)], {})[0])
        changed = png([(b"sRGB", b"\x00")])
        self.assertIn("has not been reviewed", content_scan.scan_files([("assets/a.png", changed)], ok)[0])

    def test_stale_registry_entry_fails(self):
        stale = {"assets/gone.png": {"sha256": "0" * 64, "reviewed": "2026-12-12", "notes": "n"}}
        self.assertIn("not published", content_scan.scan_files([], stale)[0])

    def test_every_published_image_is_reviewed_and_clean(self):
        import site_manifest
        self.assertEqual(content_scan.scan_entries(site_manifest.build()), [])

    def test_registry_entries_need_a_review_record(self):
        for key, meta in content_scan.load_reviewed().items():
            self.assertRegex(meta["reviewed"], r"^\d{4}-\d{2}-\d{2}$", key)
            self.assertGreater(len(meta["notes"]), 20, key)
            self.assertIn(meta["reviewed_by"], ("owner", "agent"), key)

    def test_reviewer_must_be_recorded(self):
        import json
        import tempfile
        from pathlib import Path
        base = {"sha256": "0" * 64, "reviewed": "2026-12-12", "notes": "n"}
        for bad in (base, dict(base, reviewed_by="person"), dict(base, reviewed_by="")):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "r.json"
                path.write_text(json.dumps({"images": {"a.png": bad}}), encoding="utf-8")
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    content_scan.load_reviewed(path)

    def test_agent_reviews_are_not_reported_as_owner_approval(self):
        reviewed = {"a.png": {"reviewed_by": "agent"}, "b.png": {"reviewed_by": "owner"},
                    "c.png": {"reviewed_by": "agent"}}
        self.assertEqual(content_scan.not_owner_confirmed(["a.png", "b.png", "x.html"], reviewed), ["a.png"])
        self.assertIn("1 published image(s) were reviewed by an automated agent only",
                      content_scan.owner_notice(["a.png", "b.png"], reviewed))
        self.assertEqual(content_scan.owner_notice(["b.png"], reviewed), "")


if __name__ == "__main__":
    unittest.main()
