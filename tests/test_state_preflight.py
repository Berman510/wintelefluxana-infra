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
        self.assertRejected(self._policy(mutate), contains="outside account")

    def test_cross_account_and_service_allows_rejected(self):
        for principal in ({"AWS": "arn:aws:iam::210987654321:root"}, {"AWS": "210987654321"},
                          {"Service": "cloudfront.amazonaws.com"}, {"Federated": "accounts.google.com"}):
            with self.subTest(principal):
                def mutate(p, principal=principal):
                    p["Statement"].append({"Effect": "Allow", "Principal": principal, "Action": "s3:GetObject",
                                           "Resource": f"arn:aws:s3:::{STATE_BUCKET}/*"})
                self.assertRejected(self._policy(mutate), contains="outside account")

    def test_same_account_allow_is_accepted(self):
        def mutate(p):
            p["Statement"].append({"Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:role/admin"},
                                   "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{STATE_BUCKET}/*"})
        run(self._policy(mutate))

    def test_object_deny_on_bucket_arn_only_is_not_protection(self):
        def mutate(p):
            p["Statement"][1]["Resource"] = f"arn:aws:s3:::{STATE_BUCKET}"
        self.assertRejected(self._policy(mutate), contains=f"s3:DeleteObjectVersion on arn:aws:s3:::{STATE_BUCKET}/*")

    def test_bucket_denies_on_object_arn_only_are_not_protection(self):
        def mutate(p):
            p["Statement"][1]["Resource"] = f"arn:aws:s3:::{STATE_BUCKET}/*"
        self.assertRejected(self._policy(mutate), contains=f"s3:DeleteBucket on arn:aws:s3:::{STATE_BUCKET}")

    def test_split_statements_with_correct_scopes_pass(self):
        def mutate(p):
            p["Statement"][1] = {"Effect": "Deny", "Principal": "*",
                                 "Action": ["s3:DeleteBucket", "s3:PutBucketVersioning", "s3:PutLifecycleConfiguration"],
                                 "Resource": f"arn:aws:s3:::{STATE_BUCKET}"}
            p["Statement"].append({"Effect": "Deny", "Principal": "*", "Action": "s3:DeleteObjectVersion",
                                   "Resource": f"arn:aws:s3:::{STATE_BUCKET}/*"})
        run(self._policy(mutate))

    def test_wildcard_action_denies_count(self):
        def mutate(p):
            p["Statement"][1]["Action"] = ["s3:Delete*", "s3:Put*"]
        run(self._policy(mutate))

    def test_conditional_deletion_deny_is_not_protection(self):
        def mutate(p):
            p["Statement"][1]["Condition"] = {"StringNotEquals": {"aws:PrincipalAccount": ACCOUNT}}
        self.assertRejected(self._policy(mutate), contains="state deletion")

    def test_deny_for_a_single_principal_is_not_protection(self):
        def mutate(p):
            p["Statement"][1]["Principal"] = {"AWS": f"arn:aws:iam::{ACCOUNT}:role/wtfa-site-github-deploy"}
        self.assertRejected(self._policy(mutate), contains="state deletion")

    def test_not_principal_rejected(self):
        def mutate(p):
            st = p["Statement"][1]
            del st["Principal"]
            st["NotPrincipal"] = {"AWS": f"arn:aws:iam::{ACCOUNT}:root"}
        self.assertRejected(self._policy(mutate), contains="NotPrincipal")


if __name__ == "__main__":
    unittest.main()
