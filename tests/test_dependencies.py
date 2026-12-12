import copy
import datetime as dt
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT
import check_dependencies as cd

TODAY = dt.date(2026, 12, 12)
# Shapes copied from real OSV records (trimmed).
TJ = {"id": "GHSA-mrrh-fwg8-r2c3", "affected": [{"package": {"ecosystem": "GitHub Actions", "name": "tj-actions/changed-files"},
      "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "46.0.1"}]}]}]}
CODEQL = {"id": "GHSA-vqf5-2xx6-9wfm", "affected": [
    {"package": {"ecosystem": "GitHub Actions", "name": "github/codeql-action"},
     "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "3.26.11"}, {"fixed": "3.28.3"}]}],
     "database_specific": {"last_known_affected_version_range": "<= 3.28.2"}},
    {"package": {"ecosystem": "GitHub Actions", "name": "github/codeql-action"},
     "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "2.26.11"}]}],
     "database_specific": {"last_known_affected_version_range": "< 3.0.0"}}]}
TERRAGRUNT = {"id": "GHSA-hcvx-6gpv-2x44", "affected": [{"package": {"ecosystem": "Go", "name": "github.com/gruntwork-io/terragrunt"},
              "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.1.2"}]}]}]}


class RangeTests(unittest.TestCase):
    def test_versions_compare_numerically_and_prereleases_sort_first(self):
        self.assertLess(cd.parse_version("1.9.0"), cd.parse_version("1.10.0"))
        self.assertLess(cd.parse_version("1.0.0-rc1"), cd.parse_version("1.0.0"))
        self.assertEqual(cd.parse_version("v2.1"), cd.parse_version("2.1.0"))

    def test_fixed_and_last_affected(self):
        ev = [{"introduced": "1.0.0"}, {"fixed": "1.2.0"}]
        self.assertTrue(cd.range_affects(ev, "1.1.9"))
        self.assertFalse(cd.range_affects(ev, "1.2.0"))
        self.assertFalse(cd.range_affects(ev, "0.9.0"))
        self.assertTrue(cd.range_affects([{"introduced": "0"}, {"last_affected": "2.0.0"}], "2.0.0"))
        self.assertFalse(cd.range_affects([{"introduced": "0"}, {"last_affected": "2.0.0"}], "2.0.1"))

    def test_github_actions_ranges_are_evaluated_here(self):
        # OSV's own version matching returns nothing for this ecosystem: the reason the ranges are evaluated here.
        self.assertTrue(cd.affects(TJ, "GitHub Actions", "tj-actions/changed-files", "45.0.7"))
        self.assertTrue(cd.affects(TJ, "GitHub Actions", "TJ-Actions/Changed-Files", "45.0.7"))
        self.assertFalse(cd.affects(TJ, "GitHub Actions", "tj-actions/changed-files", "46.0.1"))

    def test_open_ended_branch_range_respects_the_advisory_bound(self):
        self.assertTrue(cd.affects(CODEQL, "GitHub Actions", "github/codeql-action", "2.27.0"))
        self.assertTrue(cd.affects(CODEQL, "GitHub Actions", "github/codeql-action", "3.27.0"))
        self.assertFalse(cd.affects(CODEQL, "GitHub Actions", "github/codeql-action", "3.28.3"))
        self.assertFalse(cd.affects(CODEQL, "GitHub Actions", "github/codeql-action", "4.39.6"))

    def test_go_module_and_withdrawn(self):
        self.assertTrue(cd.affects(TERRAGRUNT, "Go", "github.com/gruntwork-io/terragrunt", "0.50.0"))
        self.assertFalse(cd.affects(TERRAGRUNT, "Go", "github.com/gruntwork-io/terragrunt", "1.2.4"))
        self.assertFalse(cd.affects(dict(TERRAGRUNT, withdrawn="2026-01-01"), "Go",
                                    "github.com/gruntwork-io/terragrunt", "0.50.0"))
        self.assertFalse(cd.affects(TERRAGRUNT, "Go", "github.com/other/module", "0.50.0"))


class InventoryTests(unittest.TestCase):
    def test_inventory_matches_repository(self):
        self.assertEqual(cd.consistency_errors(cd.load_inventory(), cd.actual_pins()), [])

    def test_every_component_says_where_credentials_are_present(self):
        for c in cd.load_inventory():
            self.assertIsInstance(c["aws_credentials"], bool, c["name"])
        privileged = {c["name"] for c in cd.load_inventory() if c["aws_credentials"]}
        self.assertLessEqual({"terraform", "terraform-provider-aws", "terragrunt",
                              "aws-actions/configure-aws-credentials"}, privileged)

    def test_drift_is_reported(self):
        comps = cd.load_inventory()
        pins = cd.actual_pins()
        bumped = copy.deepcopy(comps)
        next(c for c in bumped if c["name"] == "trivy")["version"] = "0.1.0"
        self.assertTrue(any("trivy: pinned as 0.77.0" in e for e in cd.consistency_errors(bumped, pins)))
        missing = [c for c in comps if c["name"] != "terragrunt"]
        self.assertTrue(any("terragrunt is pinned" in e for e in cd.consistency_errors(missing, pins)))
        wrong_sha = copy.deepcopy(comps)
        next(c for c in wrong_sha if c["name"] == "actions/checkout")["sha"] = "0" * 40
        self.assertTrue(any("actions/checkout: workflows pin" in e for e in cd.consistency_errors(wrong_sha, pins)))

    def test_new_pins_and_unpinned_actions_are_found(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            for rel in ("scripts/ci", ".github/workflows", "infra"):
                (tmp / rel).mkdir(parents=True)
            shutil.copy(ROOT / "scripts/ci/install-tools.sh", tmp / "scripts/ci/install-tools.sh")
            for f in ("versions.tf", ".terraform.lock.hcl", ".tflint.hcl"):
                shutil.copy(ROOT / "infra" / f, tmp / "infra" / f)
            (tmp / ".github/workflows/x.yml").write_text(
                "jobs:\n  a:\n    steps:\n      - uses: evil/action@v1\n"
                "      - uses: some/tool@" + "a" * 40 + " # v2.3.4\n", encoding="utf-8")
            pins = cd.actual_pins(tmp)
            self.assertEqual(pins["evil/action@v1"]["versions"], {"unpinned"})
            self.assertEqual(pins["some/tool"]["versions"], {"2.3.4"})
            errors = cd.consistency_errors(cd.load_inventory(), pins)
            self.assertTrue(any("evil/action@v1 is pinned" in e for e in errors))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ExceptionTests(unittest.TestCase):
    def entry(self, **kw):
        e = {"id": "GHSA-xxxx", "component": "trivy", "reason": "not reachable", "expires": "2027-01-31",
             "reviewed_by": "owner"}
        e.update(kw)
        return e

    def test_structure_is_checked_without_expiry_on_pull_requests(self):
        self.assertEqual(cd.exception_errors([self.entry(expires="2020-01-01")], None), [])
        self.assertTrue(cd.exception_errors([self.entry(reason="")], None))

    def test_expiry_is_enforced_weekly(self):
        self.assertTrue(any("expired" in e for e in cd.exception_errors([self.entry(expires="2026-12-01")], TODAY)))
        self.assertTrue(any("180 days" in e for e in cd.exception_errors([self.entry(expires="2028-01-01")], TODAY)))
        self.assertEqual(cd.exception_errors([self.entry()], TODAY), [])

    def test_repository_exceptions_are_well_formed(self):
        self.assertEqual(cd.exception_errors(cd.load_exceptions(), None), [])


class OnlineTests(unittest.TestCase):
    COMPONENT = {"name": "tj-actions/changed-files", "version": "45.0.7", "aws_credentials": False,
                 "updates": "Dependabot", "upstream": "tj-actions/changed-files",
                 "advisories": {"ecosystem": "GitHub Actions", "package": "tj-actions/changed-files"}}

    def post(self, pages):
        calls = []

        def post(url, body):
            calls.append(body)
            return pages.pop(0)
        return post, calls

    def test_affected_version_fails_and_paginates(self):
        post, calls = self.post([{"vulns": [], "next_page_token": "t"}, {"vulns": [TJ]}])
        errors, warnings, rows, _ = cd.online([self.COMPONENT], [], TODAY, post, lambda repo: "46.0.1")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["page_token"], "t")
        self.assertTrue(any("GHSA-mrrh-fwg8-r2c3" in e for e in errors))
        self.assertTrue(any("46.0.1 is released" in w for w in warnings))

    def test_exception_hides_one_advisory_until_it_expires(self):
        exc = {"id": "GHSA-mrrh-fwg8-r2c3", "component": "tj-actions/changed-files", "reason": "r",
               "expires": "2027-01-31", "reviewed_by": "owner"}
        post, _ = self.post([{"vulns": [TJ]}])
        errors, _, rows, _ = cd.online([self.COMPONENT], [exc], TODAY, post, lambda repo: None)
        self.assertEqual(errors, [])
        self.assertIn("excepted", rows[0][1])
        post, _ = self.post([{"vulns": [TJ]}])
        errors, _, _, _ = cd.online([self.COMPONENT], [dict(exc, expires="2026-12-01")], TODAY, post, lambda r: None)
        self.assertTrue(any("expired" in e for e in errors))

    def test_unreachable_advisory_data_fails_closed(self):
        def post(url, body):
            raise OSError("network down")
        errors, _, _, _ = cd.online([self.COMPONENT], [], TODAY, post, lambda repo: None)
        self.assertTrue(any("failing closed" in e for e in errors))

    def test_summary_lists_every_component(self):
        post, _ = self.post([{"vulns": []}])
        _, _, rows, _ = cd.online([self.COMPONENT], [], TODAY, post, lambda repo: "45.0.7")
        text = cd.summary_markdown(rows, [("x", "1.25.1", 3, 2, 1)], [], [])
        self.assertIn("| tj-actions/changed-files | 45.0.7 | 45.0.7 | no | none |", text)
        self.assertIn("| x | 1.25.1 | 3 | 2 | 1 |", text)


class BuildInfoTests(unittest.TestCase):
    def test_reads_go_version_and_modules(self):
        def varint(n):
            out = b""
            while True:
                b = n & 0x7F
                n >>= 7
                out += bytes([b | (0x80 if n else 0)])
                if not n:
                    return out
        mod = ("path\tgithub.com/x/tool\nmod\tgithub.com/x/tool\tv1.2.3\th1:abc=\n"
               "dep\tgolang.org/x/net\tv0.30.0\th1:def=\ndep\tgithub.com/y/z\tv1.0.0\th1:g=\n=>\tgithub.com/y/z\tv1.0.1\th1:h=\n")
        mod = "0" * 16 + mod + "1" * 16
        header = cd.BUILDINFO_MAGIC + bytes([8, 2]) + b"\x00" * 16
        blob = b"junk" * 10 + header + varint(len("go1.25.3")) + b"go1.25.3" + varint(len(mod)) + mod.encode()
        tmp = Path(tempfile.mkdtemp()) / "tool"
        try:
            tmp.write_bytes(blob + b"\x00" * 64)
            info = cd.go_buildinfo(tmp)
            self.assertEqual(info["go"], "1.25.3")
            self.assertEqual(info["main"], ("github.com/x/tool", "v1.2.3"))
            self.assertEqual(info["deps"], {"golang.org/x/net": "v0.30.0", "github.com/y/z": "v1.0.1"})
            tmp.write_bytes(b"not a go binary" * 10)
            self.assertIsNone(cd.go_buildinfo(tmp))
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
