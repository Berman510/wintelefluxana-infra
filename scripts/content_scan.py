#!/usr/bin/env python3
"""Final-content check for everything that is published to the website bucket.

Runs on the exact bytes that are uploaded: in CI through check-site.py, and in publish.py before any AWS call
(and on the generated deploy-manifest.json before it is uploaded). Nothing is sent anywhere.

Text files: credentials and key material, AWS account IDs and ARNs, private and loopback IPv4 addresses,
e-mail addresses, Windows profile paths and plain http:// links never belong on this public site.

Images: text scanners cannot read pixels, so every published image must be listed, by SHA-256, in
security/reviewed-images.json after a person has looked at it for user names, host names, addresses, serial
numbers, tokens and URLs. A new or changed image fails until it is reviewed. Image metadata (PNG text and EXIF
chunks, WebP EXIF/XMP, JPEG APP segments) is refused outright, because it is invisible when reviewing.

Usage: content_scan.py [SITE_DIR]
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEWERS = ("owner", "agent")
REVIEWED_IMAGES = ROOT / "security" / "reviewed-images.json"
TEXT_SUFFIXES = {".html", ".css", ".js", ".svg", ".txt", ".xml", ".json"}
IMAGE_SUFFIXES = {".png", ".webp", ".jpg", ".jpeg", ".ico"}

# (rule, pattern). Matches are reported by rule and line only, never echoed.
TEXT_RULES = [(name, re.compile(p)) for name, p in (
    ("AWS access key ID", r"\b(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b"),
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("JSON web token", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\."),
    ("Slack token", r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("AWS ARN with an account ID", r"\barn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d{12}:"),
    ("12-digit number (AWS account ID?)", r"(?<![\w.,-])\d{12}(?![\w.,-])"),
    ("private or loopback IPv4 address",
     r"\b(?:10|127)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|\b192\.168\.\d{1,3}\.\d{1,3}\b"
     r"|\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b|\b169\.254\.\d{1,3}\.\d{1,3}\b"),
    ("e-mail address", r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
    ("Windows user profile path", r"(?i)\b[A-Z]:\\(?:Users|Documents and Settings)\\(?!Public\b|Default\b)[^\\\s<\"']+"),
    # XML namespace URIs (xmlns="http://...") are identifiers, not links.
    ("plain http:// link", r'(?<!xmlns=")(?<!xmlns:xlink=")http://'),
)]

PNG_ALLOWED = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT",
               b"pHYs", b"bKGD", b"acTL", b"fcTL", b"fdAT"}
WEBP_ALLOWED = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}


def scan_text(name: str, text: str) -> list[str]:
    found = []
    for rule, pat in TEXT_RULES:
        for m in pat.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            found.append(f"{name}:{line}: {rule}")
    return found


def image_metadata(name: str, data: bytes) -> list[str]:
    """Metadata chunks that would be published unseen. Unknown formats are refused."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        i, bad = 8, []
        while i + 8 <= len(data):
            n, kind = struct.unpack(">I4s", data[i:i + 8])
            if kind not in PNG_ALLOWED:
                bad.append(kind.decode("latin-1"))
            i += 12 + n
        return [f"{name}: PNG metadata chunk {k} (remove it)" for k in sorted(set(bad))]
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        i, bad = 12, []
        while i + 8 <= len(data):
            kind, n = data[i:i + 4], struct.unpack("<I", data[i + 4:i + 8])[0]
            if kind not in WEBP_ALLOWED:
                bad.append(kind.decode("latin-1").strip())
            i += 8 + n + (n & 1)
        return [f"{name}: WebP metadata chunk {k} (remove it)" for k in sorted(set(bad))]
    if data.startswith(b"\xff\xd8"):
        i, bad = 2, []
        while i + 4 <= len(data) and data[i] == 0xFF and data[i + 1] not in (0xDA, 0xD9):
            marker, n = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
            if 0xE1 <= marker <= 0xEF or marker == 0xFE:      # APP1..APP15 (EXIF, XMP, ...) and comments
                bad.append(f"APP{marker - 0xE0}" if marker != 0xFE else "COM")
            i += 2 + n
        return [f"{name}: JPEG metadata segment {k} (remove it)" for k in sorted(set(bad))]
    if data.startswith(b"\x00\x00\x01\x00"):
        return []                                             # ICO: icon directory and bitmaps only
    return [f"{name}: unrecognised image format"]


def load_reviewed(path: Path = REVIEWED_IMAGES) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    images = doc.get("images", {})
    for key, meta in images.items():
        for field in ("sha256", "reviewed", "reviewed_by", "notes"):
            if not meta.get(field):
                raise ValueError(f"{path.name}: {key} needs {field}")
        if meta["reviewed_by"] not in REVIEWERS:
            raise ValueError(f"{path.name}: {key} reviewed_by must be one of {', '.join(REVIEWERS)}")
    return images


def not_owner_confirmed(published_keys, reviewed: dict | None = None) -> list[str]:
    """Published images whose only review was by an automated agent: recorded, but not approved by the owner."""
    reviewed = load_reviewed() if reviewed is None else reviewed
    return sorted(k for k in published_keys if k in reviewed and reviewed[k]["reviewed_by"] != "owner")


def owner_notice(published_keys, reviewed: dict | None = None) -> str:
    pending = not_owner_confirmed(published_keys, reviewed)
    if not pending:
        return ""
    return (f"Note: {len(pending)} published image(s) were reviewed by an automated agent only and are not owner "
            f"approvals: {', '.join(pending)}. To approve, look at each image and set reviewed_by to \"owner\" "
            f"in security/reviewed-images.json.")


def scan_files(files: list[tuple[str, bytes]], reviewed: dict | None = None) -> list[str]:
    """files: (published key, exact bytes). Returns problems; empty means clean."""
    reviewed = load_reviewed() if reviewed is None else reviewed
    problems = []
    for key, data in files:
        suffix = Path(key).suffix.lower()
        if suffix in TEXT_SUFFIXES:
            problems += scan_text(key, data.decode("utf-8"))
        elif suffix in IMAGE_SUFFIXES:
            problems += image_metadata(key, data)
            digest = hashlib.sha256(data).hexdigest()
            if reviewed.get(key, {}).get("sha256") != digest:
                problems.append(f"{key}: new or changed image ({digest[:12]}...) has not been reviewed for private "
                                f"information: look at it, then record it in security/reviewed-images.json")
        else:
            problems.append(f"{key}: no content check for this file type")
    published = {k for k, _ in files}
    problems += [f"security/reviewed-images.json lists {k}, which is not published (remove the entry)"
                 for k in sorted(set(reviewed) - published)]
    return problems


def scan_entries(entries: list[dict], reviewed: dict | None = None) -> list[str]:
    return scan_files([(e["key"], Path(e["path"]).read_bytes()) for e in entries], reviewed)


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import site_manifest
    argv = sys.argv[1:] if argv is None else argv
    entries = site_manifest.build(Path(argv[0]) if argv else site_manifest.DEFAULT_ROOT)
    problems = scan_entries(entries)
    for p in problems:
        print(p, file=sys.stderr)
    print(f"Published content: {len(entries)} files checked, {len(problems)} problem(s).")
    notice = owner_notice(e["key"] for e in entries)
    if notice:
        print(f"::notice::{notice}" if os.environ.get("GITHUB_ACTIONS") else notice)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
