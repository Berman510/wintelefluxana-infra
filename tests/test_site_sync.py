"""Website content sync: release discovery, asset and attestation checks, archive safety, content validation,
rendering, branch decisions and workflow boundaries."""
import copy
import hashlib
import io
import json
import re
import shutil
import stat
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from email.message import Message
from pathlib import Path

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools" / "site-sync"))
import site_sync as ss  # noqa: E402

REPO = "/repos/Berman510/wintelefluxana"
BASELINE = ROOT / "tests/fixtures/site-sync"  # hand-maintained content and lock as verified against 1.12.1
BOOT = json.loads((BASELINE / "content.json").read_text(encoding="utf-8"))
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def commit(n):
    return hashlib.sha1(str(n).encode()).hexdigest()


def content(version, tweak=None):
    """Application-style content: the site's sections plus the application's own (ignored here), with sources."""
    c = copy.deepcopy(BOOT)
    c["product"] = {"name": "wintelefluxana", "source": {"file": "README.md", "quote": "x"}}
    c["roadmap"]["recent"] = [{"text": f"**Released in {version}:** see [the guide](docs/installation.md#uninstall).",
                               "source": {"file": "docs/roadmap.md", "quote": "Released"}}] + c["roadmap"]["recent"][:1]
    for row in c["compatibility"]["pc"]:
        row["source"] = {"file": "docs/operations.md", "quote": "verified"}
    if tweak:
        tweak(c)
    return (json.dumps(c, indent=1) + "\n").encode()


def build(version, data, revision=0, source=None, images=None, mutate=None, extra_entries=None, entry_mode=0o100644, docs=None):
    """The three release assets, as the application's Export-WebsiteContent builds them."""
    files = {"content.json": data, "derived.json": json.dumps({"appVersion": version}).encode(), "docs/roadmap.md": b"# Roadmap\n"}
    files.update(images or {})
    files.update(docs or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k in sorted(files):
            info = zipfile.ZipInfo(ss.ARCHIVE_ROOT + k, (2020, 1, 1, 0, 0, 0))
            info.external_attr = entry_mode << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[k])
        for name, body in (extra_entries or {}).items():
            z.writestr(name, body)
    archive = buf.getvalue()
    name = f"website-content-{version}"
    m = {"schema": 1, "kind": ss.KIND, "contentSchema": 1, "appVersion": version, "tag": f"v{version}",
         "sourceCommit": source or commit(f"v{version}"), "contentRevision": revision,
         "archive": {"name": f"{name}.zip", "sha256": hashlib.sha256(archive).hexdigest(), "bytes": len(archive), "root": ss.ARCHIVE_ROOT},
         "files": [{"path": k, "sha256": hashlib.sha256(v).hexdigest(), "bytes": len(v),
                    "mediaType": "image/png" if k.endswith(".png") else "application/json"} for k, v in sorted(files.items())],
         "screenshots": [{"path": k, "sha256": hashlib.sha256(v).hexdigest(), "provenance": {"kind": "x"},
                          "review": {"owner": {"status": "pending"}}} for k, v in sorted((images or {}).items())],
         "documentation": {"baseUrl": ss.doc_base(f"v{version}"), "sourceUrl": "https://example.invalid/"},
         "compatibility": {"contentSchema": 1, "rule": "additive fields keep the schema number"}}
    if mutate:
        mutate(m)
    manifest = (json.dumps(m, indent=1) + "\n").encode()
    sha = f"{m['archive']['sha256']}  {name}.zip\n".encode()
    return {f"{name}.manifest.json": manifest, f"{name}.zip": archive, f"{name}.zip.sha256": sha}


class Resp:
    def __init__(self, body, length=None):
        self.body, self.headers = body, Message()
        self.headers["Content-Length"] = str(len(body) if length is None else length)

    def read(self, n=-1):
        return self.body if n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGitHub:
    """Routes API paths and download URLs to bodies: bytes, JSON-able objects, an int (HTTP status), a Resp or an
    exception. Records every request and whether it carried a token."""

    def __init__(self, routes):
        self.routes, self.seen, self.auth = routes, [], {}

    def open(self, req, timeout=None):
        key = req.full_url[len(ss.API):] if req.full_url.startswith(ss.API) else req.full_url
        self.seen.append(key)
        self.auth[key] = req.has_header("Authorization")
        v = self.routes.get(key, 404)
        if isinstance(v, Exception):
            raise v
        if isinstance(v, int):
            raise urllib.error.HTTPError(req.full_url, v, "err", Message(), io.BytesIO())
        if isinstance(v, Resp):
            return v
        return Resp(v if isinstance(v, bytes) else json.dumps(v).encode())


def world(releases, assets=None, compare="ahead", latest=None):
    """releases: {tag: {"draft", "prerelease"}}; assets: {tag: {name: bytes}}."""
    assets = assets or {}
    listed = []
    for t, o in releases.items():
        listed.append({"tag_name": t, "draft": o.get("draft", False), "prerelease": o.get("prerelease", False),
                       "published_at": None if o.get("draft") else "2026-12-13T00:00:00Z",
                       "assets": [{"name": n, "size": len(b), "state": "uploaded",
                                   "browser_download_url": f"{ss.DOWNLOAD}{t}/{n}"} for n, b in assets.get(t, {}).items()]})
    stable = [t for t, o in releases.items() if not o.get("draft") and not o.get("prerelease") and ss.semver(t)]
    routes = {f"{REPO}/releases?per_page=100": listed,
              f"{REPO}/releases/latest": {"tag_name": latest or max(stable, key=ss.semver)}}
    for t in releases:
        routes[f"{REPO}/git/ref/tags/{t}"] = {"object": {"type": "commit", "sha": commit(t)}}
        for n, b in assets.get(t, {}).items():
            routes[f"{ss.DOWNLOAD}{t}/{n}"] = b
        m = ss.REVISION_TAG.match(t)
        if m:
            routes[f"{REPO}/compare/{commit('v' + m.group(1))}...{commit(t)}"] = {"status": compare}
    return FakeGitHub(routes)


class Attest:
    """Stands in for gh attestation verify: accepts exactly the bytes the release workflow signed."""

    def __init__(self, *asset_sets):
        self.signed = {hashlib.sha256(b).hexdigest() for s in asset_sets for n, b in s.items() if not n.endswith(".sha256")}
        self.checked = []

    def __call__(self, path):
        self.checked.append(path.name)
        if hashlib.sha256(path.read_bytes()).hexdigest() not in self.signed:
            raise ss.SyncError(f"Attestation check failed for {path.name}")


class Checkout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        # The repository's pages, with the fixed 1.12.1 baseline in place of the live lock and content, so the
        # tests do not depend on which release the site is currently synchronized to.
        for rel in ("site/index.html", "site/download.html", "site/roadmap.html", "site/compatibility.html", "security/reviewed-images.json"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.root / rel)
        (self.root / "content/app").mkdir(parents=True)
        shutil.copyfile(BASELINE / "app-content.lock.json", self.root / "content/app-content.lock.json")
        shutil.copyfile(BASELINE / "content.json", self.root / "content/app/content.json")
        for page, text in ss.render_site(self.root, ss.stored_content(self.root)).items():
            (self.root / page).write_bytes(text.encode("utf-8"))
        self.assertEqual(ss.check(self.root), [])
        self.out = self.root / "snapshot"

    def tearDown(self):
        self.tmp.cleanup()

    def gh(self, fake):
        return ss.GitHub(opener=fake, pause=0)

    def sync(self, fake, attest, ref=None):
        plan = ss.fetch(self.gh(fake), self.root, self.out, ref, attest)
        changed = ss.apply(self.root, self.out) if plan["state"] == "update" else []
        return plan, changed

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and "snapshot" not in p.parts}

    def refused(self, fake, attest, ref=None):
        shutil.rmtree(self.out, ignore_errors=True)
        before = self.files()
        with self.assertRaises(ss.SyncError):
            ss.fetch(self.gh(fake), self.root, self.out, ref, attest)
        self.assertFalse(self.out.exists())
        self.assertEqual(before, self.files())


class DiscoveryTests(Checkout):
    def test_release_without_assets_changes_nothing(self):
        fake = world({"v1.12.1": {}, "v1.12.3": {}})
        before = self.files()
        plan = ss.fetch(self.gh(fake), self.root, self.out, attest=Attest())
        self.assertEqual((plan["state"], plan["target"], plan["verified"]), ("no-contract", "1.12.3", "1.12.1"))
        self.assertLessEqual(len(fake.seen), 3)
        self.assertEqual(before, self.files())

    def test_one_new_release_is_verified_rendered_and_locked(self):
        a = build("1.13.0", content("1.13.0"))
        fake, attest = world({"v1.12.3": {}, "v1.13.0": {}}, {"v1.13.0": a}), Attest(a)
        plan, changed = self.sync(fake, attest)
        self.assertEqual(plan["state"], "update")
        self.assertEqual(sorted(attest.checked), ["website-content-1.13.0.manifest.json", "website-content-1.13.0.zip"])
        self.assertEqual(set(changed), {"content/app-content.lock.json", "content/app/manifest.json", "content/app/content.json",
                                        "site/index.html", "site/download.html", "site/roadmap.html"})
        lock = ss.read_lock(self.root)
        self.assertEqual((lock["app_version"], lock["source_commit"], lock["origin"], lock["archive_sha256"]),
                         ("1.13.0", commit("v1.13.0"), "sync", hashlib.sha256(a["website-content-1.13.0.zip"]).hexdigest()))
        roadmap = (self.root / "site/roadmap.html").read_text(encoding="utf-8")
        self.assertIn('<b>Released in 1.13.0:</b> see <a href="https://github.com/Berman510/wintelefluxana/blob/v1.13.0/'
                      'docs/installation.md#uninstall">the guide</a>.', roadmap)
        self.assertIn('data-release="version">v1.13.0<', roadmap)
        self.assertIn('content="1.13.0" data-release="version"', (self.root / "site/index.html").read_text(encoding="utf-8"))
        self.assertIn("/releases/download/v1.13.0/wintelefluxana-1.13.0.msi\"", (self.root / "site/download.html").read_text(encoding="utf-8"))
        self.assertEqual(ss.check(self.root), [])
        downloads = [k for k in fake.seen if k.startswith("https://")]
        self.assertEqual(len(downloads), 3)
        self.assertFalse(any(fake.auth[k] for k in downloads))  # no token sent to download hosts

    def test_no_new_release_is_up_to_date_without_downloads(self):
        a = build("1.13.0", content("1.13.0"))
        fake = world({"v1.13.0": {}}, {"v1.13.0": a})
        self.sync(fake, Attest(a))
        fake.seen.clear()
        plan = ss.fetch(self.gh(fake), self.root, self.out, attest=Attest())
        self.assertEqual(plan["state"], "up-to-date")
        self.assertFalse(any(k.startswith("https://") for k in fake.seen))
        self.assertLessEqual(len(fake.seen), 3)

    def test_multiple_releases_between_checks_are_consolidated(self):
        sets = {t: build(t[1:], content(t[1:])) for t in ("v1.13.0", "v1.13.1", "v1.14.0")}
        fake = world({"v1.12.1": {}, "v1.13.0": {}, "v1.13.1": {}, "v1.14.0": {}}, sets)
        plan, _ = self.sync(fake, Attest(*sets.values()))
        self.assertEqual((plan["target"], plan["superseded"]), ("1.14.0", ["1.13.1", "1.13.0"]))
        self.assertIn("1.13.1, 1.13.0", ss.pr_body(plan, []))

    def test_drafts_prereleases_and_unreleased_commits_are_ignored(self):
        a = build("1.13.0", content("1.13.0"))
        fake = world({"v1.13.0": {}, "v1.14.0": {"prerelease": True}, "v1.15.0": {"draft": True}}, {"v1.13.0": a})
        plan, _ = self.sync(fake, Attest(a))
        self.assertEqual(plan["target"], "1.13.0")
        self.assertFalse(any("master" in k or "heads" in k for k in fake.seen))

    def test_latest_marker_disagreement_is_an_error(self):
        self.refused(world({"v1.12.1": {}, "v1.12.3": {}}, latest="v1.12.1"), Attest())

    def test_documentation_only_revision(self):
        a0 = build("1.13.0", content("1.13.0"))
        data = content("1.13.0", lambda c: c["roadmap"]["later"].append("A corrected item."))
        a2 = build("1.13.0", data, 2, source=commit("website-v1.13.0-r2"))
        fake = world({"v1.13.0": {}, "website-v1.13.0-r1": {"prerelease": True}, "website-v1.13.0-r2": {"prerelease": True}},
                     {"v1.13.0": a0, "website-v1.13.0-r2": a2, "website-v1.13.0-r1": build("1.13.0", content("1.13.0"), 1)})
        plan, _ = self.sync(fake, Attest(a0, a2))
        self.assertEqual((plan["content_release"], plan["content_revision"]), ("website-v1.13.0-r2", 2))
        self.assertIn("A corrected item.", (self.root / "site/roadmap.html").read_text(encoding="utf-8"))
        self.assertEqual(ss.read_lock(self.root)["source_commit"], commit("website-v1.13.0-r2"))

    def test_revision_must_descend_from_the_release(self):
        a = build("1.13.0", content("1.13.0"), 1, source=commit("website-v1.13.0-r1"))
        fake = world({"v1.13.0": {}, "website-v1.13.0-r1": {"prerelease": True}},
                     {"v1.13.0": build("1.13.0", content("1.13.0")), "website-v1.13.0-r1": a}, compare="diverged")
        self.refused(fake, Attest(a))

    def test_rollback_to_previously_verified_content(self):
        a, b = build("1.13.0", content("1.13.0")), build("1.13.1", content("1.13.1"))
        fake, attest = world({"v1.13.0": {}, "v1.13.1": {}}, {"v1.13.0": a, "v1.13.1": b}), Attest(a, b)
        self.sync(fake, attest, ref="v1.13.0")
        older = self.files()
        self.sync(fake, attest)
        self.assertEqual(ss.read_lock(self.root)["app_version"], "1.13.1")
        plan, _ = self.sync(fake, attest, ref="v1.13.0")
        self.assertTrue(plan["pinned"])
        self.assertEqual(older, self.files())
        self.refused(fake, attest, "v9.9.9")

    def test_repeated_runs_produce_identical_output(self):
        a = build("1.13.0", content("1.13.0"))
        fake = world({"v1.13.0": {}}, {"v1.13.0": a})
        self.sync(fake, Attest(a))
        first = self.files()
        self.assertEqual(ss.apply(self.root, self.out), [])
        self.assertEqual(first, self.files())


class VerificationTests(Checkout):
    def one(self, assets, attest=None, version="1.13.0"):
        self.refused(world({f"v{version}": {}}, {f"v{version}": assets}), attest or Attest(assets))

    def test_attestation_failure_is_refused(self):
        a = build("1.13.0", content("1.13.0"))
        self.one(a, Attest())
        self.one(a, Attest({"x.zip": a["website-content-1.13.0.zip"]}))  # manifest not signed

    def test_invalid_manifests_are_refused(self):
        cases = [
            lambda m: m.__setitem__("kind", "other"),
            lambda m: m.__setitem__("schema", 2),
            lambda m: m.__setitem__("contentSchema", 2),
            lambda m: m.__setitem__("appVersion", "1.12.9"),
            lambda m: m.__setitem__("tag", "v1.12.9"),
            lambda m: m.__setitem__("contentRevision", 1),
            lambda m: m.__setitem__("sourceCommit", commit("elsewhere")),
            lambda m: m.__setitem__("sourceCommit", "HEAD"),
            lambda m: m["archive"].__setitem__("root", "/"),
            lambda m: m["archive"].__setitem__("name", "other.zip"),
            lambda m: m["files"].append({"path": "../.github/workflows/x.yml", "sha256": "0" * 64, "bytes": 1, "mediaType": "x"}),
            lambda m: m["files"].append({"path": "docs/../src/install.ps1", "sha256": "0" * 64, "bytes": 1, "mediaType": "x"}),
            lambda m: m["files"].append({"path": "src/install.ps1", "sha256": "0" * 64, "bytes": 1, "mediaType": "x"}),
            lambda m: m["files"].append({"path": "docs/..md", "sha256": "0" * 64, "bytes": 1, "mediaType": "x"}),
            lambda m: m["files"].append(dict(m["files"][0])),
            lambda m: m["files"][0].__setitem__("bytes", -1),
            lambda m: m["files"][0].__setitem__("sha256", "A" * 64),
            lambda m: m.__setitem__("files", [f for f in m["files"] if f["path"] != "content.json"]),
            lambda m: m["documentation"].__setitem__("baseUrl", "https://evil.example/"),
            lambda m: m.pop("screenshots"),
        ]
        for mutate in cases:
            with self.subTest(mutate=mutate):
                self.one(build("1.13.0", content("1.13.0"), mutate=mutate))

    def test_additive_fields_are_accepted(self):
        a = build("1.13.0", content("1.13.0", lambda c: c.__setitem__("newSection", {"x": 1})),
                  mutate=lambda m: m.__setitem__("generator", "Export-WebsiteContent"))
        plan, _ = self.sync(world({"v1.13.0": {}}, {"v1.13.0": a}), Attest(a))
        self.assertEqual(plan["state"], "update")

    def test_checksum_file_and_archive_hash_must_agree(self):
        a = build("1.13.0", content("1.13.0"))
        a["website-content-1.13.0.zip.sha256"] = b"0" * 64 + b"  website-content-1.13.0.zip\n"
        self.one(a)
        a = build("1.13.0", content("1.13.0"))
        a["website-content-1.13.0.zip"] = a["website-content-1.13.0.zip"] + b"\0"
        self.one(a)

    def test_unsafe_archives_are_refused(self):
        for extra in ({"website-content/../evil.txt": b"x"}, {"evil.txt": b"x"}, {"website-content/content.json.bak": b"x"}):
            with self.subTest(extra=extra):
                self.one(build("1.13.0", content("1.13.0"), extra_entries=extra))
        for mode in (stat.S_IFLNK | 0o777, 0o100755):
            with self.subTest(mode=oct(mode)):
                self.one(build("1.13.0", content("1.13.0"), entry_mode=mode))

    def test_listed_file_hash_mismatch_is_refused(self):
        self.one(build("1.13.0", content("1.13.0"), mutate=lambda m: m["files"][0].__setitem__("sha256", "0" * 64)))

    def test_incomplete_download_size_mismatch_and_foreign_urls_are_refused(self):
        a = build("1.13.0", content("1.13.0"))
        zip_name = "website-content-1.13.0.zip"
        fake = world({"v1.13.0": {}}, {"v1.13.0": a})
        fake.routes[f"{ss.DOWNLOAD}v1.13.0/{zip_name}"] = Resp(a[zip_name][:100], length=len(a[zip_name]))
        self.refused(fake, Attest(a))
        fake = world({"v1.13.0": {}}, {"v1.13.0": a})
        next(x for x in fake.routes[f"{REPO}/releases?per_page=100"][0]["assets"] if x["name"] == zip_name)["size"] += 1
        self.refused(fake, Attest(a))
        fake = world({"v1.13.0": {}}, {"v1.13.0": a})
        next(x for x in fake.routes[f"{REPO}/releases?per_page=100"][0]["assets"] if x["name"] == zip_name)[
            "browser_download_url"] = "https://evil.example/x.zip"
        self.refused(fake, Attest(a))

    def test_unsafe_content_is_refused(self):
        cases = [
            lambda c: c["roadmap"]["next"].append("[x](javascript:alert(1))"),
            lambda c: c["roadmap"]["next"].append("[x](http://example.com/)"),
            lambda c: c["roadmap"]["next"].append("[x](https://github.com/someone/else)"),
            lambda c: c["roadmap"]["next"].append("[x](docs/../src/install.ps1)"),
            lambda c: c["roadmap"]["next"].append("**unbalanced"),
            lambda c: c["roadmap"]["next"].append("text‮with a bidi override"),
            lambda c: c["roadmap"]["next"].append("two\nlines"),
            lambda c: c["roadmap"]["next"].append({"source": {}}),
            lambda c: c["compatibility"]["pc"][0].__setitem__("level", "excellent"),
            lambda c: c["compatibility"]["pc"][0].__setitem__("label", "[x](/faq.html)"),
            lambda c: c["roadmap"].__setitem__("later", []),
            lambda c: c.pop("compatibility"),
            lambda c: c.__setitem__("schema", 2),
        ]
        for tweak in cases:
            with self.subTest(tweak=tweak):
                self.one(build("1.13.0", content("1.13.0", tweak)))
        self.one(build("1.13.0", b'{"schema": 1, "schema": 1}'))
        self.one(build("1.13.0", content("1.13.0").replace(b'"schema"', b'"x": NaN, "schema"', 1)))

    def test_raw_html_is_escaped_not_rendered(self):
        out = ss.inline('<script>alert(1)</script> & **bold `<code>`** [faq](/faq.html#hwinfo) [doc](docs/tray.md#x)', "t",
                        ss.doc_base("v1.13.0"))
        self.assertEqual(out, '&lt;script&gt;alert(1)&lt;/script&gt; &amp; <b>bold <code>&lt;code&gt;</code></b> '
                              '<a href="/faq.html#hwinfo">faq</a> '
                              '<a href="https://github.com/Berman510/wintelefluxana/blob/v1.13.0/docs/tray.md#x">doc</a>')

    def test_network_and_api_errors_fail_safely(self):
        a = build("1.13.0", content("1.13.0"))
        for err in (500, 403, urllib.error.URLError("offline"), TimeoutError()):
            with self.subTest(err=err):
                fake = world({"v1.13.0": {}}, {"v1.13.0": a})
                fake.routes[f"{ss.DOWNLOAD}v1.13.0/website-content-1.13.0.manifest.json"] = err
                self.refused(fake, Attest(a))
        fake = world({"v1.13.0": {}})
        fake.routes[f"{REPO}/releases?per_page=100"] = b"not json"
        self.refused(fake, Attest())

    def test_requests_outside_the_source_repository_are_refused(self):
        gh = ss.GitHub(opener=FakeGitHub({}))
        with self.assertRaises(ss.SyncError):
            gh.get("/repos/someone/else/releases")
        with self.assertRaises(ss.SyncError):
            gh.download("https://github.com/someone/else/releases/download/v1/x.zip", 10)

    def test_snapshot_is_revalidated(self):
        a = build("1.13.0", content("1.13.0"))
        ss.fetch(self.gh(world({"v1.13.0": {}}, {"v1.13.0": a})), self.root, self.out, attest=Attest(a))
        (self.out / "run.sh").write_text("echo", encoding="utf-8")
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)
        (self.out / "run.sh").unlink()
        (self.out / "content.json").write_bytes(content("1.13.0") + b"\n")
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)

    def test_unexpected_regions_in_pages_are_refused(self):
        page = self.root / "site/roadmap.html"
        page.write_text(page.read_text(encoding="utf-8").replace("<!-- wtfa:generated roadmap.later -->\n", ""), encoding="utf-8")
        a = build("1.13.0", content("1.13.0"))
        ss.fetch(self.gh(world({"v1.13.0": {}}, {"v1.13.0": a})), self.root, self.out, attest=Attest(a))
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)


class ScreenshotTests(Checkout):
    def test_changed_screenshot_hashes_are_reported_not_copied(self):
        reviewed = (ROOT / "site/assets/img/setup-start.png").read_bytes()
        a = build("1.13.0", content("1.13.0"), images={"docs/images/setup-start.png": reviewed, "docs/images/gpu.png": PNG})
        b = build("1.13.1", content("1.13.1"), images={"docs/images/setup-start.png": reviewed, "docs/images/gpu.png": PNG + b"1"})
        fake, attest = world({"v1.13.0": {}, "v1.13.1": {}}, {"v1.13.0": a, "v1.13.1": b}), Attest(a, b)
        self.sync(fake, attest, ref="v1.13.0")
        images = sorted(p.name for p in (self.root / "site").rglob("*.png"))
        plan, changed = self.sync(fake, attest)
        self.assertEqual([(s["path"], s["reviewed"]) for s in plan["screenshots"]], [("docs/images/gpu.png", False)])
        self.assertEqual(images, sorted(p.name for p in (self.root / "site").rglob("*.png")))
        self.assertIn("not reviewed", ss.pr_body(plan, changed))


class ManualContentTests(Checkout):
    def test_hand_edits_are_rendered_and_relocked(self):
        path = self.root / "content/app/content.json"
        c = json.loads(path.read_text(encoding="utf-8"))
        c["roadmap"]["later"].append("Hand-maintained item.")
        path.write_text(json.dumps(c, indent=1), encoding="utf-8")
        with self.assertRaises(ss.SyncError):
            ss.check(self.root)
        self.assertEqual(ss.main(["render", "--repo", str(self.root), "--version", "1.12.3"]), 0)
        self.assertEqual(ss.check(self.root), [])
        lock = ss.read_lock(self.root)
        self.assertEqual((lock["app_version"], lock["release_commit"]), ("1.12.3", None))
        self.assertIn("Hand-maintained item.", (self.root / "site/roadmap.html").read_text(encoding="utf-8"))
        self.assertIn('data-release="version">v1.12.3<', (self.root / "site/index.html").read_text(encoding="utf-8"))


class BranchDecisionTests(unittest.TestCase):
    LOCK = {"content_release": "v1.13.0", "source_commit": commit(1), "archive_sha256": "a"}

    def test_decisions(self):
        d = ss.branch_decision
        msg = "Website content\n\nContent-Sync: wtfa-site-sync\n"
        self.assertEqual(d(None, None, self.LOCK, False, False), "create")
        self.assertEqual(d("Manual fix", self.LOCK, self.LOCK, False, True), "refuse")
        self.assertEqual(d(msg, self.LOCK, self.LOCK, True, True), "unchanged")
        self.assertEqual(d(msg, self.LOCK, self.LOCK, False, True), "push")  # same content rebuilt on a newer master
        self.assertEqual(d(msg, self.LOCK, self.LOCK, True, False), "declined")
        newer = {**self.LOCK, "content_release": "v1.14.0", "source_commit": commit(2)}
        self.assertEqual(d(msg, self.LOCK, newer, False, True), "push")   # superseded release: same pull request
        self.assertEqual(d(msg, self.LOCK, newer, False, False), "push")  # new content after a declined one
        self.assertEqual(d(msg, None, newer, False, False), "push")


class RepositoryTests(unittest.TestCase):
    def test_pages_match_the_locked_snapshot(self):
        self.assertEqual(ss.check(ROOT), [])

    def test_version_markers_equal_the_verified_version(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import check_release_version as crv
        self.assertEqual(set().union(*crv.markers().values()), {crv.verified_version()})

    def test_workflow_boundaries(self):
        text = (ROOT / ".github/workflows/site-sync.yml").read_text(encoding="utf-8")
        for forbidden in ("id-token", "environment:", "configure-aws-credentials", "aws ", "secrets.", "pull_request_target",
                          "--force ", "deploy.yml", "operation=publish"):
            self.assertNotIn(forbidden, text)
        self.assertIn("permissions: {}", text)
        fetch, propose = text.split("\n  propose:\n")
        self.assertIn("contents: read", fetch)
        self.assertNotIn("write", fetch.split("jobs:")[1])
        self.assertIn("--force-with-lease", propose)
        self.assertIn("cron: '11,41 * * * *'", text)
        self.assertIn("render --check", propose)
        allow = next(line for line in propose.splitlines() if "allowed=" in line)
        allowed = re.compile(allow.split("'", 1)[1].rsplit("'", 1)[0])
        # The workflow's allow-list and the tool's accept the same paths, and neither accepts anything else.
        inside = ["content/app-content.lock.json", "content/app/manifest.json", "content/app/content.json",
                  "content/app/docs/installation.md", "content/app/docs/release-notes-2.1.2.md", "site/sitemap.xml",
                  "site/docs/index.html", "site/docs/installation.html", "security/reviewed-images.json",
                  *(f"site/{p}" for p in (*ss.PAGES, "faq.html", "guides.html"))]
        outside = [".github/workflows/site-sync.yml", "iam/x.json", "infra/main.tf", "scripts/publish.py", "tools/site-sync/site_sync.py",
                   "content/other.json", "content/app/docs/x.sh", "content/app/docs/.hidden.md", "content/app/docs/sub/x.md",
                   "site/assets/site.js", "site/assets/site.css", "site/docs/x.js", "site/docs/sub/x.html", "site/docs/../privacy.html",
                   "site/assets/img/gaming.png", "security/components.json", "security/vulnerability-exceptions.json", "README.md"]
        for path in inside:
            self.assertTrue(allowed.match(path), path)
            self.assertTrue(any(p.fullmatch(path) for p in ss.WRITABLE), path)
        for path in outside:
            self.assertFalse(allowed.match(path), path)
            self.assertFalse(any(p.fullmatch(path) for p in ss.WRITABLE + ss.DELETABLE), path)
        for path in ("site/privacy.html", "site/404.html"):  # refused by a second line of the workflow step
            self.assertFalse(any(p.fullmatch(path) for p in ss.WRITABLE), path)
        self.assertIn("'^site/(privacy|404)\\.html$'", propose)
        self.assertIn("check-reviews --before", propose)
        for path in ("site/index.html", "content/app-content.lock.json", "security/reviewed-images.json", "site/assets/img/gaming.png"):
            self.assertFalse(any(p.fullmatch(path) for p in ss.DELETABLE), path)


if __name__ == "__main__":
    unittest.main()
