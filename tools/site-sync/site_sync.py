#!/usr/bin/env python3
"""Synchronize website content from the application's latest stable release (docs/website-content-contract.md).

The application repository publishes, at each release tag, a manifest (website/manifest.json) and a content file
(website/site-content.json): structured, website-ready text. This tool finds the latest stable release, resolves
its exact commit, downloads only the files the manifest lists, checks their sizes and SHA-256 hashes, validates
the content against a strict schema, and renders it into marked regions of the existing pages with templates
kept in this repository. Nothing from the application repository is executed; text is escaped and only a small
inline markup (**bold**, `code`, [links](allow-listed)) becomes HTML.

  site_sync.py status                       # latest available release vs the version the site is verified against
  site_sync.py fetch --out DIR [--ref TAG]  # download and verify a snapshot (read-only; no repository writes)
  site_sync.py apply --snapshot DIR         # write the snapshot, the lock and the rendered pages into this checkout
  site_sync.py render [--check]             # re-render the pages from the stored snapshot (--check: compare only)

Standard library only. Network access is GitHub's REST API for one fixed public repository.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_REPO = "Berman510/wintelefluxana"
API = "https://api.github.com"
MANIFEST_PATH = "website/manifest.json"
CONTENT_PATH = "website/site-content.json"
MANIFEST_SCHEMA = "wtfa-website-manifest/1"
CONTENT_SCHEMA = "wtfa-website-content/1"
LOCK = Path("content/app-content.lock.json")
STORE = Path("content/app")  # the verified snapshot: manifest.json and site-content.json, byte for byte
LIMITS = {"api": 1 << 20, "manifest": 64 << 10, "content": 512 << 10, "image": 5 << 20, "total": 40 << 20, "files": 64}
VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
CONTENT_TAG = re.compile(r"^refs/tags/content/v(\d+\.\d+\.\d+)-r([1-9]\d{0,3})$")
COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
IMAGE_PATH = re.compile(r"^docs/images/[a-z0-9][a-z0-9-]{0,62}\.png$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")

# Generated regions: page -> region names. Each appears exactly once in its page, between
# <!-- wtfa:generated NAME --> and <!-- /wtfa:generated NAME --> on their own lines.
REGIONS = {
    "roadmap.html": ("roadmap.recent", "roadmap.next", "roadmap.later"),
    "compatibility.html": ("compatibility.pc", "compatibility.software", "compatibility.stack"),
}
# Every path the sync may change in this repository. Anything else in a sync commit is refused.
WRITABLE = {LOCK.as_posix(), (STORE / "manifest.json").as_posix(), (STORE / "site-content.json").as_posix()} | {
    f"site/{p}" for p in ("index.html", "roadmap.html", "compatibility.html")}


class SyncError(Exception):
    pass


class NoContract(SyncError):
    """The release publishes no website content manifest (the contract is not adopted for it)."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def semver(tag: str) -> tuple[int, int, int] | None:
    m = VERSION.match(tag or "")
    return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]


# ================================================================ GitHub API (read-only, one repository)

class GitHub:
    """Minimal read-only client. `opener` is injectable for tests."""

    def __init__(self, token: str | None = None, opener=None, retries: int = 2, pause: float = 3.0):
        self.token, self.opener, self.retries, self.pause = token, opener or urllib.request.build_opener(), retries, pause
        self.calls = 0

    def get(self, path: str, limit: int = LIMITS["api"], raw: bool = False, missing_ok: bool = False) -> bytes | None:
        if not path.startswith(f"/repos/{SOURCE_REPO}/"):
            raise SyncError(f"Refusing a request outside {SOURCE_REPO}: {path}")
        headers = {"User-Agent": "wtfa-site-sync", "X-GitHub-Api-Version": "2022-11-28",
                   "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        last = None
        for attempt in range(self.retries + 1):
            self.calls += 1
            try:
                with self.opener.open(urllib.request.Request(API + path, headers=headers), timeout=30) as resp:
                    declared = resp.headers.get("Content-Length")
                    if declared is not None and int(declared) > limit:
                        raise SyncError(f"{path}: {declared} bytes is over the {limit}-byte limit")
                    body = resp.read(limit + 1)
                    if len(body) > limit:
                        raise SyncError(f"{path}: over the {limit}-byte limit")
                    if declared is not None and len(body) != int(declared):
                        raise SyncError(f"{path}: incomplete download ({len(body)} of {declared} bytes)")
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
        raise SyncError(f"GitHub API request failed: {path} ({last})")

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
    ref = gh.json(f"/repos/{SOURCE_REPO}/git/ref/tags/{tag}")
    obj = (ref or {}).get("object") or {}
    for _ in range(3):
        if obj.get("type") == "commit":
            sha = obj.get("sha", "")
            if not COMMIT.match(sha):
                raise SyncError(f"Tag {tag} points at an invalid commit ID")
            return sha
        if obj.get("type") != "tag" or not COMMIT.match(obj.get("sha", "")):
            raise SyncError(f"Tag {tag} does not resolve to a commit")
        obj = (gh.json(f"/repos/{SOURCE_REPO}/git/tags/{obj['sha']}") or {}).get("object") or {}
    raise SyncError(f"Tag {tag}: too many levels of tags")


def latest_stable(gh: GitHub) -> tuple[str, list[str]]:
    """The newest published, non-draft, non-prerelease vX.Y.Z release, and every stable tag (newest first).
    Cross-checked with GitHub's own "latest release": a disagreement is an error, not a guess."""
    releases = gh.json(f"/repos/{SOURCE_REPO}/releases?per_page=100")
    if not isinstance(releases, list):
        raise SyncError("Release list is not a list")
    stable = sorted({r["tag_name"] for r in releases if isinstance(r, dict) and not r.get("draft")
                     and not r.get("prerelease") and r.get("published_at") and semver(r.get("tag_name", ""))},
                    key=semver, reverse=True)
    if not stable:
        raise SyncError("No published stable release found")
    marked = (gh.json(f"/repos/{SOURCE_REPO}/releases/latest") or {}).get("tag_name")
    if marked != stable[0]:
        raise SyncError(f"GitHub marks {marked!r} as the latest release, but the newest stable tag is {stable[0]}; not guessing")
    return stable[0], stable


def content_ref(gh: GitHub, tag: str, release_commit: str) -> tuple[str, str, int]:
    """The newest documentation-only content tag (content/vX.Y.Z-rN) for this release, if any, else the release.
    A content tag must point at a descendant of the release commit."""
    version = tag[1:]
    refs = gh.json(f"/repos/{SOURCE_REPO}/git/matching-refs/tags/content/{tag}-r") or []
    best = None
    for r in refs if isinstance(refs, list) else []:
        m = CONTENT_TAG.match(r.get("ref", "")) if isinstance(r, dict) else None
        if m and m.group(1) == version and (best is None or int(m.group(2)) > best[1]):
            best = (r["ref"][len("refs/tags/"):], int(m.group(2)))
    if not best:
        return tag, release_commit, 0
    commit = resolve_tag(gh, best[0])
    cmp = gh.json(f"/repos/{SOURCE_REPO}/compare/{release_commit}...{commit}") or {}
    if cmp.get("status") not in ("ahead", "identical"):
        raise SyncError(f"{best[0]} is not a descendant of {tag} (compare status {cmp.get('status')!r})")
    return best[0], commit, best[1]


# ================================================================ validation

def strict_json(data: bytes, what: str):
    def no_dupes(pairs):
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise SyncError(f"{what}: repeated key")
        return dict(pairs)
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=no_dupes,
                          parse_constant=lambda c: (_ for _ in ()).throw(SyncError(f"{what}: {c} is not allowed")))
    except UnicodeDecodeError:
        raise SyncError(f"{what}: not UTF-8") from None
    except ValueError as e:
        raise SyncError(f"{what}: not valid JSON ({e})") from None


def keys(obj, required: set[str], optional: set[str], what: str) -> None:
    if not isinstance(obj, dict):
        raise SyncError(f"{what}: must be an object")
    extra, missing = set(obj) - required - optional, required - set(obj)
    if extra or missing:
        raise SyncError(f"{what}: unexpected keys {sorted(extra)} / missing keys {sorted(missing)}")


def validate_manifest(data: bytes, version: str, revision: int) -> dict:
    if len(data) > LIMITS["manifest"]:
        raise SyncError("Manifest is too large")
    m = strict_json(data, "manifest")
    keys(m, {"schema", "app_version", "content_revision", "files"}, set(), "manifest")
    if m["schema"] != MANIFEST_SCHEMA:
        raise SyncError(f"Manifest schema {m['schema']!r} is not {MANIFEST_SCHEMA}")
    if m["app_version"] != version or m["content_revision"] != revision or type(m["content_revision"]) is not int:
        raise SyncError(f"Manifest is for {m['app_version']!r} revision {m['content_revision']!r}, expected {version} revision {revision}")
    files = m["files"]
    if not isinstance(files, list) or not files or len(files) > LIMITS["files"]:
        raise SyncError("Manifest files: must be a non-empty list within the limit")
    seen, total = set(), 0
    for i, f in enumerate(files):
        keys(f, {"path", "sha256", "size"}, set(), f"manifest files[{i}]")
        p, size = f["path"], f["size"]
        if not isinstance(p, str) or p in seen or not (p == CONTENT_PATH or IMAGE_PATH.match(p)):
            raise SyncError(f"Manifest files[{i}]: path {p!r} is not allowed")
        if not isinstance(f["sha256"], str) or not HEX64.match(f["sha256"]):
            raise SyncError(f"Manifest files[{i}]: invalid sha256")
        cap = LIMITS["content"] if p == CONTENT_PATH else LIMITS["image"]
        if type(size) is not int or not 0 < size <= cap:
            raise SyncError(f"Manifest files[{i}]: size must be 1..{cap}")
        seen.add(p)
        total += size
    if CONTENT_PATH not in seen:
        raise SyncError(f"Manifest does not list {CONTENT_PATH}")
    if total > LIMITS["total"]:
        raise SyncError("Manifest files are too large in total")
    return m


TOKEN = re.compile(r"`([^`]+)`|\*\*|\[([^\[\]]+)\]\(([^()\s]+)\)")
HREF = re.compile(r"^(?:/(?:[a-z0-9-]+\.html)?(?:#[a-z0-9-]+)?|#[a-z0-9-]+|"
                  r"https://github\.com/Berman510/wintelefluxana(?:/[A-Za-z0-9._~/%-]*)?(?:#[a-z0-9-]+)?)$")
TEXT_CHARS = re.compile(r"^[^\x00-\x08\x0b-\x1f\x7f  ‪-‮⁦-⁩]*$")


def inline(text, what: str, links: bool = True, max_len: int = 2000) -> str:
    """Inline markup to HTML: **bold**, `code`, [text](href) with allow-listed targets. Everything else is escaped."""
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
            if not links or not HREF.match(m.group(3)):
                raise SyncError(f"{what}: link target {m.group(3)!r} is not allowed")
            out.append(f'<a href="{html.escape(m.group(3))}">{inline(m.group(2), what, links=False)}</a>')
        pos = m.end()
    out.append(plain(text[pos:], what))
    if bold:
        raise SyncError(f"{what}: unbalanced **")
    return "".join(out)


def plain(s: str, what: str) -> str:
    if any(c in s for c in "`*[]"):
        raise SyncError(f"{what}: stray markup character in {s!r}")
    return html.escape(s, quote=False)


def text_list(v, what: str, max_items: int = 40) -> list[str]:
    if not isinstance(v, list) or not 0 < len(v) <= max_items:
        raise SyncError(f"{what}: must be a list of 1..{max_items} items")
    return [inline(x, f"{what}[{i}]") for i, x in enumerate(v)]


LEVELS = ("ok", "partial", "none")


def validate_content(data: bytes, version: str) -> dict:
    """Strict schema check; returns the content with every text field already rendered to safe HTML."""
    if len(data) > LIMITS["content"]:
        raise SyncError("Content file is too large")
    c = strict_json(data, "content")
    keys(c, {"schema", "app_version", "roadmap", "compatibility"}, set(), "content")
    if c["schema"] != CONTENT_SCHEMA:
        raise SyncError(f"Content schema {c['schema']!r} is not {CONTENT_SCHEMA}")
    if c["app_version"] != version:
        raise SyncError(f"Content is for {c['app_version']!r}, expected {version}")
    r = c["roadmap"]
    keys(r, {"recent", "next", "later"}, set(), "roadmap")
    out = {"version": version, "roadmap": {k: text_list(r[k], f"roadmap.{k}") for k in ("recent", "next", "later")},
           "compatibility": {}}
    comp = c["compatibility"]
    keys(comp, {"pc", "software", "stack"}, set(), "compatibility")
    for table in ("pc", "software", "stack"):
        rows = comp[table]
        if not isinstance(rows, list) or not 0 < len(rows) <= 60:
            raise SyncError(f"compatibility.{table}: must be a list of 1..60 rows")
        done = []
        for i, row in enumerate(rows):
            w = f"compatibility.{table}[{i}]"
            keys(row, {"item", "level", "label", "notes"}, set(), w)
            if row["level"] not in LEVELS:
                raise SyncError(f"{w}: level must be one of {LEVELS}")
            done.append({"item": inline(row["item"], w + ".item", max_len=200), "level": row["level"],
                         "label": inline(row["label"], w + ".label", links=False, max_len=60),
                         "notes": inline(row["notes"], w + ".notes")})
        out["compatibility"][table] = done
    return out


# ================================================================ rendering (templates owned by this repository)

def render_regions(c: dict) -> dict[str, str]:
    r = c["roadmap"]
    items = lambda xs, wrap="{}": "".join(f"<li>{wrap.format(x)}</li>\n" for x in xs)  # noqa: E731
    regions = {
        "roadmap.recent": "<ul>\n" + items(r["recent"]) + "</ul>\n",
        "roadmap.next": f"<p>In priority order, as of the application's roadmap for {c['version']}:</p>\n"
                        '<ol class="steps">\n' + items(r["next"], "<p>{}</p>") + "</ol>\n",
        "roadmap.later": "<ul>\n" + items(r["later"]) + "</ul>\n",
    }
    for table, rows in c["compatibility"].items():
        regions[f"compatibility.{table}"] = "<tbody>\n" + "".join(
            f'<tr><td>{x["item"]}</td><td><span class="status {x["level"]}">{x["label"]}</span></td>'
            f'<td>{x["notes"]}</td></tr>\n' for x in rows) + "</tbody>"  # the table closes on the marker line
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
        body = regions[name]
        text = pat.sub(lambda m: m.group(1) + body + ("\n" if not body.endswith("\n") else "") + m.group(3), text)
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
    for page in ("index.html", "roadmap.html", "compatibility.html"):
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
    keys(lock, {"schema", "source_repository", "app_version", "release_tag", "release_commit", "content_ref",
                "content_commit", "content_revision", "manifest_sha256", "content_sha256", "origin", "note"}, set(), "lock")
    if lock["source_repository"] != SOURCE_REPO or lock["schema"] != 1:
        raise SyncError("Lock is for another repository or schema")
    return lock


def fetch(gh: GitHub, root: Path, out: Path, ref: str | None = None) -> dict:
    """Download and verify a snapshot into `out`. Returns the plan; writes nothing into the repository.
    state: up-to-date | update | no-contract."""
    lock = read_lock(root)
    latest, stable = latest_stable(gh)
    tag = ref or latest
    if not semver(tag) or tag not in stable:
        raise SyncError(f"{tag!r} is not a published stable release of {SOURCE_REPO}")
    release_commit = resolve_tag(gh, tag)
    cref, commit, revision = content_ref(gh, tag, release_commit)
    plan = {"latest_available": latest[1:], "verified": lock["app_version"], "target": tag[1:], "release_tag": tag,
            "release_commit": release_commit, "content_ref": cref, "content_commit": commit,
            "content_revision": revision, "pinned": bool(ref),
            "superseded": [t[1:] for t in stable if semver(lock["release_tag"]) and semver(lock["release_tag"]) < semver(t) < semver(tag)]}
    if lock["origin"] == "sync" and (lock["content_commit"], lock["content_ref"]) == (commit, cref):
        return {**plan, "state": "up-to-date"}
    raw = gh.get(f"/repos/{SOURCE_REPO}/contents/{MANIFEST_PATH}?ref={commit}", LIMITS["manifest"], raw=True, missing_ok=True)
    if raw is None:
        return {**plan, "state": "no-contract"}
    manifest = validate_manifest(raw, tag[1:], revision)
    files = {}
    for f in manifest["files"]:
        data = gh.get(f"/repos/{SOURCE_REPO}/contents/{f['path']}?ref={commit}",
                      LIMITS["content"] if f["path"] == CONTENT_PATH else LIMITS["image"], raw=True)
        if len(data) != f["size"] or sha256(data) != f["sha256"]:
            raise SyncError(f"{f['path']}: size or SHA-256 does not match the manifest")
        files[f["path"]] = data
    validate_content(files[CONTENT_PATH], tag[1:])
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "manifest.json").write_bytes(raw)
    (out / "site-content.json").write_bytes(files[CONTENT_PATH])
    images = screenshot_report(root, manifest)
    plan.update(state="update", manifest_sha256=sha256(raw), content_sha256=sha256(files[CONTENT_PATH]), screenshots=images)
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return plan


def screenshot_report(root: Path, manifest: dict) -> list[dict]:
    """Application screenshots whose hash changed since the verified snapshot, and whether this exact image has
    a privacy review here (security/reviewed-images.json). Images are never copied into the site automatically."""
    reviewed = {e["sha256"] for e in json.loads((root / "security/reviewed-images.json").read_text(encoding="utf-8"))["images"].values()}
    old = {}
    if (root / STORE / "manifest.json").exists():
        try:
            old = {f["path"]: f["sha256"] for f in json.loads((root / STORE / "manifest.json").read_bytes())["files"]}
        except (ValueError, KeyError, TypeError):
            old = {}
    return [{"path": f["path"], "sha256": f["sha256"], "previous": old.get(f["path"]), "reviewed": f["sha256"] in reviewed}
            for f in manifest["files"] if f["path"] != CONTENT_PATH and old.get(f["path"]) != f["sha256"]]


def apply(root: Path, snapshot: Path) -> list[str]:
    """Re-validate a snapshot (never trusting the fetch job) and write it, the lock and the rendered pages."""
    for p in snapshot.iterdir():
        if p.name not in ("manifest.json", "site-content.json", "plan.json") or p.is_symlink() or not p.is_file():
            raise SyncError(f"Unexpected snapshot entry: {p.name}")
    plan = json.loads((snapshot / "plan.json").read_text(encoding="utf-8"))
    raw, data = (snapshot / "manifest.json").read_bytes(), (snapshot / "site-content.json").read_bytes()
    version, revision = plan["target"], plan["content_revision"]
    if not semver("v" + version) or plan["release_tag"] != "v" + version:
        raise SyncError("Snapshot plan has an invalid version")
    for k in ("release_commit", "content_commit"):
        if not COMMIT.match(plan.get(k, "")):
            raise SyncError(f"Snapshot plan has an invalid {k}")
    manifest = validate_manifest(raw, version, revision)
    entry = next(f for f in manifest["files"] if f["path"] == CONTENT_PATH)
    if sha256(data) != entry["sha256"] or len(data) != entry["size"]:
        raise SyncError("Snapshot content does not match its manifest")
    content = validate_content(data, version)
    pages = render_site(root, content)
    lock = {"schema": 1, "source_repository": SOURCE_REPO, "app_version": version, "release_tag": plan["release_tag"],
            "release_commit": plan["release_commit"], "content_ref": plan["content_ref"],
            "content_commit": plan["content_commit"], "content_revision": revision, "manifest_sha256": sha256(raw),
            "content_sha256": sha256(data), "origin": "sync",
            "note": "Written by tools/site-sync; the website content is verified against this application release."}
    writes = {(STORE / "manifest.json").as_posix(): raw, (STORE / "site-content.json").as_posix(): data,
              LOCK.as_posix(): (json.dumps(lock, indent=1, sort_keys=True) + "\n").encode()}
    writes.update({k: v.encode("utf-8") for k, v in pages.items()})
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


def stored_content(root: Path, relock: bool = False) -> dict:
    """The locked snapshot, validated. With `relock`, a hand-maintained (origin manual) snapshot may be edited:
    its new hash is written to the lock. A synchronized snapshot must match its lock exactly."""
    lock = read_lock(root)
    data = (root / STORE / "site-content.json").read_bytes()
    if sha256(data) != lock["content_sha256"]:
        if not relock or lock["origin"] != "manual":
            raise SyncError(f"{STORE}/site-content.json does not match the lock"
                            + ("; run site_sync.py render" if lock["origin"] == "manual" else
                               ": synchronized content is changed only by the sync (or a revert of it)"))
        parsed = strict_json(data, "content")
        version = parsed.get("app_version") if isinstance(parsed, dict) else None
        if not isinstance(version, str) or not semver("v" + version):
            raise SyncError("content app_version must be a version such as 1.12.3")
        content = validate_content(data, version)
        if version != lock["app_version"]:  # verified by hand against another release: commits are not resolved here
            lock.update(app_version=version, release_tag="v" + version, content_ref="v" + version,
                        release_commit=None, content_commit=None, content_revision=0)
        lock["content_sha256"] = sha256(data)
        (root / LOCK).write_text(json.dumps(lock, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        return content
    if lock["manifest_sha256"] is not None:
        raw = (root / STORE / "manifest.json").read_bytes()
        if sha256(raw) != lock["manifest_sha256"]:
            raise SyncError(f"{STORE}/manifest.json does not match the lock")
        validate_manifest(raw, lock["app_version"], lock["content_revision"])
    return validate_content(data, lock["app_version"])


def check(root: Path = ROOT) -> list[str]:
    """Pages whose generated regions or version markers differ from the stored, locked snapshot."""
    return sorted(render_site(root, stored_content(root)))


# ================================================================ pull request text and branch decisions

def pr_body(plan: dict, changed: list[str]) -> str:
    lines = [f"Website content from **wintelefluxana {plan['target']}**"
             + (f" (documentation-only revision `{plan['content_ref']}`)" if plan["content_revision"] else "") + ".", "",
             f"- Latest available release: {plan['latest_available']}" + (" (pinned to an older release: rollback)" if plan["pinned"] else ""),
             f"- Site content verified against, before this PR: {plan['verified']}",
             f"- Release `{plan['release_tag']}` at `{plan['release_commit']}`; content from `{plan['content_ref']}` at `{plan['content_commit']}`",
             f"- Manifest SHA-256 `{plan['manifest_sha256']}`, content SHA-256 `{plan['content_sha256']}`"]
    if plan.get("superseded"):
        lines.append(f"- Also covers the releases in between: {', '.join(plan['superseded'])}")
    lines += ["", "Changed files:"] + [f"- `{c}`" for c in changed]
    shots = plan.get("screenshots") or []
    if shots:
        lines += ["", "**Screenshots changed in the application** (not copied into the site; recapture or copy, review "
                  "for private details, and record in `security/reviewed-images.json` by exact hash):"]
        lines += [f"- `{s['path']}` `{s['sha256'][:12]}`: " + ("an identical image is already reviewed here" if s["reviewed"] else "not reviewed")
                  for s in shots]
    lines += ["", "Generated by `.github/workflows/site-sync.yml`. Before merging: run CI on this branch (pull requests "
              "opened with the workflow token do not start workflows by themselves), read the rendered pages, and check "
              "that prose outside the generated regions still matches this release (docs/website-content.md). "
              "Merging does not publish: publication stays the reviewed `operation=publish` run.", "",
              "<!-- wtfa-site-sync -->"]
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
    same_content = bool(remote_lock) and all(remote_lock.get(k) == new_lock.get(k) for k in ("content_ref", "content_commit", "content_sha256"))
    if same_content and not open_pr:
        return "declined"
    if same_content and same_tree:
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
    d = sub.add_parser("decide", help="sync branch decision (used by the workflow)")
    d.add_argument("--remote-message", type=Path, help="file with the remote branch head commit message, if it exists")
    d.add_argument("--remote-lock", type=Path, help="the lock file on the remote branch, if it exists")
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
                latest, _ = latest_stable(gh)
                print(f"Latest available release: {latest[1:]}. Site content verified against: {lock['app_version']} "
                      f"({lock['origin']}).")
                return 0
            if a.ref and not semver(a.ref):
                raise SyncError("--ref must be a release tag such as v1.12.3")
            plan = fetch(gh, root, a.out, a.ref)
            output(state=plan["state"], target=plan["target"], latest=plan["latest_available"], verified=plan["verified"])
            msg = {"up-to-date": f"Up to date: the site is verified against {plan['content_ref']}.",
                   "no-contract": f"{plan['content_ref']} publishes no {MANIFEST_PATH}: the content contract is not adopted "
                                  f"for it. The site stays verified against {plan['verified']}; update it by hand (docs/website-content.md).",
                   "update": f"New content: {plan['content_ref']} (site verified against {plan['verified']})."}[plan["state"]]
            print(msg + f" Latest available release: {plan['latest_available']}. API calls: {gh.calls}.")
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
                plan = json.loads((a.snapshot / "plan.json").read_text(encoding="utf-8"))
                a.pr_body.write_text(pr_body(plan, changed), encoding="utf-8")
            print("\n".join(changed) or "Nothing changed.")
            output(changed=" ".join(changed))
            return 0
        if a.cmd == "render":
            content = stored_content(root, relock=not a.check)
            pages = render_site(root, content)
            if a.check:
                if pages:
                    print(f"Generated content differs from the locked snapshot in: {', '.join(sorted(pages))}. "
                          "Edit content/app/site-content.json (or let the sync do it), then run site_sync.py render.", file=sys.stderr)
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
