import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import (ACCOUNT, DIST_ID, ENV, ROOT, SITE_BUCKET, STATE_BUCKET, AwsFail, FakeRunner, deep,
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

    def publish(self, responses=None, env=None, smoke=ok_smoke, dry_run=False):
        runner = FakeRunner(responses or site_bucket_responses())
        sleeps = []
        log = publish.run_publish(Aws(runner), env or dict(ENV), self.site, REV, smoke,
                                  sleep=sleeps.append, dry_run=dry_run)
        return log, runner, sleeps

    def assertRejectedBeforeWrites(self, contains, **kw):
        runner_holder = {}
        responses = kw.pop("responses", None) or site_bucket_responses()
        runner = FakeRunner(responses)
        runner_holder["r"] = runner
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), kw.get("env") or dict(ENV),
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

    def _with_previous(self, files=("index.html", "assets/site.css", "assets/old.css")):
        r = site_bucket_responses()
        previous = {"schema": 1, "revision": "b" * 40, "files": {k: {} for k in files}}

        def get_object(cmd):
            Path(cmd[cmd.index("--output") - 1]).write_text(json.dumps(previous))
            return {}
        r["s3api get-object"] = get_object
        r["s3api list-objects-v2"] = {"Contents": [{"Key": "stale.css"}]}
        return r

    def test_first_publish_smoke_failure_deletes_nothing(self):
        runner = FakeRunner(site_bucket_responses())
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, failing_smoke, sleep=lambda s: None)
        self.assertIn("no previous revision", str(ctx.exception))
        self.assertNotIn("s3api delete-object", runner.ops())
        self.assertNotIn("s3api copy-object", runner.ops())

    def test_restore_point_is_recorded_before_any_upload(self):
        _, runner, _ = self.publish(self._with_previous())
        ops = runner.ops()
        self.assertLess(max(i for i, o in enumerate(ops) if o == "s3api head-object"), ops.index("s3api put-object"))
        heads = sorted(c[c.index("--key") + 1] for c in runner.calls if c[2] == "head-object")
        # only keys this publish overwrites, plus the manifest (assets/old.css is not overwritten)
        self.assertEqual(heads, ["assets/site.css", "deploy-manifest.json", "index.html"])

    def test_failed_smoke_test_restores_and_verifies_previous_revision(self):
        checked = []

        def smoke(m):
            checked.append(m["revision"])
            if m["revision"] == REV:
                raise GuardError("hash mismatch")
            return ["previous ok"]
        runner = FakeRunner(self._with_previous())
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, smoke, sleep=lambda s: None)
        msg = str(ctx.exception)
        self.assertIn("Restored and verified previous revision " + "b" * 40, msg)
        self.assertIn("Nothing was pruned", msg)
        copies = {c[c.index("--key") + 1]: c[c.index("--copy-source") + 1] for c in runner.calls if c[2] == "copy-object"}
        self.assertEqual(set(copies), {"index.html", "assets/site.css", "deploy-manifest.json"})
        for key, source in copies.items():
            self.assertTrue(source.endswith(f"?versionId=v-{key}"), source)
        deleted = {c[c.index("--key") + 1] for c in runner.calls if c[2] == "delete-object"}
        uploaded = {c[c.index("--key") + 1] for c in runner.calls if c[2] == "put-object"}
        self.assertEqual(deleted, uploaded - {"index.html", "assets/site.css", "deploy-manifest.json"})
        self.assertNotIn("stale.css", deleted)
        self.assertNotIn("s3api delete-object-version", runner.ops())
        self.assertEqual(runner.ops().count("cloudfront create-invalidation"), 2)
        self.assertEqual(checked[-1], "b" * 40)

    def test_restore_that_does_not_verify_is_reported(self):
        runner = FakeRunner(self._with_previous())
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, failing_smoke, sleep=lambda s: None)
        self.assertIn("did not verify", str(ctx.exception))
        self.assertIn("docs/operations.md#content-rollback", str(ctx.exception))

    def test_restore_copy_failure_is_reported(self):
        r = self._with_previous()
        r["s3api copy-object"] = AwsFail("AccessDenied")
        runner = FakeRunner(r)
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, failing_smoke, sleep=lambda s: None)
        self.assertIn("Automatic restore failed", str(ctx.exception))

    def test_unversioned_object_cannot_be_a_restore_point(self):
        r = self._with_previous()
        r["s3api head-object"] = {"VersionId": "null"}
        runner = FakeRunner(r)
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, ok_smoke, sleep=lambda s: None)
        self.assertIn("no version ID", str(ctx.exception))
        self.assertNotIn("s3api put-object", runner.ops())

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
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, ok_smoke, sleep=lambda s: None)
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

    def test_never_uses_terraform_state(self):
        _, runner, _ = self.publish()
        for call in runner.calls:
            self.assertNotIn(STATE_BUCKET, " ".join(call))

    def test_distribution_found_by_alias(self):
        _, runner, _ = self.publish()
        gets = [c for c in runner.calls if c[2] == "get-distribution"]
        self.assertEqual(gets[0][gets[0].index("--id") + 1], DIST_ID)

    def test_no_distribution_with_the_alias(self):
        r = site_bucket_responses()
        r["cloudfront list-distributions"] = {"DistributionList": {"Items": []}}
        self.assertRejectedBeforeWrites("found 0", responses=r)

    def test_ambiguous_distribution_alias(self):
        r = site_bucket_responses()
        items = r["cloudfront list-distributions"]["DistributionList"]["Items"]
        items.append({"Id": "ESECOND000000", "Aliases": {"Items": ["wtfa.bermanoc.net"]}})
        self.assertRejectedBeforeWrites("found 2", responses=r)

    def test_explicit_distribution_id_is_still_verified(self):
        r = site_bucket_responses()
        r["cloudfront get-distribution"] = distribution()   # ARN names DIST_ID, not the requested ID
        self.assertRejectedBeforeWrites("ARN", responses=r, env={**ENV, "SITE_DISTRIBUTION_ID": "EOTHERDIST0000"})

    def test_malformed_explicit_distribution_id(self):
        self.assertRejectedBeforeWrites("malformed", env={**ENV, "SITE_DISTRIBUTION_ID": "x; rm -rf"})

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

    def test_aliases_with_and_without_the_redirect_name(self):
        # Publishing must work before and after the redirect name is added to the distribution.
        for items in (["wtfa.bermanoc.net"], ["ltfa.bermanoc.net", "wtfa.bermanoc.net"]):
            with self.subTest(items=items):
                r = self._dist(lambda d: d["DistributionConfig"]["Aliases"].update(Items=items))
                publish.verify_targets(Aws(FakeRunner(r)), dict(ENV))
        for items in (["ltfa.bermanoc.net"], ["wtfa.bermanoc.net", "shop.bermanoc.net"]):
            with self.subTest(items=items):
                r = self._dist(lambda d: d["DistributionConfig"]["Aliases"].update(Items=items))
                with self.assertRaisesRegex(GuardError, "aliases"):
                    publish.verify_targets(Aws(FakeRunner(r)), {**ENV, "SITE_DISTRIBUTION_ID": DIST_ID})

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
                    publish.run_publish(Aws(runner), dict(ENV), self.site, REV, ok_smoke)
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
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, ok_smoke)
        self.assertIn("Symlink", str(ctx.exception))
        self.assertEqual(runner.calls, [])

    def test_private_content_is_refused_before_any_aws_call(self):
        cases = {
            "404.html": ("</body>", "<p>" + "AK" + "IA" + "ABCDEFGHIJKLMNOP" + "</p></body>", "AWS access key ID"),
            "robots.txt": ("Allow: /", "Allow: /\n# 192.168.1.20", "private or loopback IPv4 address"),
        }
        for name, (old, new, rule) in cases.items():
            with self.subTest(name):
                path = self.site / name
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace(old, new, 1), encoding="utf-8")
                runner = FakeRunner(site_bucket_responses())
                with self.assertRaises(GuardError) as ctx:
                    publish.run_publish(Aws(runner), dict(ENV), self.site, REV, ok_smoke)
                self.assertIn(rule, str(ctx.exception))
                self.assertEqual(runner.calls, [], "no AWS call when the content check fails")
                path.write_text(original, encoding="utf-8")

    def test_unreviewed_image_is_refused_before_any_aws_call(self):
        img = self.site / "assets" / "img" / "gpu-row.webp"
        img.write_bytes(img.read_bytes() + b"\x00")
        runner = FakeRunner(site_bucket_responses())
        with self.assertRaises(GuardError) as ctx:
            publish.run_publish(Aws(runner), dict(ENV), self.site, REV, ok_smoke)
        self.assertIn("has not been reviewed", str(ctx.exception))
        self.assertEqual(runner.calls, [])

    def test_revision_must_be_a_full_git_sha(self):
        with self.assertRaises(GuardError):
            publish.run_publish(Aws(FakeRunner(site_bucket_responses())), dict(ENV), self.site,
                                "main", ok_smoke)


if __name__ == "__main__":
    unittest.main()
