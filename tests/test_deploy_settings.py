import unittest

from helpers import ACCOUNT, REGION, STATE_BUCKET, ZONE_ID

import check_deploy_settings
from wtfa_common import GuardError

GOOD = {"OPERATION": "plan", "AWS_ACCOUNT_ID": ACCOUNT, "AWS_REGION": REGION, "TF_STATE_BUCKET": STATE_BUCKET,
        "TF_STATE_REGION": REGION, "ROUTE53_ZONE_ID": ZONE_ID,
        "ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/wtfa-site-github-plan"}


class DeploySettingsTests(unittest.TestCase):
    def test_valid(self):
        for op in ("plan", "publish", "apply"):
            check_deploy_settings.check({**GOOD, "OPERATION": op})

    def test_each_missing_setting_fails_closed(self):
        for key in GOOD:
            with self.subTest(key):
                env = dict(GOOD)
                env[key] = ""
                with self.assertRaises(GuardError):
                    check_deploy_settings.check(env)

    def test_invalid_values(self):
        cases = {
            "OPERATION": "destroy",
            "AWS_ACCOUNT_ID": "12345",
            "AWS_REGION": "us-west",
            "TF_STATE_BUCKET": "shared-terraform-state",
            "ROUTE53_ZONE_ID": "/hostedzone/Z0123456789ABC",
            "ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/AdministratorRole",
        }
        for key, bad in cases.items():
            with self.subTest(key):
                with self.assertRaises(GuardError):
                    check_deploy_settings.check({**GOOD, key: bad})

    def test_role_in_another_account_rejected(self):
        with self.assertRaises(GuardError):
            check_deploy_settings.check({**GOOD, "ROLE_ARN": "arn:aws:iam::210987654321:role/wtfa-site-github-plan"})


if __name__ == "__main__":
    unittest.main()
