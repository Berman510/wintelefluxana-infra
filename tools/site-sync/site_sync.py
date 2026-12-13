#!/usr/bin/env python3
"""Synchronize website content from the application's latest stable release (docs/website-content-contract.md).

From 1.13.0 the application attaches three assets to each release: website-content-X.Y.Z.manifest.json,
website-content-X.Y.Z.zip and its .sha256, built and attested by its release workflow. This tool finds the
latest stable release, resolves its exact commit, downloads those assets, verifies their build attestations
(`gh attestation verify`), the archive hash, the manifest's identity (kind, version, tag, source commit, known
content schema) and every file's size and SHA-256, unpacks the archive without trusting it, validates the
sections it renders, and renders them into marked regions of the existing pages with templates kept in this
repository. Nothing from the application is executed; text is escaped and only **bold**, `code` and
allow-listed links become HTML.

  site_sync.py status                       # latest available release vs the version the site is verified against
  site_sync.py fetch --out DIR [--ref TAG]  # download and verify a snapshot (read-only; no repository writes)
  site_sync.py apply --snapshot DIR         # write the snapshot, the lock and the rendered pages into this checkout
  site_sync.py render [--check] [--version] # re-render the pages from the stored snapshot (--check: compare only)

Standard library plus the GitHub CLI for attestation checks. Network access: GitHub's REST API and release
downloads for one fixed public repository.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_REPO = "Berman510/wintelefluxana"
API = "https://api.github.com"
DOWNLOAD = f"https://github.com/{SOURCE_REPO}/releases/download/"
SIGNER = f"{SOURCE_REPO}/.github/workflows/release.yml"
KIND = "wintelefluxana-website-content"
CONTENT_SCHEMAS = {1}  # content schemas this renderer knows; anything else is refused
ARCHIVE_ROOT = "website-content/"
LOCK = Path("content/app-content.lock.json")
STORE = Path("content/app")  # the verified snapshot: manifest.json and content.json, byte for byte
LIMITS = {"api": 2 << 20, "manifest": 256 << 10, "checksum": 1024, "archive": 40 << 20, "file": 5 << 20,
          "content": 1 << 20, "unpacked": 60 << 20, "files": 256}
VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
REVISION_TAG = re.compile(r"^website-v(\d+\.\d+\.\d+)-r([1-9]\d{0,3})$")
COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
ARCHIVE_PATH = re.compile(r"^(?:content\.json|content\.schema\.json|derived\.json|README\.md|LICENSE|"
                          r"docs/[A-Za-z0-9_-][A-Za-z0-9._-]*\.md|docs/images/[a-z0-9][a-z0-9-]*\.png)$")
IMAGE_PATH = re.compile(r"^docs/images/[a-z0-9][a-z0-9-]*\.png$")

# Generated regions: page -> region names. Each appears exactly once in its page, between
# <!-- wtfa:generated NAME --> and <!-- /wtfa:generated NAME --> on their own lines.
REGIONS = {
    "roadmap.html": ("roadmap.recent", "roadmap.next", "roadmap.later"),
    "compatibility.html": ("compatibility.pc", "compatibility.software", "compatibility.stack"),
}
PAGES = ("index.html", "roadmap.html", "compatibility.html")  # pages the sync may change (index: version markers)
WRITABLE = {LOCK.as_posix(), (STORE / "manifest.json").as_posix(), (STORE / "content.json").as_posix()} | {
    f"site/{p}" for p in PAGES}
LOCK_KEYS = {"schema", "source_repository", "app_version", "release_tag", "release_commit", "content_release",
             "content_revision", "source_commit", "content_schema", "manifest_sha256", "archive_sha256",
             "content_sha256", "origin", "note"}


class SyncError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def semver(tag: str) -> tuple[int, int, int] | None:
    m = VERSION.match(tag or "")
    return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]


def doc_base(tag: str) -> str:
    return f"https://github.com/{SOURCE_REPO}/blob/{tag}/"


# ================================================================ GitHub (read-only, one repository)

class GitHub:
    """Minimal read-only client. `opener` is injectable for tests."""

    def __init__(self, token: str | None = None, opener=None, retries: int = 2, pause: float = 3.0):
        self.token, self.opener, self.retries, self.pause = token, opener or urllib.request.build_opener(), retries, pause
        self.calls = 0

    def _get(self, url: str, headers: dict, limit: int, missing_ok: bool) -> bytes | None:
        last = None
        for attempt in range(self.retries + 1):
            self.calls += 1
            try:
                with self.opener.open(urllib.request.Request(url, headers=headers), timeout=60) as resp:
                    declared = resp.headers.get("Content-Length")
                    if declared is not None and int(declared) > limit:
                        raise SyncError(f"{url}: {declared} bytes is over the {limit}-byte limit")
                    body = resp.read(limit + 1)
                    if len(body) > limit:
                        raise SyncError(f"{url}: over the {limit}-byte limit")
                    if declared is not None and len(body) != int(declared):
                        raise SyncError(f"{url}: incomplete download ({len(body)} of {declared} bytes)")
                    return body
            except urllib.error.HTTPError as e:
                if e.code == 404 and missing_ok:
                    return None
                last = f"HTTP {e.code}"
                if e.code < 500 and e.code != 429:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = str(getattr(e, "reason", e))
            if attempt < self.retries:
                time.sleep(self.pause)
        raise SyncError(f"GitHub request failed: {url} ({last})")

    def get(self, path: str, missing_ok: bool = False) -> bytes | None:
        if not path.startswith(f"/repos/{SOURCE_REPO}/"):
            raise SyncError(f"Refusing a request outside {SOURCE_REPO}: {path}")
        headers = {"User-Agent": "wtfa-site-sync", "X-GitHub-Api-Version": "2022-11-28", "Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return self._get(API + path, headers, LIMITS["api"], missing_ok)

    def download(self, url: str, limit: int) -> bytes:
        """A public release asset. No token is sent: the download redirects to another host."""
        if not url.startswith(DOWNLOAD) or ".." in url or "?" in url:
            raise SyncError(f"Refusing a download outside {DOWNLOAD}: {url}")
        return self._get(url, {"User-Agent": "wtfa-site-sync", "Accept": "application/octet-stream"}, limit, False)

    def json(self, path: str, missing_ok: bool = False):
        body = self.get(path, missing_ok=missing_ok)
        if body is None:
            return None
        try:
            return json.loads(body)
        except ValueError as e:
            raise SyncError(f"{path}: not JSON ({e})") from None


def resolve_tag(gh: GitHub, tag: str) -> str:
    """Tag name -> commit ID (lightweight or annotated)."""
    obj = ((gh.json(f"/repos/{SOURCE_REPO}/git/ref/tags/{tag}") or {}).get("object")) or {}
    for _ in range(3):
        if obj.get("type") == "commit":
            if not COMMIT.match(obj.get("sha", "")):
                raise SyncError(f"Tag {tag} points at an invalid commit ID")
            return obj["sha"]
        if obj.get("type") != "tag" or not COMMIT.match(obj.get("sha", "")):
            raise SyncError(f"Tag {tag} does not resolve to a commit")
        obj = ((gh.json(f"/repos/{SOURCE_REPO}/git/tags/{obj['sha']}") or {}).get("object")) or {}
    raise SyncError(f"Tag {tag}: too many levels of tags")


def releases(gh: GitHub) -> list[dict]:
    data = gh.json(f"/repos/{SOURCE_REPO}/releases?per_page=100")
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise SyncError("Release list is not a list of releases")
    return [r for r in data if not r.get("draft") and r.get("published_at")]


def latest_stable(gh: GitHub, published: list[dict]) -> tuple[str, list[str]]:
    """The newest published, non-prerelease vX.Y.Z release and every stable tag (newest first). Cross-checked with
    GitHub's own "latest release": a disagreement is an error, not a guess."""
    stable = sorted({r["tag_name"] for r in published if not r.get("prerelease") and semver(r.get("tag_name", ""))},
                    key=semver, reverse=True)
    if not stable:
        raise SyncError("No published stable release found")
    marked = (gh.json(f"/repos/{SOURCE_REPO}/releases/latest") or {}).get("tag_name")
    if marked != stable[0]:
        raise SyncError(f"GitHub marks {marked!r} as the latest release, but the newest stable tag is {stable[0]}; not guessing")
    return stable[0], stable


def content_release(published: list[dict], tag: str) -> tuple[dict, int]:
    """The newest documentation-only content release (website-vX.Y.Z-rN) for `tag`, else the release itself."""
    best, best_n = next(r for r in published if r.get("tag_name") == tag), 0
    for r in published:
        m = REVISION_TAG.match(r.get("tag_name", ""))
        if m and "v" + m.group(1) == tag and int(m.group(2)) > best_n:
            best, best_n = r, int(m.group(2))
    return best, best_n


def asset(release: dict, name: str) -> dict | None:
    found = [a for a in release.get("assets") or [] if isinstance(a, dict) and a.get("name") == name]
    if len(found) > 1:
        raise SyncError(f"Release {release.get('tag_name')} has {len(found)} assets named {name}")
    if found and (found[0].get("state", "uploaded") != "uploaded" or type(found[0].get("size")) is not int):
        raise SyncError(f"Asset {name} is not completely uploaded")
    return found[0] if found else None


def gh_attestation(path: Path) -> None:
    """Verify the file's build provenance: signed by the application's release workflow in its own repository."""
    try:
        r = subprocess.run(["gh", "attestation", "verify", str(path), "--repo", SOURCE_REPO, "--signer-workflow", SIGNER],
                           capture_output=True, text=True, timeout=180, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SyncError(f"Could not run gh attestation verify: {e}") from None
    if r.returncode != 0:
        raise SyncError(f"Attestation check failed for {path.name}: {(r.stderr or r.stdout).strip()[-400:]}")


# ================================================================ validation

def strict_json(data: bytes, what: str):
    def no_dupes(pairs):
        names = [k for k, _ in pairs]
        if len(names) != len(set(names)):
            raise SyncError(f"{what}: repeated key")
        return dict(pairs)

    def no_constants(c):
        raise SyncError(f"{what}: {c} is not allowed")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=no_dupes, parse_constant=no_constants)
    except UnicodeDecodeError:
        raise SyncError(f"{what}: not UTF-8") from None
    except ValueError as e:
        raise SyncError(f"{what}: not valid JSON ({e})") from None


def need(obj, required: dict, what: str) -> None:
    """Required keys and their types. Additional keys are allowed: the contract adds fields without a new schema."""
    if not isinstance(obj, dict):
        raise SyncError(f"{what}: must be an object")
    for k, t in required.items():
        if k not in obj or not (type(obj[k]) is t if t in (int, bool) else isinstance(obj[k], t)):
            raise SyncError(f"{what}: {k!r} is missing or not {t.__name__}")


def validate_manifest(data: bytes, version: str, tag: str, revision: int) -> dict:
    if len(data) > LIMITS["manifest"]:
        raise SyncError("Manifest is too large")
    m = strict_json(data, "manifest")
    need(m, {"schema": int, "kind": str, "contentSchema": int, "appVersion": str, "tag": str, "sourceCommit": str,
             "contentRevision": int, "archive": dict, "files": list, "screenshots": list, "documentation": dict}, "manifest")
    if m["schema"] != 1 or m["kind"] != KIND:
        raise SyncError(f"Manifest schema {m['schema']!r} / kind {m['kind']!r} is not 1 / {KIND}")
    if m["contentSchema"] not in CONTENT_SCHEMAS:
        raise SyncError(f"Content schema {m['contentSchema']} is not one this renderer knows {sorted(CONTENT_SCHEMAS)}; keeping the last good content")
    if (m["appVersion"], m["tag"], m["contentRevision"]) != (version, tag, revision):
        raise SyncError(f"Manifest is for {m['appVersion']!r} {m['tag']!r} revision {m['contentRevision']!r}, "
                        f"expected {version} {tag} revision {revision}")
    if not COMMIT.match(m["sourceCommit"]):
        raise SyncError("Manifest sourceCommit is not a commit ID")
    a = m["archive"]
    need(a, {"name": str, "sha256": str, "bytes": int, "root": str}, "manifest archive")
    if a["name"] != f"website-content-{version}.zip" or a["root"] != ARCHIVE_ROOT or not HEX64.match(a["sha256"]) \
            or not 0 < a["bytes"] <= LIMITS["archive"]:
        raise SyncError("Manifest archive: unexpected name, root, hash or size")
    if not 0 < len(m["files"]) <= LIMITS["files"]:
        raise SyncError("Manifest files: must be a non-empty list within the limit")
    seen, total = {}, 0
    for i, f in enumerate(m["files"]):
        need(f, {"path": str, "sha256": str, "bytes": int, "mediaType": str}, f"manifest files[{i}]")
        p = f["path"]
        if not ARCHIVE_PATH.match(p) or ".." in p or p in seen:
            raise SyncError(f"Manifest files[{i}]: path {p!r} is not allowed")
        if not HEX64.match(f["sha256"]) or not 0 <= f["bytes"] <= (LIMITS["content"] if p == "content.json" else LIMITS["file"]):
            raise SyncError(f"Manifest files[{i}]: invalid hash or size")
        seen[p] = f
        total += f["bytes"]
    if "content.json" not in seen:
        raise SyncError("Manifest does not list content.json")
    if total > LIMITS["unpacked"]:
        raise SyncError("Manifest files are too large in total")
    for i, s in enumerate(m["screenshots"]):
        need(s, {"path": str, "sha256": str}, f"manifest screenshots[{i}]")
        if not IMAGE_PATH.match(s["path"]) or seen.get(s["path"], {}).get("sha256") != s["sha256"]:
            raise SyncError(f"Manifest screenshots[{i}]: not a listed image with the same hash")
    need(m["documentation"], {"baseUrl": str}, "manifest documentation")
    if m["documentation"]["baseUrl"] != doc_base(tag):
        raise SyncError(f"Manifest documentation.baseUrl is not {doc_base(tag)}")
    return m


def unpack(archive: bytes, manifest: dict) -> dict[str, bytes]:
    """Read the ZIP in memory: exactly the manifest's files under the root, no links, directories, encryption or
    unusual compression, each size and SHA-256 as listed. Nothing is written to disk."""
    if len(archive) != manifest["archive"]["bytes"] or sha256(archive) != manifest["archive"]["sha256"]:
        raise SyncError("Archive size or SHA-256 does not match the manifest")
    listed = {f["path"]: f for f in manifest["files"]}
    out: dict[str, bytes] = {}
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive))
        infos = zf.infolist()
        if len(infos) != len(listed):
            raise SyncError(f"Archive has {len(infos)} entries; the manifest lists {len(listed)}")
        for info in infos:
            name = info.filename
            rel = name[len(ARCHIVE_ROOT):] if name.startswith(ARCHIVE_ROOT) else None
            mode = info.external_attr >> 16
            if rel not in listed or rel in out or info.is_dir() or "\\" in name:
                raise SyncError(f"Archive entry {name!r} is not a listed file")
            if info.flag_bits & 0x1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise SyncError(f"Archive entry {name!r} is encrypted or uses unsupported compression")
            if mode and (stat.S_ISLNK(mode) or not stat.S_ISREG(mode) or mode & 0o111):
                raise SyncError(f"Archive entry {name!r} is a link, special file or executable")
            if info.file_size != listed[rel]["bytes"]:
                raise SyncError(f"Archive entry {name!r} has the wrong size")
            with zf.open(info) as fh:
                data = fh.read(listed[rel]["bytes"] + 1)
            if len(data) != listed[rel]["bytes"] or sha256(data) != listed[rel]["sha256"]:
                raise SyncError(f"Archive entry {name!r} does not match its listed size and SHA-256")
            out[rel] = data
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError, RuntimeError, ValueError) as e:
        raise SyncError(f"Archive is not a readable ZIP: {e}") from None
    return out


TOKEN = re.compile(r"`([^`]+)`|\*\*|\[([^\[\]]+)\]\(([^()\s]+)\)")
SITE_HREF = re.compile(r"^(?:/(?:[a-z0-9-]+\.html)?(?:#[a-z0-9-]+)?|#[a-z0-9-]+|"
                       r"https://github\.com/Berman510/wintelefluxana(?:/[A-Za-z0-9._~/%-]*)?(?:#[a-z0-9-]+)?)$")
DOC_HREF = re.compile(r"^(?:README\.md|docs/[A-Za-z0-9_-][A-Za-z0-9._-]*\.md)(?:#[a-z0-9-]+)?$")
TEXT_CHARS = re.compile(r"^[^\x00-\x08\x0b-\x1f\x7f  ‪-‮⁦-⁩]*$")


def inline(text, what: str, base: str, links: bool = True, max_len: int = 2000) -> str:
    """Inline markup to HTML: **bold**, `code`, [text](href). Hrefs: site pages and anchors, the application's GitHub
    pages, or application docs (docs/x.md#anchor), which point at the documented release. Everything else is escaped."""
    if not isinstance(text, str) or not text.strip() or len(text) > max_len or not TEXT_CHARS.match(text) or "\n" in text:
        raise SyncError(f"{what}: must be one line of 1..{max_len} characters, without control characters")
    out, pos, bold = [], 0, False
    for m in TOKEN.finditer(text):
        out.append(plain(text[pos:m.start()], what))
        if m.group(1) is not None:
            out.append(f"<code>{html.escape(m.group(1), quote=False)}</code>")
        elif m.group(0) == "**":
            out.append("</b>" if bold else "<b>")
            bold = not bold
        else:
            href = m.group(3)
            if links and DOC_HREF.match(href) and ".." not in href:
                href = base + href
            elif not links or not SITE_HREF.match(href):
                raise SyncError(f"{what}: link target {m.group(3)!r} is not allowed")
            out.append(f'<a href="{html.escape(href)}">{inline(m.group(2), what, base, links=False)}</a>')
        pos = m.end()
    out.append(plain(text[pos:], what))
    if bold:
        raise SyncError(f"{what}: unbalanced **")
    return "".join(out)


def plain(s: str, what: str) -> str:
    if any(c in s for c in "`*[]"):
        raise SyncError(f"{what}: stray markup character in {s!r}")
    return html.escape(s, quote=False)


def item_text(x, what: str):
    """A list item is a string or an object with "text" (and, from the application, a "source")."""
    if isinstance(x, dict):
        need(x, {"text": str}, what)
        return x["text"]
    return x


LEVELS = ("ok", "partial", "none")


def validate_content(data: bytes, schema: int, version: str, base: str) -> dict:
    """The sections this site renders, checked strictly; other sections are the application's and are ignored.
    Returns them with every text field already rendered to safe HTML."""
    if len(data) > LIMITS["content"]:
        raise SyncError("Content file is too large")
    c = strict_json(data, "content")
    need(c, {"schema": int}, "content")
    if c["schema"] != schema or schema not in CONTENT_SCHEMAS:
        raise SyncError(f"Content schema {c['schema']} is not the expected {schema}")
    if "roadmap" not in c or "compatibility" not in c:
        raise SyncError("Content has no roadmap and compatibility sections, which this site renders; keeping the last good content")
    out = {"version": version, "roadmap": {}, "compatibility": {}}
    need(c["roadmap"], {"recent": list, "next": list, "later": list}, "roadmap")
    for k in ("recent", "next", "later"):
        items = c["roadmap"][k]
        if not 0 < len(items) <= 40:
            raise SyncError(f"roadmap.{k}: must have 1..40 items")
        out["roadmap"][k] = [inline(item_text(x, f"roadmap.{k}[{i}]"), f"roadmap.{k}[{i}]", base) for i, x in enumerate(items)]
    need(c["compatibility"], {"pc": list, "software": list, "stack": list}, "compatibility")
    for table in ("pc", "software", "stack"):
        rows = c["compatibility"][table]
        if not 0 < len(rows) <= 60:
            raise SyncError(f"compatibility.{table}: must have 1..60 rows")
        done = []
        for i, row in enumerate(rows):
            w = f"compatibility.{table}[{i}]"
            need(row, {"item": str, "level": str, "label": str, "notes": str}, w)
            if row["level"] not in LEVELS:
                raise SyncError(f"{w}: level must be one of {LEVELS}")
            done.append({"item": inline(row["item"], w + ".item", base, max_len=200), "level": row["level"],
                         "label": inline(row["label"], w + ".label", base, links=False, max_len=60),
                         "notes": inline(row["notes"], w + ".notes", base)})
        out["compatibility"][table] = done
    return out


# ================================================================ rendering (templates owned by this repository)

def render_regions(c: dict) -> dict[str, str]:
    r = c["roadmap"]

    def items(xs, wrap="{}"):
        return "".join(f"<li>{wrap.format(x)}</li>\n" for x in xs)
    regions = {
        "roadmap.recent": "<ul>\n" + items(r["recent"]) + "</ul>\n",
        "roadmap.next": f"<p>In priority order, as of the application's roadmap for {c['version']}:</p>\n"
                        '<ol class="steps">\n' + items(r["next"], "<p>{}</p>") + "</ol>\n",
        "roadmap.later": "<ul>\n" + items(r["later"]) + "</ul>\n",
    }
    for table, rows in c["compatibility"].items():
        regions[f"compatibility.{table}"] = "<tbody>\n" + "".join(
            f'<tr><td>{x["item"]}</td><td><span class="status {x["level"]}">{x["label"]}</span></td>'
            f'<td>{x["notes"]}</td></tr>\n' for x in rows) + "</tbody>"
    return regions


def region_re(name: str) -> re.Pattern:
    n = re.escape(name)
    return re.compile(rf"(<!-- wtfa:generated {n} -->\n)(.*?)(<!-- /wtfa:generated {n} -->)", re.S)


def fill(page: str, text: str, regions: dict[str, str]) -> str:
    found = set(re.findall(r"<!-- /?wtfa:generated ([a-z.]+) -->", text))
    if found != set(REGIONS[page]):
        raise SyncError(f"{page}: generated regions {sorted(found)} are not {sorted(REGIONS[page])}")
    for name in REGIONS[page]:
        pat = region_re(name)
        if len(pat.findall(text)) != 1:
            raise SyncError(f"{page}: region {name} must appear exactly once")
        body = regions[name] if regions[name].endswith("\n") else regions[name] + "\n"
        text = pat.sub(lambda m: m.group(1) + body + m.group(3), text)
    return text


def set_version(text: str, version: str) -> str:
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_release_version as crv  # trusted: this repository's own script
    text = crv.TEXT_MARKER.sub(lambda m: m.group(1) + version + m.group(3), text)
    return crv.META_MARKER.sub(lambda m: m.group(1) + version + m.group(3), text)


def render_site(root: Path, content: dict) -> dict[str, str]:
    """Page path -> new text (only pages that change)."""
    regions = render_regions(content)
    changed = {}
    for page in PAGES:
        path = root / "site" / page
        old = path.read_text(encoding="utf-8")
        new = set_version(fill(page, old, regions) if page in REGIONS else old, content["version"])
        if new != old:
            changed[f"site/{page}"] = new
    return changed


# ================================================================ snapshot, lock, apply

def read_lock(root: Path) -> dict:
    try:
        lock = json.loads((root / LOCK).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SyncError(f"Cannot read {LOCK}: {e}") from None
    if not isinstance(lock, dict) or set(lock) != LOCK_KEYS:
        raise SyncError(f"{LOCK}: unexpected keys")
    if lock["source_repository"] != SOURCE_REPO or lock["schema"] != 1 or lock["origin"] not in ("manual", "sync") \
            or not semver("v" + str(lock["app_version"])):
        raise SyncError(f"{LOCK}: wrong repository, schema, origin or version")
    return lock


def write_lock(root: Path, lock: dict) -> bytes:
    body = (json.dumps(lock, indent=1, sort_keys=True) + "\n").encode()
    return body


def fetch(gh: GitHub, root: Path, out: Path, ref: str | None = None, attest=gh_attestation) -> dict:
    """Download and verify a snapshot into `out`. Returns the plan; writes nothing into the repository.
    state: up-to-date | update | no-contract."""
    lock = read_lock(root)
    published = releases(gh)
    latest, stable = latest_stable(gh, published)
    tag = ref or latest
    if not semver(tag) or tag not in stable:
        raise SyncError(f"{tag!r} is not a published stable release of {SOURCE_REPO}")
    version = tag[1:]
    release_commit = resolve_tag(gh, tag)
    source, revision = content_release(published, tag)
    plan = {"latest_available": latest[1:], "verified": lock["app_version"], "target": version, "release_tag": tag,
            "release_commit": release_commit, "content_release": source["tag_name"], "content_revision": revision,
            "pinned": bool(ref),
            "superseded": [t[1:] for t in stable if semver("v" + lock["app_version"]) < semver(t) < semver(tag)]}
    if lock["origin"] == "sync" and (lock["release_commit"], lock["content_release"]) == (release_commit, source["tag_name"]):
        return {**plan, "state": "up-to-date"}
    name = f"website-content-{version}"
    found = {n: asset(source, n) for n in (f"{name}.manifest.json", f"{name}.zip", f"{name}.zip.sha256")}
    if not found[f"{name}.manifest.json"]:
        if revision:
            raise SyncError(f"{source['tag_name']} has no {name}.manifest.json")
        return {**plan, "state": "no-contract"}
    if not all(found.values()):
        raise SyncError(f"{source['tag_name']} has an incomplete set of website content assets")
    caps = {f"{name}.manifest.json": LIMITS["manifest"], f"{name}.zip": LIMITS["archive"], f"{name}.zip.sha256": LIMITS["checksum"]}
    blobs = {}
    for n, a in found.items():
        expected = f"{DOWNLOAD}{source['tag_name']}/{n}"
        if a.get("browser_download_url") != expected:
            raise SyncError(f"Asset {n} has an unexpected download address")
        blobs[n] = gh.download(expected, caps[n])
        if len(blobs[n]) != a["size"]:
            raise SyncError(f"Asset {n}: downloaded {len(blobs[n])} bytes, the release lists {a['size']}")
    raw, archive = blobs[f"{name}.manifest.json"], blobs[f"{name}.zip"]
    manifest = validate_manifest(raw, version, tag, revision)
    if revision == 0 and manifest["sourceCommit"] != release_commit:
        raise SyncError(f"Manifest sourceCommit {manifest['sourceCommit']} is not {tag}'s commit {release_commit}")
    if revision:
        cmp = gh.json(f"/repos/{SOURCE_REPO}/compare/{release_commit}...{manifest['sourceCommit']}") or {}
        if cmp.get("status") not in ("ahead", "identical"):
            raise SyncError(f"{source['tag_name']}: sourceCommit is not a descendant of {tag}")
    checksum = blobs[f"{name}.zip.sha256"].decode("ascii", "replace").split()
    if checksum != [manifest["archive"]["sha256"], f"{name}.zip"]:
        raise SyncError(f"{name}.zip.sha256 does not match the manifest")
    with tempfile.TemporaryDirectory() as tmp:  # attestations are checked on exact downloaded bytes
        for n in (f"{name}.zip", f"{name}.manifest.json"):
            (Path(tmp) / n).write_bytes(blobs[n])
            attest(Path(tmp) / n)
    files = unpack(archive, manifest)
    validate_content(files["content.json"], manifest["contentSchema"], version, manifest["documentation"]["baseUrl"])
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "manifest.json").write_bytes(raw)
    (out / "content.json").write_bytes(files["content.json"])
    plan.update(state="update", source_commit=manifest["sourceCommit"], content_schema=manifest["contentSchema"],
                manifest_sha256=sha256(raw), archive_sha256=manifest["archive"]["sha256"],
                content_sha256=sha256(files["content.json"]), screenshots=screenshot_report(root, manifest))
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return plan


def screenshot_report(root: Path, manifest: dict) -> list[dict]:
    """Application screenshots whose hash changed since the verified snapshot, and whether this exact image has a
    privacy review here (security/reviewed-images.json). Images are never copied into the site automatically."""
    reviewed = {e["sha256"] for e in json.loads((root / "security/reviewed-images.json").read_text(encoding="utf-8"))["images"].values()}
    old = {}
    try:
        old = {s["path"]: s["sha256"] for s in json.loads((root / STORE / "manifest.json").read_bytes())["screenshots"]}
    except (OSError, ValueError, KeyError, TypeError):
        old = {}
    return [{"path": s["path"], "sha256": s["sha256"], "previous": old.get(s["path"]), "reviewed": s["sha256"] in reviewed}
            for s in manifest["screenshots"] if old.get(s["path"]) != s["sha256"]]


def apply(root: Path, snapshot: Path) -> list[str]:
    """Re-validate a snapshot (the artifact is not trusted) and write it, the lock and the rendered pages."""
    for p in snapshot.iterdir():
        if p.name not in ("manifest.json", "content.json", "plan.json") or p.is_symlink() or not p.is_file():
            raise SyncError(f"Unexpected snapshot entry: {p.name}")
    plan = json.loads((snapshot / "plan.json").read_text(encoding="utf-8"))
    raw, data = (snapshot / "manifest.json").read_bytes(), (snapshot / "content.json").read_bytes()
    version, tag, revision = plan["target"], plan["release_tag"], plan["content_revision"]
    if not semver(tag) or tag != "v" + version or not COMMIT.match(plan.get("release_commit", "")):
        raise SyncError("Snapshot plan is invalid")
    manifest = validate_manifest(raw, version, tag, revision)
    listed = next(f for f in manifest["files"] if f["path"] == "content.json")
    if sha256(data) != listed["sha256"] or len(data) != listed["bytes"]:
        raise SyncError("Snapshot content does not match its manifest")
    if revision == 0 and manifest["sourceCommit"] != plan["release_commit"]:
        raise SyncError("Snapshot manifest is not from the release commit")
    content = validate_content(data, manifest["contentSchema"], version, manifest["documentation"]["baseUrl"])
    pages = render_site(root, content)
    lock = {"schema": 1, "source_repository": SOURCE_REPO, "app_version": version, "release_tag": tag,
            "release_commit": plan["release_commit"], "content_release": plan["content_release"],
            "content_revision": revision, "source_commit": manifest["sourceCommit"],
            "content_schema": manifest["contentSchema"], "manifest_sha256": sha256(raw),
            "archive_sha256": manifest["archive"]["sha256"], "content_sha256": sha256(data), "origin": "sync",
            "note": "Written by tools/site-sync from the attested release assets; the website content is verified against this release."}
    writes = {(STORE / "manifest.json").as_posix(): raw, (STORE / "content.json").as_posix(): data,
              LOCK.as_posix(): write_lock(root, lock)}
    writes.update({k: v.encode("utf-8") for k, v in pages.items()})
    return write_files(root, writes)


def write_files(root: Path, writes: dict[str, bytes]) -> list[str]:
    changed = []
    for rel, body in sorted(writes.items()):
        if rel not in WRITABLE:
            raise SyncError(f"Refusing to write {rel}")
        target = root / rel
        if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
            raise SyncError(f"Refusing to write through a link: {rel}")
        if not target.exists() or target.read_bytes() != body:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(body)
            changed.append(rel)
    return changed


def stored_content(root: Path) -> dict:
    """The locked snapshot, validated."""
    lock = read_lock(root)
    data = (root / STORE / "content.json").read_bytes()
    if sha256(data) != lock["content_sha256"]:
        raise SyncError(f"{STORE}/content.json does not match the lock"
                        + ("; run site_sync.py render" if lock["origin"] == "manual" else
                           ": synchronized content is changed only by the sync (or a revert of it)"))
    base = doc_base(lock["release_tag"])
    if lock["origin"] == "sync":
        raw = (root / STORE / "manifest.json").read_bytes()
        if sha256(raw) != lock["manifest_sha256"]:
            raise SyncError(f"{STORE}/manifest.json does not match the lock")
        m = validate_manifest(raw, lock["app_version"], lock["release_tag"], lock["content_revision"])
        base = m["documentation"]["baseUrl"]
    return validate_content(data, lock["content_schema"], lock["app_version"], base)


def relock_manual(root: Path, version: str | None) -> None:
    """For hand-maintained content (origin manual): record the edited content's hash, and a new verified version."""
    lock = read_lock(root)
    if lock["origin"] != "manual":
        raise SyncError("Synchronized content is changed only by the sync (or a revert of it)")
    data = (root / STORE / "content.json").read_bytes()
    v = version or lock["app_version"]
    if not semver("v" + v):
        raise SyncError("--version must look like 1.12.3")
    validate_content(data, lock["content_schema"], v, doc_base("v" + v))
    if v != lock["app_version"]:
        lock.update(app_version=v, release_tag="v" + v, content_release="v" + v, release_commit=None, source_commit=None)
    lock["content_sha256"] = sha256(data)
    write_files(root, {LOCK.as_posix(): write_lock(root, lock)})


def check(root: Path = ROOT) -> list[str]:
    """Pages whose generated regions or version markers differ from the stored, locked snapshot."""
    return sorted(render_site(root, stored_content(root)))


# ================================================================ pull request text and branch decisions

def pr_body(plan: dict, changed: list[str]) -> str:
    lines = [f"Website content from **wintelefluxana {plan['target']}**"
             + (f" (documentation-only revision `{plan['content_release']}`)" if plan["content_revision"] else "") + ".", "",
             f"- Latest available release: {plan['latest_available']}" + (" (pinned to an older release: rollback)" if plan["pinned"] else ""),
             f"- Site content verified against, before this PR: {plan['verified']}",
             f"- Release `{plan['release_tag']}` at `{plan['release_commit']}`; content from `{plan['content_release']}`, "
             f"source commit `{plan.get('source_commit')}`, content schema {plan.get('content_schema')}",
             f"- Archive SHA-256 `{plan.get('archive_sha256')}`, manifest `{plan.get('manifest_sha256')}`, content.json "
             f"`{plan.get('content_sha256')}`; both assets' build attestations verified against the application's release workflow"]
    if plan.get("superseded"):
        lines.append(f"- Also covers the releases in between: {', '.join(plan['superseded'])}")
    lines += ["", "Changed files:"] + [f"- `{c}`" for c in changed]
    shots = plan.get("screenshots") or []
    if shots:
        lines += ["", "**Screenshots changed in the application** (not copied into the site; copy or recapture, review "
                  "for private details, and record in `security/reviewed-images.json` by exact hash):"]
        lines += [f"- `{s['path']}` `{s['sha256'][:12]}`: " + ("an identical image is already reviewed here" if s["reviewed"] else "not reviewed")
                  for s in shots]
    lines += ["", "Generated by `.github/workflows/site-sync.yml`. Before merging: run CI on this branch "
              "(`gh workflow run ci.yml --ref content-sync/app`; pull requests opened with the workflow token do not "
              "start workflows), read the rendered pages, and check that prose outside the generated regions still "
              "matches this release (docs/website-content.md). Merging does not publish: publication stays the "
              "reviewed `operation=publish` run.", "", "<!-- wtfa-site-sync -->"]
    return "\n".join(lines)


def branch_decision(remote_message: str | None, remote_lock: dict | None, new_lock: dict, same_tree: bool,
                    open_pr: bool) -> str:
    """What to do with the single sync branch (content-sync/app):
    create    no branch yet
    refuse    the branch head was not written by the sync (someone pushed to it): never overwrite
    unchanged the branch already holds exactly this
    push      new content (consolidates a superseded release), or the same content rebuilt on a newer master
    declined  the same content was already proposed and its pull request was closed without merging"""
    if remote_message is None:
        return "create"
    if "Content-Sync: wtfa-site-sync" not in remote_message:
        return "refuse"
    same = bool(remote_lock) and all(remote_lock.get(k) == new_lock.get(k) for k in ("content_release", "source_commit", "archive_sha256"))
    if same and not open_pr:
        return "declined"
    if same and same_tree:
        return "unchanged"
    return "push"


# ================================================================ CLI

def output(**kv) -> None:
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            for k, v in kv.items():
                fh.write(f"{k}={v}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    f = sub.add_parser("fetch")
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--ref", help="a stable release tag (vX.Y.Z) to pin, for rollback; default the latest")
    a_ = sub.add_parser("apply")
    a_.add_argument("--snapshot", type=Path, required=True)
    a_.add_argument("--pr-body", type=Path)
    r = sub.add_parser("render")
    r.add_argument("--check", action="store_true")
    r.add_argument("--version", help="hand-maintained content only: the release it is now verified against")
    d = sub.add_parser("decide", help="sync branch decision (used by the workflow)")
    d.add_argument("--remote-message", type=Path)
    d.add_argument("--remote-lock", type=Path)
    d.add_argument("--same-tree", action="store_true")
    d.add_argument("--open-pr", action="store_true")
    for p in (s, f, a_, r, d):
        p.add_argument("--repo", type=Path, default=ROOT)
    a = ap.parse_args(argv)
    root = a.repo.resolve()
    try:
        if a.cmd in ("status", "fetch"):
            gh = GitHub(os.environ.get("GH_TOKEN"))
            if a.cmd == "status":
                lock = read_lock(root)
                latest, _ = latest_stable(gh, releases(gh))
                print(f"Latest available release: {latest[1:]}. Site content verified against: {lock['app_version']} ({lock['origin']}).")
                return 0
            if a.ref and not semver(a.ref):
                raise SyncError("--ref must be a release tag such as v1.13.0")
            plan = fetch(gh, root, a.out, a.ref)
            output(state=plan["state"], target=plan["target"], latest=plan["latest_available"], verified=plan["verified"])
            msg = {"up-to-date": f"Up to date: the site is verified against {plan['content_release']}.",
                   "no-contract": f"{plan['release_tag']} publishes no website content assets (the contract starts with "
                                  f"1.13.0). The site stays verified against {plan['verified']}; update it by hand (docs/website-content.md).",
                   "update": f"New content: {plan['content_release']} (site verified against {plan['verified']})."}[plan["state"]]
            print(msg + f" Latest available release: {plan['latest_available']}. Requests: {gh.calls}.")
            return 0
        if a.cmd == "decide":
            msg = a.remote_message.read_text(encoding="utf-8") if a.remote_message and a.remote_message.exists() else None
            try:
                rlock = json.loads(a.remote_lock.read_text(encoding="utf-8")) if a.remote_lock and a.remote_lock.exists() else None
            except ValueError:
                rlock = None
            decision = branch_decision(msg, rlock, read_lock(root), a.same_tree, a.open_pr)
            print(decision)
            output(decision=decision)
            return 0
        if a.cmd == "apply":
            changed = apply(root, a.snapshot)
            if a.pr_body:
                a.pr_body.write_text(pr_body(json.loads((a.snapshot / "plan.json").read_text(encoding="utf-8")), changed), encoding="utf-8")
            print("\n".join(changed) or "Nothing changed.")
            return 0
        if a.cmd == "render":
            if not a.check:
                if read_lock(root)["origin"] == "manual":
                    relock_manual(root, a.version)
                elif a.version:
                    raise SyncError("--version is only for hand-maintained content")
            pages = render_site(root, stored_content(root))
            if a.check:
                if pages:
                    print(f"Generated content differs from the locked snapshot in: {', '.join(sorted(pages))}. Edit "
                          "content/app/content.json (or let the sync do it), then run site_sync.py render.", file=sys.stderr)
                    return 1
                print("Generated regions match the locked snapshot.")
                return 0
            for rel, text in pages.items():
                (root / rel).write_text(text, encoding="utf-8", newline="\n")
            print("\n".join(pages) or "Nothing changed.")
            return 0
    except SyncError as e:
        print(f"site-sync: {e}", file=sys.stderr)
        output(state="error")
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
