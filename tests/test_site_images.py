import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("site_images", ROOT / "tools/site-pages/images.py")
images = importlib.util.module_from_spec(spec)
spec.loader.exec_module(images)


class ReviewedSourceTests(unittest.TestCase):
    """A copy may only inherit the review of the exact file that was reviewed."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "gaming.png"
        self.path.write_bytes(b"approved picture")
        self.entry = {"sha256": hashlib.sha256(b"approved picture").hexdigest(), "reviewed": "2026-12-29", "reviewed_by": "owner"}

    def test_reviewed_file_is_accepted(self):
        self.assertEqual(self.entry, images.review_of({"assets/img/gaming.png": self.entry}, self.path))

    def test_replaced_file_is_refused(self):
        self.path.write_bytes(b"another picture")
        with self.assertRaisesRegex(SystemExit, "gaming.png"):
            images.review_of({"assets/img/gaming.png": self.entry}, self.path)

    def test_unlisted_file_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "gaming.png"):
            images.review_of({}, self.path)


if __name__ == "__main__":
    unittest.main()
