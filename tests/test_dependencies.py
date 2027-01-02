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
GO_PKG = ("Go", "github.com/gruntwork-io/terragrunt")


def rng(*events, kind="SEMVER"):
    return {"type": kind, "events": [dict([e]) for e in events]}


def vuln(*ranges, versions=None, vid="TEST-1", eco="Go", name="github.com/gruntwork-io/terragrunt"):
    aff = {"package": {"ecosystem": eco, "name": name}, "ranges": list(ranges)}
    if versions is not None:
        aff["versions"] = versions
    return {"id": vid, "affected": [aff]}


class VersionTests(unittest.TestCase):
    def test_numeric_order_and_prereleases_first(self):
        self.assertLess(cd.parse_version("1.9.0"), cd.parse_version("1.10.0"))
        self.assertLess(cd.parse_version("1.0.0-rc1"), cd.parse_version("1.0.0"))
        self.assertEqual(cd.parse_version("v2.1"), cd.parse_version("2.1.0"))
        self.assertLess(cd.parse_version("v0.0.0-20250101000000-abcdef123456"), cd.parse_version("0.0.1"))

    def test_unparseable_version_is_unknown_not_clean(self):
        with self.assertRaises(cd.Unknown):
            cd.parse_version("1.2.x")


class RangeTests(unittest.TestCase):
    """The OSV schema's evaluation: SEMVER/ECOSYSTEM ranges, introduced/fixed/last_affected/limit."""

    def test_fixed_and_last_affected(self):
        r = rng(("introduced", "1.0.0"), ("fixed", "1.2.0"))
        self.assertTrue(cd.range_affects(r, "1.1.9"))
        self.assertFalse(cd.range_affects(r, "1.2.0"))
        self.assertFalse(cd.range_affects(r, "0.9.0"))
        r = rng(("introduced", "0"), ("last_affected", "2.0.0"))
        self.assertTrue(cd.range_affects(r, "2.0.0"))
        self.assertFalse(cd.range_affects(r, "2.0.1"))

    def test_events_out_of_order_and_several_windows(self):
        r = rng(("fixed", "2.5.0"), ("introduced", "2.0.0"), ("fixed", "1.5.0"), ("introduced", "1.0.0"))
        for v, want in (("0.9.0", False), ("1.2.0", True), ("1.7.0", False), ("2.1.0", True), ("3.0.0", False)):
            self.assertEqual(cd.range_affects(r, v), want, v)

    def test_introduced_zero_covers_pseudo_versions(self):
        self.assertTrue(cd.range_affects(rng(("introduced", "0"), ("fixed", "1.0.0")),
                                         "0.0.0-20250101000000-abcdef123456"))

    def test_limit_events(self):
        r = rng(("introduced", "0"), ("limit", "2.0.0"))
        self.assertTrue(cd.range_affects(r, "1.9.0"))
        self.assertFalse(cd.range_affects(r, "2.0.0"))
        self.assertTrue(cd.range_affects(rng(("introduced", "0"), ("limit", "*")), "9.0.0"))

    def test_unsupported_or_malformed_ranges_are_unknown(self):
        for bad in (rng(("introduced", "0"), ("fixed", "abc123"), kind="GIT"),
                    {"type": "SEMVER", "events": []},
                    rng(("introduced", "0"), ("weird", "1.0.0")),
                    {"type": "SEMVER", "events": [{"introduced": "0", "fixed": "1.0.0"}]},
                    rng(("introduced", "0"), ("fixed", "not-a-version!")),
                    {"type": "NEWTYPE", "events": [{"introduced": "0"}]}):
            with self.subTest(bad=bad), self.assertRaises(cd.Unknown):
                cd.range_affects(bad, "1.0.0")


class EvaluateTests(unittest.TestCase):
    def test_github_actions_ranges_are_evaluated_here(self):
        # OSV's server-side matching returns nothing for this ecosystem: the reason ranges are evaluated here.
        self.assertEqual(cd.evaluate(TJ, "GitHub Actions", "tj-actions/changed-files", "45.0.7"), "affected")
        self.assertEqual(cd.evaluate(TJ, "GitHub Actions", "TJ-Actions/Changed-Files", "45.0.7"), "affected")
        self.assertEqual(cd.evaluate(TJ, "GitHub Actions", "tj-actions/changed-files", "46.0.1"), "not affected")

    def test_open_ended_branch_range_respects_the_advisory_bound(self):
        for version, want in (("2.27.0", "affected"), ("3.27.0", "affected"), ("3.28.3", "not affected"),
                              ("4.39.6", "not affected")):
            self.assertEqual(cd.evaluate(CODEQL, "GitHub Actions", "github/codeql-action", version), want, version)

    def test_go_module_withdrawn_and_other_packages(self):
        self.assertEqual(cd.evaluate(TERRAGRUNT, *GO_PKG, "0.50.0"), "affected")
        self.assertEqual(cd.evaluate(TERRAGRUNT, *GO_PKG, "1.2.4"), "not affected")
        self.assertEqual(cd.evaluate(dict(TERRAGRUNT, withdrawn="2026-01-01"), *GO_PKG, "0.50.0"), "not affected")
        self.assertEqual(cd.evaluate(TERRAGRUNT, "Go", "github.com/other/module", "0.50.0"), "not affected")

    def test_git_range_without_versions_is_unknown(self):
        v = vuln(rng(("introduced", "0"), ("fixed", "a" * 40), kind="GIT"))
        self.assertTrue(cd.evaluate(v, *GO_PKG, "1.2.4").startswith("unknown"))

    def test_git_range_with_listed_versions_uses_the_list(self):
        v = vuln(rng(("introduced", "0"), ("fixed", "a" * 40), kind="GIT"), versions=["1.2.3", "v1.2.4"])
        self.assertEqual(cd.evaluate(v, *GO_PKG, "1.2.4"), "affected")
        self.assertEqual(cd.evaluate(v, *GO_PKG, "1.2.5"), "not affected")

    def test_a_definite_match_wins_over_an_unknown_range(self):
        v = vuln(rng(("introduced", "0"), kind="GIT"), rng(("introduced", "1.0.0"), ("fixed", "2.0.0")))
        self.assertEqual(cd.evaluate(v, *GO_PKG, "1.5.0"), "affected")
        self.assertTrue(cd.evaluate(v, *GO_PKG, "2.5.0").startswith("unknown"))

    def test_incomplete_records_are_unknown(self):
        self.assertTrue(cd.evaluate({"id": "X"}, *GO_PKG, "1.0.0").startswith("unknown"))
        self.assertTrue(cd.evaluate(vuln(), *GO_PKG, "1.0.0").startswith("unknown"))
        bad_bound = copy.deepcopy(CODEQL)
        bad_bound["affected"][1]["database_specific"]["last_known_affected_version_range"] = "between 2 and 3"
        self.assertTrue(cd.evaluate(bad_bound, "GitHub Actions", "github/codeql-action", "4.0.0").startswith("unknown"))
        with self.assertRaises(cd.Unknown):
            cd.evaluate({"affected": []}, *GO_PKG, "1.0.0")


class InventoryTests(unittest.TestCase):
    def test_inventory_matches_repository(self):
        self.assertEqual(cd.inventory_errors(), [])

    def test_every_component_says_where_credentials_are_present(self):
        for c in cd.load_inventory():
            self.assertIsInstance(c["aws_credentials"], bool, c["name"])
        privileged = {c["name"] for c in cd.load_inventory() if c["aws_credentials"]}
        self.assertLessEqual({"terraform", "terraform-provider-aws", "terragrunt",
                              "aws-actions/configure-aws-credentials"}, privileged)

    def test_drift_is_reported(self):
        comps = cd.load_inventory()
        pins, _ = cd.discover()
        bumped = copy.deepcopy(comps)
        next(c for c in bumped if c["name"] == "trivy")["version"] = "0.1.0"
        self.assertTrue(any("trivy: pinned as 0.77.0" in e for e in cd.consistency_errors(bumped, pins)))
        missing = [c for c in comps if c["name"] != "terragrunt"]
        self.assertTrue(any("terragrunt is pinned" in e for e in cd.consistency_errors(missing, pins)))
        wrong_sha = copy.deepcopy(comps)
        next(c for c in wrong_sha if c["name"] == "actions/checkout")["sha"] = "0" * 40
        self.assertTrue(any("actions/checkout: workflows pin" in e for e in cd.consistency_errors(wrong_sha, pins)))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for rel in ("scripts/ci", ".github/workflows", "infra", "security", "tools/site-docs"):
            (self.tmp / rel).mkdir(parents=True)
        for rel in ("scripts/ci/install-tools.sh", "infra/versions.tf", "infra/.terraform.lock.hcl",
                    "infra/.tflint.hcl", "security/components.json", "tools/site-docs/requirements.txt"):
            shutil.copy(ROOT / rel, self.tmp / rel)
        for wf in (ROOT / ".github/workflows").glob("*.yml"):
            shutil.copy(wf, self.tmp / ".github/workflows" / wf.name)
        self.assertEqual(cd.inventory_errors(self.tmp), [])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def append(self, rel, text):
        with open(self.tmp / rel, "a", encoding="utf-8") as fh:
            fh.write(text)

    def errors(self):
        return "\n".join(cd.inventory_errors(self.tmp))

    def test_python_requirements_need_an_exact_version_and_a_hash(self):
        for line in ("requests>=2", "requests==2.33.0", "-r other.txt", "--index-url https://example.com/simple",
                     "x==1.0 --hash=sha256:" + "0" * 64 + " ; python_version >= '3'"):
            with self.subTest(line):
                (self.tmp / "tools/site-docs/requirements-extra.txt").write_text(line + "\n", encoding="utf-8")
                self.assertIn("exact version and a sha256 hash", self.errors())
        (self.tmp / "tools/site-docs/requirements-extra.txt").write_text(
            "evil==1.0 \\\n    --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
        self.assertIn("evil is pinned in tools/site-docs/requirements-extra.txt but missing", self.errors())

    def test_an_unreviewed_pip_command_is_reported(self):
        self.append(".github/workflows/ci.yml", "      - run: python3 -m pip install requests\n")
        self.assertIn("downloads or runs outside code", self.errors())

    def test_unpinned_and_uncommented_actions(self):
        self.append(".github/workflows/x.yml", "jobs:\n  a:\n    steps:\n      - uses: evil/action@v1\n"
                    "      - uses: some/tool@" + "a" * 40 + "\n      - uses: 'quoted/tool@main'\n"
                    "      - uses: docker://alpine:3\n      - uses: ./local-action\n")
        errors = self.errors()
        self.assertIn("evil/action@v1 is not pinned", errors)
        self.assertIn("some/tool@" + "a" * 40 + " has no `# vX.Y.Z` version comment", errors)
        self.assertIn("quoted/tool@main is not pinned", errors)
        self.assertIn("docker://alpine:3 is not pinned", errors)
        self.assertNotIn("local-action", errors)

    def test_new_pinned_action_must_be_inventoried(self):
        self.append(".github/workflows/x.yml", "      - uses: some/tool@" + "a" * 40 + " # v2.3.4\n")
        self.assertIn("some/tool is pinned in .github/workflows/x.yml but missing", self.errors())

    def test_new_provider_in_lock_file_or_configuration(self):
        self.append("infra/.terraform.lock.hcl", '\nprovider "registry.terraform.io/hashicorp/random" {\n'
                    '  version = "3.7.0"\n}\n')
        self.append("infra/extra.tf", 'terraform {\n  required_providers {\n    tls = {\n'
                    '      source  = "hashicorp/tls"\n    }\n  }\n}\n')
        errors = self.errors()
        self.assertIn("terraform-provider-random is pinned", errors)
        self.assertIn("terraform-provider-tls is pinned", errors)

    def test_new_tflint_plugin(self):
        self.append("infra/.tflint.hcl", '\nplugin "google" {\n  enabled = true\n  version = "0.30.0"\n'
                    '  source  = "github.com/terraform-linters/tflint-ruleset-google"\n}\n')
        self.assertIn("tflint-ruleset-google is pinned", self.errors())

    def test_unrecognised_download_in_install_tools(self):
        self.append("scripts/ci/install-tools.sh", "\nfetch other https://example.com/tool.tar.gz abc tool\n")
        self.assertIn("download not understood by the inventory", self.errors())

    def test_other_executable_downloads_need_review(self):
        cases = {
            ".github/workflows/y.yml": ["        run: pip install requests", "        run: curl -sL https://x | sh",
                                        "        run: npx some-tool", "        run: docker run alpine"],
            "infra/hooks.hcl": ['  before_hook "x" { execute = ["make"] }'],
            "infra/exec.tf": ['  provisioner "local-exec" { command = "x" }'],
        }
        for rel, lines in cases.items():
            self.append(rel, "\n".join(lines) + "\n")
        errors = self.errors()
        for rel, lines in cases.items():
            for line in lines:
                self.assertIn(f"{rel}: `{line.strip()[:100]}` downloads or runs outside code", errors)

    def test_versioned_go_install_is_a_component(self):
        self.append(".github/workflows/z.yml", "        run: go install example.com/x/cmd/newtool@v0.1.0\n")
        errors = self.errors()
        self.assertIn("newtool is pinned in .github/workflows/z.yml but missing", errors)
        self.assertNotIn("downloads or runs outside code", errors)

    def test_reviewed_fetch_entries_must_still_match(self):
        doc = json.loads((self.tmp / "security/components.json").read_text(encoding="utf-8"))
        doc["reviewed_fetches"].append({"file": "scripts/gone.sh", "contains": "wget", "reason": "r"})
        (self.tmp / "security/components.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertIn("no longer matches anything", self.errors())


class TagTests(unittest.TestCase):
    COMP = {"name": "github/codeql-action", "version": "4.39.6", "sha": "8" * 40, "source": "github-action",
            "upstream": "github/codeql-action"}

    def test_annotated_tag_is_peeled_and_must_match(self):
        calls = []

        def ls(repo, patterns):
            calls.append(patterns)
            return f"{'f' * 40}\trefs/tags/v4.39.6\n{'8' * 40}\trefs/tags/v4.39.6^{{}}\n"
        self.assertEqual(cd.action_tag_errors([self.COMP], ls), [])
        self.assertEqual(calls[0], ["refs/tags/v4.39.6", "refs/tags/v4.39.6^{}"])
        moved = cd.action_tag_errors([dict(self.COMP, sha="9" * 40)], ls)
        self.assertTrue(any("that tag points at " + "8" * 40 in e for e in moved))

    def test_lightweight_tag_missing_tag_and_failure(self):
        self.assertEqual(cd.action_tag_errors([self.COMP], lambda r, p: f"{'8' * 40}\trefs/tags/v4.39.6\n"), [])
        self.assertIn("upstream has no tag v4.39.6", cd.action_tag_errors([self.COMP], lambda r, p: "")[0])

        def broken(repo, patterns):
            raise OSError("offline")
        self.assertIn("could not read upstream tags", cd.action_tag_errors([self.COMP], broken)[0])

    def test_tag_prefix(self):
        go = {"upstream": "golang/go", "tag_prefix": "go"}
        out = "a\trefs/tags/go1.27.5\nb\trefs/tags/go1.26.12\nc\trefs/tags/weekly.2011\n"
        self.assertEqual(cd.latest_release(go, lambda r, p: out), "1.27.5")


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


def govulncheck_messages():
    return [
        {"config": {"scanner_name": "govulncheck", "scan_mode": "binary"}},
        {"SBOM": {"go_version": "go1.25.10", "modules": [{"path": "github.com/hashicorp/terraform", "version": "(devel)"},
                                                         {"path": "google.golang.org/grpc", "version": "v1.80.0"}]}},
        {"osv": {"id": "GO-2026-6061", "aliases": ["GHSA-hrxh-6v49-42gf"], "summary": "grpc | RBAC"}},
        {"osv": {"id": "GO-2026-7037", "aliases": ["CVE-2026-97048"], "summary": "net/http allocations"}},
        {"osv": {"id": "GO-2026-0001", "aliases": [], "summary": "terraform itself"}},
        {"finding": {"osv": "GO-2026-6061", "fixed_version": "v1.82.1",
                     "trace": [{"module": "google.golang.org/grpc", "version": "v1.80.0"}]}},
        {"finding": {"osv": "GO-2026-6061", "fixed_version": "v1.82.1",
                     "trace": [{"module": "google.golang.org/grpc", "version": "v1.80.0", "package": "x",
                                "function": "Serve"}]}},
        {"finding": {"osv": "GO-2026-7037", "fixed_version": "v1.25.13",
                     "trace": [{"module": "stdlib", "version": "v1.25.10", "package": "mime"}]}},
        {"finding": {"osv": "GO-2026-0001", "trace": [{"module": "github.com/hashicorp/terraform",
                                                       "version": "(devel)"}]}},
    ]


class EmbeddedTests(unittest.TestCase):
    def test_strongest_evidence_per_advisory(self):
        r = cd.embedded_report(govulncheck_messages())
        self.assertEqual((r["go"], r["modules"]), ("1.25.10", 2))
        by_id = {a["id"]: a for a in r["advisories"]}
        self.assertEqual(by_id["GO-2026-6061"]["level"], "symbol")
        self.assertEqual(by_id["GO-2026-6061"]["fixed"], "v1.82.1")
        self.assertEqual(by_id["GO-2026-7037"]["level"], "package")
        self.assertTrue(by_id["GO-2026-0001"]["main_module"])
        self.assertEqual(by_id["GO-2026-0001"]["fixed"], "no fix")

    def test_no_build_information_is_an_error(self):
        with self.assertRaises(cd.Unknown):
            cd.embedded_report([{"config": {}}])

    def test_severity_comes_from_the_github_alias(self):
        cache, calls = {}, []

        def get(url):
            calls.append(url)
            return {"database_specific": {"severity": "HIGH"}}
        self.assertEqual(cd.severity(["CVE-1", "GHSA-hrxh-6v49-42gf"], get, cache), "HIGH")
        self.assertEqual(cd.severity(["GHSA-hrxh-6v49-42gf"], get, cache), "HIGH")
        self.assertEqual(len(calls), 1)
        self.assertEqual(cd.severity(["CVE-2026-97048"], get, cache), "not rated")


class OnlineTests(unittest.TestCase):
    COMPONENT = {"name": "tj-actions/changed-files", "version": "45.0.7", "aws_credentials": False,
                 "updates": "Dependabot", "upstream": "tj-actions/changed-files", "source": "x",
                 "advisories": {"ecosystem": "GitHub Actions", "package": "tj-actions/changed-files"}}
    EXC = {"id": "GHSA-mrrh-fwg8-r2c3", "component": "tj-actions/changed-files", "reason": "r",
           "expires": "2027-01-31", "reviewed_by": "owner"}

    @staticmethod
    def osv(all_pages, server=None):
        """Fake api.osv.dev: package queries page through all_pages; version queries return server."""
        calls = []
        pages = list(all_pages)

        def post(url, body):
            calls.append(body)
            if "version" in body:
                return server if server is not None else {}
            return pages.pop(0)
        return post, calls

    def run_online(self, post, comps=None, exceptions=(), ls=lambda r, p: "", **kw):
        return cd.online(comps or [self.COMPONENT], list(exceptions), TODAY, post, ls, **kw)

    def test_affected_version_fails_and_paginates(self):
        post, calls = self.osv([{"vulns": [], "next_page_token": "t"}, {"vulns": [TJ]}])
        errors, warnings, rows, _ = self.run_online(post, ls=lambda r, p: "x\trefs/tags/v46.0.1\n")
        self.assertEqual(calls[1]["page_token"], "t")
        self.assertTrue(any("GHSA-mrrh-fwg8-r2c3" in e for e in errors))
        self.assertTrue(any("46.0.1 is released" in w for w in warnings))

    def test_server_side_match_counts_even_when_local_evaluation_misses(self):
        post, _ = self.osv([{}], server={"vulns": [{"id": "GO-2099-0001"}]})
        errors, _, rows, _ = self.run_online(post)
        self.assertTrue(any("affected by GO-2099-0001" in e for e in errors))

    def test_unknown_advisory_fails_until_reviewed(self):
        odd = vuln(rng(("introduced", "0"), kind="GIT"), vid="GHSA-odd", eco="GitHub Actions",
                   name="tj-actions/changed-files")
        post, _ = self.osv([{"vulns": [odd]}])
        errors, _, rows, _ = self.run_online(post)
        self.assertTrue(any("GHSA-odd could not be evaluated" in e for e in errors))
        self.assertIn("UNKNOWN GHSA-odd", rows[0][1])
        post, _ = self.osv([{"vulns": [odd]}])
        errors, _, _, _ = self.run_online(post, exceptions=[dict(self.EXC, id="GHSA-odd")])
        self.assertEqual(errors, [])

    def test_exception_hides_one_advisory_until_it_expires(self):
        post, _ = self.osv([{"vulns": [TJ]}])
        errors, _, rows, _ = self.run_online(post, exceptions=[self.EXC])
        self.assertEqual(errors, [])
        self.assertIn("excepted", rows[0][1])
        post, _ = self.osv([{"vulns": [TJ]}])
        errors, _, _, _ = self.run_online(post, exceptions=[dict(self.EXC, expires="2026-12-01")])
        self.assertTrue(any("expired" in e for e in errors))

    def test_unreachable_or_malformed_data_fails_closed(self):
        def down(url, body):
            raise OSError("network down")
        for post in (down, self.osv([["not", "a", "dict"]])[0], self.osv([{"vulns": [{"no": "id"}]}])[0],
                     self.osv([{"vulns": "x"}])[0], self.osv([{"vulns": [], "next_page_token": 5}])[0]):
            errors, _, rows, _ = self.run_online(post)
            self.assertTrue(any("failing closed" in e for e in errors), errors)
            self.assertTrue(rows[0][1].startswith("UNKNOWN"))

    def test_endless_pagination_fails_closed(self):
        def post(url, body):
            return {"vulns": [], "next_page_token": "again"}
        errors, _, _, _ = self.run_online(post)
        self.assertTrue(any("pages" in e for e in errors))

    def test_binaries_scanned_reported_and_missing_ones_fail(self):
        tf = {"name": "terraform", "version": "1.15.5", "aws_credentials": True, "updates": "manual",
              "upstream": "hashicorp/terraform", "binary": "terraform",
              "advisories": {"ecosystem": "Go", "package": "github.com/hashicorp/terraform"}}
        tg = dict(tf, name="terragrunt", binary="terragrunt")
        post, _ = self.osv([{}, {}])
        errors, warnings, _, embedded = self.run_online(
            post, comps=[tf, tg], binaries={"terraform": Path("terraform")},
            scan=lambda p: govulncheck_messages(), get=lambda url: {"database_specific": {"severity": "HIGH"}})
        self.assertTrue(any("terragrunt: binary terragrunt not found" in e for e in errors))
        self.assertTrue(any(w.startswith("terraform (runs with AWS credentials): 1 advisories with a vulnerable "
                                         "function compiled in") and "HIGH" in w for w in warnings), warnings)
        text = cd.summary_markdown([], embedded, [], [])
        self.assertIn("| [GO-2026-6061](https://pkg.go.dev/vuln/GO-2026-6061) | HIGH | google.golang.org/grpc | "
                      "v1.80.0 | v1.82.1 | grpc / RBAC |", text)
        self.assertIn("| terraform | 1.25.10 | 2 | 1 | 1 | 0 |", text, "own-module finding excluded from counts")

    def test_a_scan_that_did_not_run_is_an_error(self):
        tf = {"name": "terraform", "version": "1.15.5", "aws_credentials": True, "updates": "manual",
              "upstream": "hashicorp/terraform", "binary": "terraform",
              "advisories": {"ecosystem": "Go", "package": "github.com/hashicorp/terraform"}}

        def scan(path):
            raise cd.Unknown("govulncheck exited 1")
        post, _ = self.osv([{}])
        errors, _, _, _ = self.run_online(post, comps=[tf], binaries={"terraform": Path("terraform")}, scan=scan)
        self.assertTrue(any("govulncheck could not scan" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
