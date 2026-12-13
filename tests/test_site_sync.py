"""Website content sync: release discovery, manifest and content validation, rendering, branch decisions, workflow."""
import copy
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools" / "site-sync"))
import site_sync as ss  # noqa: E402

REPO = "/repos/Berman510/wintelefluxana"
BOOT = json.loads((ROOT / "content/app/site-content.json").read_text(encoding="utf-8"))


def commit(n):
    return hashlib.sha1(str(n).encode()).hexdigest()


def content(version, tweak=None):
    c = copy.deepcopy(BOOT)
    c["app_version"] = version
    c["roadmap"]["recent"] = [f"**Released in {version}:** a change."] + c["roadmap"]["recent"][:1]
    if tweak:
        tweak(c)
    return (json.dumps(c, indent=1) + "\n").encode()


def manifest(version, data, revision=0, images=None, mutate=None):
    files = [{"path": ss.CONTENT_PATH, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}]
    for path, blob in (images or {}).items():
        files.append({"path": path, "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob)})
    m = {"schema": ss.MANIFEST_SCHEMA, "app_version": version, "content_revision": revision, "files": files}
    if mutate:
        mutate(m)
    return json.dumps(m).encode()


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
    """Routes API paths to bodies; values may be bytes, JSON-able objects, an int (HTTP status) or an exception."""

    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def open(self, req, timeout=None):
        path = req.full_url[len(ss.API):]
        self.seen.append(path)
        v = self.routes.get(path, 404)
        if isinstance(v, Exception):
            raise v
        if isinstance(v, int):
            raise urllib.error.HTTPError(req.full_url, v, "err", Message(), io.BytesIO())
        if isinstance(v, Resp):
            return v
        return Resp(v if isinstance(v, bytes) else json.dumps(v).encode())


def world(releases, contents=None, content_tags=None, compare="ahead", latest=None):
    """releases: {tag: {"draft":..,"prerelease":..}}; contents: {(commit, path): bytes}."""
    routes = {f"{REPO}/releases?per_page=100": [
        {"tag_name": t, "draft": o.get("draft", False), "prerelease": o.get("prerelease", False),
         "published_at": None if o.get("draft") else "2026-12-13T00:00:00Z"} for t, o in releases.items()]}
    stable = [t for t, o in releases.items() if not o.get("draft") and not o.get("prerelease") and ss.semver(t)]
    routes[f"{REPO}/releases/latest"] = {"tag_name": latest or max(stable, key=ss.semver)}
    for t in releases:
        routes[f"{REPO}/git/ref/tags/{t}"] = {"object": {"type": "commit", "sha": commit(t)}}
        routes[f"{REPO}/git/matching-refs/tags/content/{t}-r"] = []
    for tag, rev in (content_tags or {}).items():
        base = tag.split("/")[1].rsplit("-r", 1)[0]
        routes[f"{REPO}/git/matching-refs/tags/content/{base}-r"].append({"ref": f"refs/tags/{tag}"})
        routes[f"{REPO}/git/ref/tags/{tag}"] = {"object": {"type": "tag", "sha": commit(tag + "-obj")}}
        routes[f"{REPO}/git/tags/{commit(tag + '-obj')}"] = {"object": {"type": "commit", "sha": commit(tag)}}
        routes[f"{REPO}/compare/{commit(base)}...{commit(tag)}"] = {"status": compare}
    for (c, path), body in (contents or {}).items():
        routes[f"{REPO}/contents/{path}?ref={c}"] = body
    return FakeGitHub(routes)


def release_files(tag, data=None, revision=0, images=None, mutate=None, ref=None):
    v = tag[1:]
    data = data if data is not None else content(v)
    c = commit(ref or tag)
    files = {(c, ss.MANIFEST_PATH): manifest(v, data, revision, images, mutate), (c, ss.CONTENT_PATH): data}
    for p, b in (images or {}).items():
        files[(c, p)] = b
    return files


class Checkout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for rel in ("site/index.html", "site/roadmap.html", "site/compatibility.html", "security/reviewed-images.json",
                    "content/app-content.lock.json", "content/app/site-content.json"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.root / rel)
        self.out = self.root / "snapshot"

    def tearDown(self):
        self.tmp.cleanup()

    def gh(self, fake):
        return ss.GitHub(opener=fake, pause=0)

    def sync(self, fake, ref=None):
        plan = ss.fetch(self.gh(fake), self.root, self.out, ref)
        changed = ss.apply(self.root, self.out) if plan["state"] == "update" else []
        return plan, changed

    def snapshot_of_files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and "snapshot" not in p.parts}


class DiscoveryTests(Checkout):
    def test_no_contract_yet_changes_nothing(self):
        fake = world({"v1.12.1": {}, "v1.12.3": {}})
        before = self.snapshot_of_files()
        plan = ss.fetch(self.gh(fake), self.root, self.out)
        self.assertEqual((plan["state"], plan["target"], plan["verified"]), ("no-contract", "1.12.3", "1.12.1"))
        self.assertFalse(self.out.exists())
        self.assertEqual(before, self.snapshot_of_files())

    def test_one_new_release_is_rendered_and_locked(self):
        fake = world({"v1.12.1": {}, "v1.12.3": {}}, release_files("v1.12.3"))
        plan, changed = self.sync(fake)
        self.assertEqual(plan["state"], "update")
        self.assertEqual(set(changed), {"content/app-content.lock.json", "content/app/manifest.json",
                                        "content/app/site-content.json", "site/index.html", "site/roadmap.html",
                                        "site/compatibility.html"} - {"site/compatibility.html"})
        lock = ss.read_lock(self.root)
        self.assertEqual((lock["app_version"], lock["release_commit"], lock["origin"]), ("1.12.3", commit("v1.12.3"), "sync"))
        roadmap = (self.root / "site/roadmap.html").read_text(encoding="utf-8")
        self.assertIn("<b>Released in 1.12.3:</b> a change.", roadmap)
        self.assertIn('data-release="version">v1.12.3<', roadmap)
        self.assertIn("as of the application's roadmap for 1.12.3:", roadmap)
        self.assertIn('content="1.12.3" data-release="version"', (self.root / "site/index.html").read_text(encoding="utf-8"))
        self.assertEqual(ss.check(self.root), [])

    def test_no_new_release_is_up_to_date_without_downloads(self):
        fake = world({"v1.12.3": {}}, release_files("v1.12.3"))
        self.sync(fake)
        fake.seen.clear()
        plan = ss.fetch(self.gh(fake), self.root, self.out)
        self.assertEqual(plan["state"], "up-to-date")
        self.assertFalse(any("/contents/" in p for p in fake.seen))
        self.assertLessEqual(len(fake.seen), 5)

    def test_multiple_releases_between_checks_are_consolidated(self):
        files = {**release_files("v1.12.2"), **release_files("v1.12.3"), **release_files("v1.13.0")}
        fake = world({"v1.12.1": {}, "v1.12.2": {}, "v1.12.3": {}, "v1.13.0": {}}, files)
        plan, _ = self.sync(fake)
        self.assertEqual((plan["target"], plan["superseded"]), ("1.13.0", ["1.12.3", "1.12.2"]))
        self.assertIn("1.12.3, 1.12.2", ss.pr_body({**plan, "manifest_sha256": "m", "content_sha256": "c"}, []))

    def test_drafts_prereleases_and_unreleased_commits_are_ignored(self):
        fake = world({"v1.12.3": {}, "v1.13.0": {"prerelease": True}, "v1.14.0": {"draft": True}, "v2.0.0-beta": {}},
                     release_files("v1.12.3"))
        plan, _ = self.sync(fake)
        self.assertEqual(plan["target"], "1.12.3")
        self.assertFalse(any("master" in p or "heads" in p for p in fake.seen))

    def test_latest_marker_disagreement_is_an_error(self):
        fake = world({"v1.12.1": {}, "v1.12.3": {}}, latest="v1.12.1")
        with self.assertRaises(ss.SyncError):
            ss.fetch(self.gh(fake), self.root, self.out)

    def test_documentation_only_revision_uses_content_tag(self):
        data = content("1.12.3", lambda c: c["roadmap"]["later"].append("A corrected item."))
        files = {**release_files("v1.12.3"), **release_files("v1.12.3", data, 2, ref="content/v1.12.3-r2")}
        fake = world({"v1.12.3": {}}, files, content_tags={"content/v1.12.3-r1": 1, "content/v1.12.3-r2": 2})
        fake.routes[f"{REPO}/git/ref/tags/content/v1.12.3-r1"] = {"object": {"type": "commit", "sha": commit("x")}}
        plan, _ = self.sync(fake)
        self.assertEqual((plan["content_ref"], plan["content_revision"]), ("content/v1.12.3-r2", 2))
        self.assertIn("A corrected item.", (self.root / "site/roadmap.html").read_text(encoding="utf-8"))
        self.assertEqual(ss.read_lock(self.root)["content_commit"], commit("content/v1.12.3-r2"))

    def test_content_tag_must_descend_from_the_release(self):
        files = release_files("v1.12.3", content("1.12.3"), 1, ref="content/v1.12.3-r1")
        fake = world({"v1.12.3": {}}, files, content_tags={"content/v1.12.3-r1": 1}, compare="diverged")
        with self.assertRaises(ss.SyncError):
            ss.fetch(self.gh(fake), self.root, self.out)

    def test_rollback_to_previously_verified_content(self):
        files = {**release_files("v1.12.2"), **release_files("v1.12.3")}
        fake = world({"v1.12.2": {}, "v1.12.3": {}}, files)
        self.sync(fake, ref="v1.12.2")
        older = self.snapshot_of_files()
        self.sync(fake)
        self.assertEqual(ss.read_lock(self.root)["app_version"], "1.12.3")
        plan, _ = self.sync(fake, ref="v1.12.2")
        self.assertTrue(plan["pinned"])
        self.assertEqual(older, self.snapshot_of_files())
        with self.assertRaises(ss.SyncError):
            ss.fetch(self.gh(fake), self.root, self.out, "v9.9.9")

    def test_repeated_runs_produce_identical_output(self):
        fake = world({"v1.12.3": {}}, release_files("v1.12.3"))
        self.sync(fake)
        first = self.snapshot_of_files()
        self.assertEqual(ss.apply(self.root, self.out), [])
        self.assertEqual(first, self.snapshot_of_files())


class ValidationTests(Checkout):
    def bad(self, files, releases=None):
        fake = world(releases or {"v1.12.3": {}}, files)
        before = self.snapshot_of_files()
        with self.assertRaises(ss.SyncError):
            ss.fetch(self.gh(fake), self.root, self.out)
        self.assertFalse(self.out.exists())
        self.assertEqual(before, self.snapshot_of_files())

    def test_invalid_manifests_are_refused(self):
        cases = [
            lambda m: m.__setitem__("schema", "wtfa-website-manifest/2"),
            lambda m: m.__setitem__("app_version", "1.12.2"),
            lambda m: m.__setitem__("content_revision", 1),
            lambda m: m.__setitem__("extra", True),
            lambda m: m["files"].append({"path": "../.github/workflows/x.yml", "sha256": "0" * 64, "size": 1}),
            lambda m: m["files"].append({"path": "website/../src/install.ps1", "sha256": "0" * 64, "size": 1}),
            lambda m: m["files"].append({"path": "src/install.ps1", "sha256": "0" * 64, "size": 1}),
            lambda m: m["files"].append({"path": "docs/images/x.svg", "sha256": "0" * 64, "size": 1}),
            lambda m: m["files"].append(dict(m["files"][0])),
            lambda m: m["files"][0].__setitem__("size", ss.LIMITS["content"] + 1),
            lambda m: m["files"][0].__setitem__("sha256", "A" * 64),
            lambda m: m.__setitem__("files", []),
        ]
        for mutate in cases:
            with self.subTest(mutate=mutate):
                self.bad(release_files("v1.12.3", mutate=mutate))

    def test_hash_mismatch_and_incomplete_download_are_refused(self):
        files = release_files("v1.12.3")
        files[(commit("v1.12.3"), ss.CONTENT_PATH)] = content("1.12.3") + b" "
        self.bad(files)
        files = release_files("v1.12.3")
        files[(commit("v1.12.3"), ss.CONTENT_PATH)] = Resp(content("1.12.3")[:50], length=len(content("1.12.3")))
        self.bad(files)

    def test_unsafe_content_is_refused(self):
        def change(f):
            return lambda c: f(c)
        cases = [
            change(lambda c: c["roadmap"]["next"].append("[x](javascript:alert(1))")),
            change(lambda c: c["roadmap"]["next"].append("[x](http://example.com/)")),
            change(lambda c: c["roadmap"]["next"].append("[x](https://github.com/someone/else)")),
            change(lambda c: c["roadmap"]["next"].append("**unbalanced")),
            change(lambda c: c["roadmap"]["next"].append("text‮with a bidi override")),
            change(lambda c: c["roadmap"]["next"].append("two\nlines")),
            change(lambda c: c["roadmap"]["next"].append("")),
            change(lambda c: c["compatibility"]["pc"][0].__setitem__("level", "excellent")),
            change(lambda c: c["compatibility"]["pc"][0].__setitem__("label", "[x](/faq.html)")),
            change(lambda c: c.__setitem__("faq", [])),
            change(lambda c: c["roadmap"].__setitem__("later", [])),
        ]
        for tweak in cases:
            with self.subTest(tweak=tweak):
                self.bad(release_files("v1.12.3", content("1.12.3", tweak)))
        self.bad(release_files("v1.12.3", b'{"schema": 1, "schema": 2}'))
        self.bad(release_files("v1.12.3", content("1.12.3").replace(b'"app_version"', b'"x": NaN, "app_version"')))

    def test_raw_html_is_escaped_not_rendered(self):
        html = ss.inline('<script>alert(1)</script> & **bold `<code>`** [faq](/faq.html#hwinfo)', "t")
        self.assertEqual(html, '&lt;script&gt;alert(1)&lt;/script&gt; &amp; <b>bold <code>&lt;code&gt;</code></b> '
                               '<a href="/faq.html#hwinfo">faq</a>')

    def test_network_and_api_errors_fail_safely(self):
        for err in (500, 403, urllib.error.URLError("offline"), TimeoutError()):
            fake = world({"v1.12.3": {}}, release_files("v1.12.3"))
            fake.routes[f"{REPO}/contents/{ss.MANIFEST_PATH}?ref={commit('v1.12.3')}"] = err
            with self.subTest(err=err):
                self.bad({}) if False else None
                before = self.snapshot_of_files()
                with self.assertRaises(ss.SyncError):
                    ss.fetch(self.gh(fake), self.root, self.out)
                self.assertEqual(before, self.snapshot_of_files())
        fake = world({"v1.12.3": {}})
        fake.routes[f"{REPO}/releases?per_page=100"] = b"not json"
        with self.assertRaises(ss.SyncError):
            ss.fetch(self.gh(fake), self.root, self.out)

    def test_requests_outside_the_source_repository_are_refused(self):
        with self.assertRaises(ss.SyncError):
            ss.GitHub(opener=FakeGitHub({})).get("/repos/someone/else/releases")

    def test_snapshot_is_revalidated_and_limited(self):
        fake = world({"v1.12.3": {}}, release_files("v1.12.3"))
        ss.fetch(self.gh(fake), self.root, self.out)
        (self.out / "run.sh").write_text("echo", encoding="utf-8")
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)
        (self.out / "run.sh").unlink()
        (self.out / "site-content.json").write_bytes(content("1.12.3") + b"\n")
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)

    def test_unexpected_regions_in_pages_are_refused(self):
        page = self.root / "site/roadmap.html"
        page.write_text(page.read_text(encoding="utf-8").replace("<!-- wtfa:generated roadmap.later -->\n", ""), encoding="utf-8")
        fake = world({"v1.12.3": {}}, release_files("v1.12.3"))
        ss.fetch(self.gh(fake), self.root, self.out)
        with self.assertRaises(ss.SyncError):
            ss.apply(self.root, self.out)


class ScreenshotTests(Checkout):
    def test_changed_screenshot_hashes_are_reported_not_copied(self):
        reviewed = (ROOT / "site/assets/img/install-wizard.png").read_bytes()
        files = release_files("v1.12.2", images={"docs/images/install-wizard.png": reviewed, "docs/images/gpu.png": b"old"})
        files.update(release_files("v1.12.3", images={"docs/images/install-wizard.png": reviewed, "docs/images/gpu.png": b"new"}))
        fake = world({"v1.12.2": {}, "v1.12.3": {}}, files)
        self.sync(fake, ref="v1.12.2")
        site_images = sorted(p.name for p in (self.root / "site").rglob("*.png"))
        plan, changed = self.sync(fake)
        self.assertEqual([(s["path"], s["reviewed"]) for s in plan["screenshots"]], [("docs/images/gpu.png", False)])
        self.assertEqual(site_images, sorted(p.name for p in (self.root / "site").rglob("*.png")))
        self.assertIn("not reviewed", ss.pr_body(plan, changed))


class BranchDecisionTests(unittest.TestCase):
    LOCK = {"content_ref": "v1.12.3", "content_commit": commit(1), "content_sha256": "a"}

    def test_decisions(self):
        d = ss.branch_decision
        msg = "Website content\n\nContent-Sync: wtfa-site-sync\n"
        self.assertEqual(d(None, None, self.LOCK, False, False), "create")
        self.assertEqual(d("Manual fix", self.LOCK, self.LOCK, False, True), "refuse")
        self.assertEqual(d(msg, self.LOCK, self.LOCK, True, True), "unchanged")
        self.assertEqual(d(msg, self.LOCK, self.LOCK, False, True), "push")  # same content rebuilt on a newer master
        self.assertEqual(d(msg, self.LOCK, self.LOCK, True, False), "declined")
        newer = {**self.LOCK, "content_ref": "v1.13.0", "content_commit": commit(2)}
        self.assertEqual(d(msg, self.LOCK, newer, False, True), "push")   # superseded release: same PR
        self.assertEqual(d(msg, self.LOCK, newer, False, False), "push")  # new content after a declined one
        self.assertEqual(d(msg, None, newer, False, False), "push")


class RepositoryTests(unittest.TestCase):
    def test_pages_match_the_locked_snapshot(self):
        self.assertEqual(ss.check(ROOT), [])

    def test_version_markers_equal_the_verified_version(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import check_release_version as crv
        shown = set().union(*crv.markers().values())
        self.assertEqual(shown, {crv.verified_version()})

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
        allow = next(l for l in propose.splitlines() if "allowed=" in l)
        for path in ss.WRITABLE:
            self.assertIn(path.replace(".", "\\.").replace("index\\.html", "").split("/")[0], allow)
        for never in (".github", "iam", "infra", "privacy"):
            self.assertNotIn(never, allow)
        self.assertFalse(any(p.startswith((".github", "iam/", "infra/", "scripts/")) or "privacy" in p for p in ss.WRITABLE))


if __name__ == "__main__":
    unittest.main()
