import json
import unittest

from helpers import ACCOUNT, ENV, STATE_BUCKET, AwsFail, FakeRunner, state_bucket_responses

import state_preflight
from wtfa_common import Aws, GuardError


def run(responses=None, env=None):
    runner = FakeRunner(responses or state_bucket_responses())
    return state_preflight.check_state_bucket(Aws(runner), env or dict(ENV)), runner


class StatePreflightTests(unittest.TestCase):
    def assertRejected(self, responses=None, env=None, contains=""):
        with self.assertRaises(GuardError) as ctx:
            run(responses, env)
        self.assertIn(contains, str(ctx.exception))

    def test_healthy_bucket_passes_and_always_checks_owner(self):
        _, runner = run()
        for call in runner.calls:
            if call[1] == "s3api":
                self.assertIn("--expected-bucket-owner", call)
                self.assertIn(ACCOUNT, call)
        self.assertFalse([c for c in runner.ops() if c.split()[1].startswith(("put", "delete", "create"))],
                         "preflight must be read-only")

    def test_missing_settings(self):
        env = dict(ENV)
        del env["TF_STATE_BUCKET"]
        self.assertRejected(env=env, contains="TF_STATE_BUCKET")

    def test_wrong_bucket_name(self):
        self.assertRejected(env={**ENV, "TF_STATE_BUCKET": "some-shared-bucket"}, contains="dedicated state bucket")

    def test_wrong_account_credentials(self):
        r = state_bucket_responses()
        r["sts get-caller-identity"] = {"Account": "210987654321"}
        self.assertRejected(r, contains="different AWS account")

    def test_bucket_owned_elsewhere_or_missing(self):
        r = state_bucket_responses()
        r["s3api head-bucket"] = AwsFail("403")
        self.assertRejected(r, contains="not owned")

    def test_wrong_region(self):
        r = state_bucket_responses()
        r["s3api get-bucket-location"] = {"LocationConstraint": "eu-west-1"}
        self.assertRejected(r, contains="TF_STATE_REGION")

    def test_versioning_suspended(self):
        r = state_bucket_responses()
        r["s3api get-bucket-versioning"] = {"Status": "Suspended"}
        self.assertRejected(r, contains="versioning")

    def test_no_encryption(self):
        r = state_bucket_responses()
        r["s3api get-bucket-encryption"] = {"ServerSideEncryptionConfiguration": {"Rules": []}}
        self.assertRejected(r, contains="encryption")

    def test_public_access_block_partial(self):
        r = state_bucket_responses()
        r["s3api get-public-access-block"]["PublicAccessBlockConfiguration"]["RestrictPublicBuckets"] = False
        self.assertRejected(r, contains="public access block")

    def test_acls_enabled(self):
        r = state_bucket_responses()
        r["s3api get-bucket-ownership-controls"] = {"OwnershipControls": {"Rules": [{"ObjectOwnership": "ObjectWriter"}]}}
        self.assertRejected(r, contains="BucketOwnerEnforced")

    def _policy(self, mutate):
        r = state_bucket_responses()
        p = json.loads(r["s3api get-bucket-policy"]["Policy"])
        mutate(p)
        r["s3api get-bucket-policy"] = {"Policy": json.dumps(p)}
        return r

    def test_missing_tls_only_statement(self):
        self.assertRejected(self._policy(lambda p: p["Statement"].pop(0)), contains="non-TLS")

    def test_missing_deletion_protection(self):
        self.assertRejected(self._policy(lambda p: p["Statement"].pop(1)), contains="state deletion")

    def test_partial_deletion_protection(self):
        def mutate(p):
            p["Statement"][1]["Action"] = ["s3:DeleteBucket"]
        self.assertRejected(self._policy(mutate), contains="DeleteObjectVersion")

    def test_public_allow_statement(self):
        def mutate(p):
            p["Statement"].append({"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                                   "Resource": f"arn:aws:s3:::{STATE_BUCKET}/*"})
        self.assertRejected(self._policy(mutate), contains="public principal")


if __name__ == "__main__":
    unittest.main()
