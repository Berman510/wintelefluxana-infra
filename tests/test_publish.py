import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import (ACCOUNT, ENV, OUTPUTS, ROOT, SITE_BUCKET, STATE_BUCKET, AwsFail, FakeRunner, deep,
                     distribution, site_bucket_responses)

import publish
from wtfa_common import Aws, GuardError

REV = "a" * 40


def ok_smoke(manifest):
    return [f"live {manifest['revision']}"]


def failing_smoke(manifest):
    raise GuardError("hash mismatch")


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.site = Path(self.tmp) / "site"
        shutil.copytree(ROOT / "site", self.site)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def publish(self, responses=None, outputs=None, env=None, smoke=ok_smoke, dry_run=False):
        runner = FakeRunner(responses or site_bucket_responses())
        sleeps = []
        log = publish.run_publish(Aws(runner), outputs or dict(OUTPUTS), env or dict(ENV), self.site, REV, smoke,
                                  sleep=sleeps.append, dry_run=dry_run)
        return log, runner, sleeps

    def assertRejectedBeforeWrites(self, contains, **kw):
        runner_holder = {}
        responses = kw.pop("responses", None) or site_bucket_responses()
        runner = FakeRunner(responses)
        runner_holder["r"] = runner
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), kw.get("outputs") or dict(OUTPUTS), kw.get("env") or dict(ENV),
                                self.site, REV, ok_smoke, sleep=lambda s: None)
        self.assertIn(contains, str(ctx.exception))
        writes = [o for o in runner.ops() if o.split()[1].startswith(("put", "delete", "create"))]
        self.assertEqual(writes, [], "nothing may be written when a target check fails")

    def test_success_uploads_assets_then_html_then_manifest(self):
        log, runner, _ = self.publish()
        keys = [c[c.index("--key") + 1] for c in runner.calls if c[2] == "put-object"]
        html = [i for i, k in enumerate(keys) if k.endswith(".html")]
        assets = [i for i, k in enumerate(keys) if not k.endswith(".html") and k != "deploy-manifest.json"]
        self.assertLess(max(assets), min(html))
        self.assertEqual(keys[-2], "index.html")
        self.assertEqual(keys[-1], "deploy-manifest.json")
        for c in runner.calls:
            if c[2] == "put-object":
                self.assertIn("--checksum-sha256", c)
                self.assertIn("--expected-bucket-owner", c)
                self.assertEqual(c[c.index("--bucket") + 1], SITE_BUCKET)
        ops = runner.ops()
        self.assertLess(ops.index("cloudfront create-invalidation"), ops.index("s3api list-objects-v2"))

    def test_uploads_only_manifest_files(self):
        _, runner, _ = self.publish()
        keys = {c[c.index("--key") + 1] for c in runner.calls if c[2] == "put-object"}
        expected = {p.relative_to(self.site).as_posix() for p in self.site.rglob("*") if p.is_file()}
        self.assertEqual(keys, expected | {"deploy-manifest.json"})

    def test_prunes_only_keys_unused_by_current_and_previous_revision(self):
        r = site_bucket_responses()
        previous = {"schema": 1, "revision": "b" * 40, "files": {"assets/old.css": {}, "index.html": {}}}

        def get_object(cmd):
            Path(cmd[cmd.index("--output") - 1]).write_text(json.dumps(previous))
            return {}
        r["s3api get-object"] = get_object
        r["s3api list-objects-v2"] = {"Contents": [{"Key": k} for k in
                                                   ("index.html", "assets/old.css", "assets/older.css",
                                                    "deploy-manifest.json", "stray.txt")]}
        _, runner, _ = self.publish(r)
        deleted = sorted(c[c.index("--key") + 1] for c in runner.calls if c[2] == "delete-object")
        self.assertEqual(deleted, ["assets/older.css", "stray.txt"])

    def test_failed_smoke_test_never_deletes_and_reports_rollback(self):
        r = site_bucket_responses()
        r["s3api list-objects-v2"] = {"Contents": [{"Key": "stale.css"}]}
        runner = FakeRunner(r)
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(OUTPUTS), dict(ENV), self.site, REV, failing_smoke,
                                sleep=lambda s: None)
        self.assertIn("Nothing was deleted", str(ctx.exception))
        self.assertNotIn("s3api delete-object", runner.ops())

    def test_smoke_test_is_retried(self):
        attempts = []

        def flaky(m):
            attempts.append(1)
            if len(attempts) < 3:
                raise GuardError("not yet")
            return ["ok"]
        _, _, sleeps = self.publish(smoke=flaky)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(len(sleeps), 2)

    def test_failed_upload_stops_before_invalidation_and_pruning(self):
        r = site_bucket_responses()
        r["s3api put-object"] = AwsFail("InternalError")
        runner = FakeRunner(r)
        with self.assertRaises(GuardError):
            publish.run_publish(Aws(runner), dict(OUTPUTS), dict(ENV), self.site, REV, ok_smoke, sleep=lambda s: None)
        self.assertNotIn("cloudfront create-invalidation", runner.ops())
        self.assertNotIn("s3api delete-object", runner.ops())

    def test_dry_run_writes_nothing(self):
        log, runner, _ = self.publish(dry_run=True)
        self.assertTrue(any("Dry run" in x for x in log))
        self.assertFalse([o for o in runner.ops() if o.split()[1].startswith(("put", "delete", "create"))])

    def test_missing_configuration(self):
        env = dict(ENV)
        del env["AWS_ACCOUNT_ID"]
        self.assertRejectedBeforeWrites("AWS_ACCOUNT_ID", env=env)

    def test_wrong_account_credentials(self):
        r = site_bucket_responses()
        r["sts get-caller-identity"] = {"Account": "210987654321"}
        self.assertRejectedBeforeWrites("different AWS account", responses=r)

    def test_state_from_another_account(self):
        self.assertRejectedBeforeWrites("different AWS account", outputs={**OUTPUTS, "account_id": "210987654321"})

    def test_wrong_hostname(self):
        self.assertRejectedBeforeWrites("website_url", outputs={**OUTPUTS, "website_url": "https://evil.example"})

    def test_wrong_website_bucket(self):
        self.assertRejectedBeforeWrites("dedicated site bucket", outputs={**OUTPUTS, "website_bucket": "other-bucket"})

    def test_state_bucket_as_website_bucket(self):
        env = {**ENV, "TF_STATE_BUCKET": SITE_BUCKET}
        self.assertRejectedBeforeWrites("state bucket", env=env)

    def test_bucket_owned_by_another_account(self):
        r = site_bucket_responses()
        r["s3api head-bucket"] = AwsFail("403")
        self.assertRejectedBeforeWrites("owned by another account", responses=r)

    def test_unsafe_bucket_settings(self):
        cases = {
            "public access block": ("s3api get-public-access-block", {"PublicAccessBlockConfiguration": {"BlockPublicAcls": True}}),
            "BucketOwnerEnforced": ("s3api get-bucket-ownership-controls", {"OwnershipControls": {"Rules": []}}),
            "versioning": ("s3api get-bucket-versioning", {"Status": "Suspended"}),
            "tagged": ("s3api get-bucket-tagging", {"TagSet": []}),
        }
        for contains, (op, value) in cases.items():
            with self.subTest(contains):
                r = site_bucket_responses()
                r[op] = value
                self.assertRejectedBeforeWrites(contains, responses=r)

    def _dist(self, mutate):
        r = site_bucket_responses()
        d = distribution()
        mutate(d["Distribution"])
        r["cloudfront get-distribution"] = d
        return r

    def test_incorrect_distribution(self):
        cases = {
            "aliases": lambda d: d["DistributionConfig"]["Aliases"].update(Items=["other.bermanoc.net"]),
            "origin is not the site bucket": lambda d: d["DistributionConfig"]["Origins"]["Items"][0].update(
                DomainName="other.s3.us-west-2.amazonaws.com"),
            "Origin Access Control": lambda d: d["DistributionConfig"]["Origins"]["Items"][0].update(OriginAccessControlId=""),
            "redirect": lambda d: d["DistributionConfig"]["DefaultCacheBehavior"].update(ViewerProtocolPolicy="allow-all"),
            "GET/HEAD": lambda d: d["DistributionConfig"]["DefaultCacheBehavior"]["AllowedMethods"].update(
                Items=["GET", "HEAD", "POST"]),
            "ARN": lambda d: d.update(ARN="arn:aws:cloudfront::210987654321:distribution/E1ABCDEF234567"),
            "disabled": lambda d: d["DistributionConfig"].update(Enabled=False),
            "TLS": lambda d: d["DistributionConfig"]["ViewerCertificate"].update(MinimumProtocolVersion="TLSv1"),
        }
        for contains, mutate in cases.items():
            with self.subTest(contains):
                self.assertRejectedBeforeWrites(contains, responses=self._dist(mutate))

    def test_bucket_policy_not_scoped_to_distribution(self):
        r = site_bucket_responses()
        p = json.loads(r["s3api get-bucket-policy"]["Policy"])
        p["Statement"][0]["Condition"]["StringEquals"]["AWS:SourceArn"] = "arn:aws:cloudfront::123456789012:distribution/EOTHER"
        r["s3api get-bucket-policy"] = {"Policy": json.dumps(p)}
        self.assertRejectedBeforeWrites("scoped to this distribution", responses=r)

    def test_symlinked_or_unexpected_site_files_rejected_before_aws(self):
        cases = {".env": "hidden", "terraform.tfstate": "Unexpected file type", "notes.log": "Unexpected file type",
                 "assets/.DS_Store": "hidden"}
        for name, contains in cases.items():
            with self.subTest(name):
                path = self.site / name
                path.write_text("x")
                runner = FakeRunner(site_bucket_responses())
                with self.assertRaises(GuardError) as ctx:
                    publish.run_publish(Aws(runner), dict(OUTPUTS), dict(ENV), self.site, REV, ok_smoke)
                self.assertIn(contains, str(ctx.exception))
                self.assertEqual(runner.calls, [], "no AWS call before the content is validated")
                path.unlink()

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unsupported")
    def test_symlink_rejected(self):
        target = Path(self.tmp) / "outside.txt"
        target.write_text("secret")
        try:
            os.symlink(target, self.site / "link.txt")
        except OSError:
            self.skipTest("cannot create symlinks here")
        runner = FakeRunner(site_bucket_responses())
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(OUTPUTS), dict(ENV), self.site, REV, ok_smoke)
        self.assertIn("Symlink", str(ctx.exception))
        self.assertEqual(runner.calls, [])

    def test_revision_must_be_a_full_git_sha(self):
        with self.assertRaises(GuardError):
            publish.run_publish(Aws(FakeRunner(site_bucket_responses())), dict(OUTPUTS), dict(ENV), self.site,
                                "main", ok_smoke)


if __name__ == "__main__":
    unittest.main()
