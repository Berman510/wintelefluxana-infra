import contextlib
import io
import json
import re
import unittest

from helpers import ACCOUNT, ROOT, AwsFail, FakeRunner

import inventory_aws

HOST = "wtfa.bermanoc.net"
SITE = f"wtfa-site-{ACCOUNT}-us-west-2"
STATE = f"wtfa-tfstate-{ACCOUNT}-us-west-2"


def responses():
    tags = {"TagSet": [{"Key": "Project", "Value": "wtfa-site"}]}
    return {
        "sts get-caller-identity": {"Account": ACCOUNT},
        "s3api list-buckets": {"Buckets": [{"Name": SITE}, {"Name": STATE}, {"Name": "family-photos"},
                                           {"Name": "wtfa-site-999999999999-us-west-2"}]},
        "s3api get-bucket-tagging": lambda cmd: tags if cmd[cmd.index("--bucket") + 1] != "wtfa-site-999999999999-us-west-2" else AwsFail("NoSuchTagSet"),
        "s3api list-object-versions": {"v": 12, "d": 2},
        "s3api list-multipart-uploads": 0,
        "cloudfront list-distributions": {"DistributionList": {"Items": [
            {"Id": "EWTFA", "Aliases": {"Items": [HOST]}, "Comment": "WTFA project website", "Enabled": True,
             "Status": "Deployed", "Origins": {"Items": [{"DomainName": f"{SITE}.s3.us-west-2.amazonaws.com"}]}},
            {"Id": "EOTHER", "Aliases": {"Items": ["shop.bermanoc.net"]}, "Comment": "", "Origins": {"Items": []}}]}},
        "cloudfront list-origin-access-controls": {"OriginAccessControlList": {"Items": [
            {"Id": "OAC1", "Name": f"wtfa-site-{ACCOUNT}"}, {"Id": "OAC2", "Name": "other"}]}},
        "cloudfront list-cache-policies": {"CachePolicyList": {"Items": [
            {"CachePolicy": {"Id": "CP1", "CachePolicyConfig": {"Name": f"wtfa-site-{ACCOUNT}"}}}]}},
        "cloudfront list-response-headers-policies": {"ResponseHeadersPolicyList": {"Items": []}},
        "acm list-certificates": {"CertificateSummaryList": [
            {"DomainName": HOST, "CertificateArn": "arn:aws:acm:us-east-1:%s:certificate/a" % ACCOUNT},
            {"DomainName": "shop.bermanoc.net", "CertificateArn": "arn:aws:acm:us-east-1:%s:certificate/b" % ACCOUNT}]},
        "acm describe-certificate": {"Certificate": {"SubjectAlternativeNames": [HOST], "InUseBy": ["dist"],
                                                     "Status": "ISSUED"}},
        "route53 list-hosted-zones-by-name": {"HostedZones": [{"Id": "/hostedzone/ZPARENT", "Name": "bermanoc.net.",
                                                               "Config": {"PrivateZone": False}}]},
        "route53 list-resource-record-sets": {"ResourceRecordSets": [
            {"Name": "bermanoc.net.", "Type": "MX", "ResourceRecords": [{"Value": "10 mx"}]},
            {"Name": f"{HOST}.", "Type": "A", "AliasTarget": {"DNSName": "d1.cloudfront.net."}},
            {"Name": f"_abc.{HOST}.", "Type": "CNAME", "ResourceRecords": [{"Value": "_x.acm-validations.aws."}]},
            {"Name": f"{HOST}.", "Type": "TXT", "ResourceRecords": [{"Value": "\"hand-made\""}]}]},
        "iam list-roles": {"Roles": [
            {"RoleName": "wtfa-site-github-deploy", "Arn": "arn:aws:iam::%s:role/wtfa-site-github-deploy" % ACCOUNT,
             "AssumeRolePolicyDocument": {"Statement": [{"Principal": {"Federated": "x/token.actions.githubusercontent.com"},
                                                         "Condition": {"sub": "repo:o@1/wintelefluxana-infra@2"}}]}},
            {"RoleName": "other-ci", "Arn": "arn:aws:iam::%s:role/other-ci" % ACCOUNT,
             "AssumeRolePolicyDocument": {"Statement": [{"Principal": {"Federated": "x/token.actions.githubusercontent.com"}}]}}]},
        "iam list-role-policies": {"PolicyNames": ["wtfa-site-deploy"]},
        "iam list-attached-role-policies": {"AttachedPolicies": []},
        "iam list-users": {"Users": []},
        "iam list-open-id-connect-providers": {"OpenIDConnectProviderList": [
            {"Arn": "arn:aws:iam::%s:oidc-provider/token.actions.githubusercontent.com" % ACCOUNT}]},
        "budgets describe-budgets": {"Budgets": [{"BudgetName": "wtfa-site-monthly"}, {"BudgetName": "household"}]},
        "logs describe-log-groups": {"logGroups": []},
        "cloudwatch describe-alarms": {"MetricAlarms": []},
        "cloudformation list-stacks": {"StackSummaries": []},
        "resourcegroupstaggingapi get-resources": {"ResourceTagMappingList": [
            {"ResourceARN": "arn:aws:sns:us-west-2:%s:wtfa-alerts" % ACCOUNT}]},
    }


def run(argv, r=None):
    runner = FakeRunner(r or responses())
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = inventory_aws.main(argv, aws=inventory_aws.ReadOnlyAws(runner))
    return code, out.getvalue(), runner


class InventoryTests(unittest.TestCase):
    def report(self):
        code, out, runner = run(["--account", ACCOUNT])
        self.assertEqual(code, 0)
        return json.loads(out), runner

    def test_only_read_only_operations_are_called(self):
        _, runner = self.report()
        for call in runner.calls:
            self.assertTrue(call[2].startswith(("get-", "list-", "describe-", "head-")), call[:3])

    def test_read_only_wrapper_refuses_mutations(self):
        aws = inventory_aws.ReadOnlyAws(FakeRunner({}))
        for op in ("delete-bucket", "put-bucket-policy", "create-invalidation", "update-distribution",
                   "change-resource-record-sets", "delete-role", "tag-resource"):
            with self.assertRaises(PermissionError):
                aws.json("s3api", op)

    def test_source_contains_no_mutating_aws_operations(self):
        source = (ROOT / "scripts" / "inventory_aws.py").read_text(encoding="utf-8")
        ops = re.findall(r'"([a-z0-9]+(?:-[a-z0-9]+)+)"', source)
        mutating = [o for o in ops if o.split("-")[0] in
                    ("create", "delete", "put", "update", "modify", "remove", "attach", "detach", "tag", "untag",
                     "change", "abort", "terminate", "disable", "enable")]
        self.assertEqual(mutating, [])

    def test_account_mismatch_refuses(self):
        r = responses()
        r["sts get-caller-identity"] = {"Account": "210987654321"}
        code, out, runner = run(["--account", ACCOUNT], r)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(len(runner.calls), 1)

    def test_root_user_refused(self):
        r = responses()
        r["sts get-caller-identity"] = {"Account": ACCOUNT, "Arn": f"arn:aws:iam::{ACCOUNT}:root"}
        code, out, runner = run(["--account", ACCOUNT], r)
        self.assertEqual((code, out, len(runner.calls)), (2, "", 1))

    def test_bad_account_argument(self):
        code, _, runner = run(["--account", "abc"])
        self.assertEqual(code, 2)
        self.assertEqual(runner.calls, [])

    def test_classification_and_evidence(self):
        report, _ = self.report()
        by = {(r["type"], r["id"]): r for r in report["resources"]}
        self.assertEqual(by[("s3-bucket", SITE)]["ownership"], "confirmed")
        self.assertEqual(by[("s3-bucket", STATE)]["managed_by"], "bootstrap-state.sh (outside Terraform)")
        self.assertEqual(by[("s3-bucket", SITE)]["object_versions"], 12)
        self.assertEqual(by[("s3-bucket", "wtfa-site-999999999999-us-west-2")]["ownership"], "uncertain")
        self.assertNotIn(("s3-bucket", "family-photos"), by)
        self.assertEqual(by[("cloudfront-distribution", "EWTFA")]["ownership"], "confirmed")
        self.assertIn(("cloudfront-origin-access-control", "OAC1"), by)
        self.assertNotIn(("cloudfront-origin-access-control", "OAC2"), by)
        self.assertEqual(by[("acm-certificate", "arn:aws:acm:us-east-1:%s:certificate/a" % ACCOUNT)]["ownership"], "confirmed")
        records = {k[1]: v for k, v in by.items() if k[0] == "route53-record"}
        self.assertEqual(records[f"ZPARENT/{HOST}./A"]["ownership"], "confirmed")
        self.assertEqual(records[f"ZPARENT/_abc.{HOST}./CNAME"]["ownership"], "confirmed")
        self.assertEqual(records[f"ZPARENT/{HOST}./TXT"]["ownership"], "uncertain")
        self.assertFalse(any("MX" in k for k in records))
        self.assertIn(("budget", "wtfa-site-monthly"), by)
        self.assertNotIn(("budget", "household"), by)
        self.assertEqual(by[("tagged-resource", "arn:aws:sns:us-west-2:%s:wtfa-alerts" % ACCOUNT)]["ownership"], "uncertain")

    def test_shared_resources_are_preserved_not_listed(self):
        report, _ = self.report()
        kept = {(p["type"], p["id"]) for p in report["preserve"]}
        self.assertIn(("cloudfront-distribution", "EOTHER"), kept)
        self.assertIn(("route53-hosted-zone", "ZPARENT"), kept)
        # The OIDC provider is also trusted by another role, so it must be preserved.
        self.assertTrue(any(t == "iam-oidc-provider" for t, _ in kept))
        self.assertFalse(any(r["type"] == "iam-oidc-provider" for r in report["resources"]))

    def test_oidc_provider_reported_as_uncertain_when_only_project_roles_trust_it(self):
        r = responses()
        r["iam list-roles"]["Roles"] = r["iam list-roles"]["Roles"][:1]
        code, out, _ = run(["--account", ACCOUNT], r)
        report = json.loads(out)
        oidc = [x for x in report["resources"] if x["type"] == "iam-oidc-provider"]
        self.assertEqual(len(oidc), 1)
        self.assertEqual(oidc[0]["ownership"], "uncertain")

    def test_section_errors_are_reported_not_fatal(self):
        r = responses()
        r["budgets describe-budgets"] = AwsFail("AccessDeniedException")
        code, out, _ = run(["--account", ACCOUNT], r)
        self.assertEqual(code, 0)
        self.assertTrue(any(e.startswith("budgets:") for e in json.loads(out)["errors"]))

    def test_output_has_no_secret_like_values(self):
        _, out, _ = run(["--account", ACCOUNT])
        self.assertNotRegex(out, r"AKIA[0-9A-Z]{16}|SecretAccessKey|SessionToken")


if __name__ == "__main__":
    unittest.main()
