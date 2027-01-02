import contextlib
import io
import json
import re
import unittest

from helpers import ACCOUNT, REDIRECT_HOST, ROOT, AwsFail, FakeRunner

import inventory_aws

HOST = "wtfa.bermanoc.net"
PROVIDER = f"arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
SUB_PREFIX = "repo:Berman510@103206092/wintelefluxana-infra@1490854678"


def statement(sub=None, federated=PROVIDER, action="sts:AssumeRoleWithWebIdentity", effect="Allow", op="StringEquals"):
    st = {"Effect": effect, "Principal": {"Federated": federated}, "Action": action}
    cond = {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com"}
    if sub is not None:
        cond["token.actions.githubusercontent.com:sub"] = sub
    st["Condition"] = {op: cond}
    return st


def trust(sub=None, **kw):
    return {"Version": "2012-10-17", "Statement": [statement(sub, **kw)]}
SITE = f"wtfa-site-{ACCOUNT}-us-west-2"
STATE = f"wtfa-tfstate-{ACCOUNT}-us-west-2"
FUNCTION = f"arn:aws:cloudfront::{ACCOUNT}:function/wtfa-site-{ACCOUNT}"


def responses():
    tags = {"TagSet": [{"Key": "Project", "Value": "wtfa-site"}]}
    return {
        "sts get-caller-identity": {"Account": ACCOUNT, "Arn": f"arn:aws:iam::{ACCOUNT}:user/admin"},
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
        "cloudfront list-functions": {"FunctionList": {"Items": [
            {"Name": f"wtfa-site-{ACCOUNT}", "FunctionMetadata": {"FunctionARN": FUNCTION, "Stage": stage}}
            for stage in ("DEVELOPMENT", "LIVE")] + [
            {"Name": "other", "FunctionMetadata": {"FunctionARN": FUNCTION + "-other", "Stage": "LIVE"}}]}},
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
            {"Name": f"{HOST}.", "Type": "TXT", "ResourceRecords": [{"Value": "\"hand-made\""}]},
            {"Name": f"{REDIRECT_HOST}.", "Type": "AAAA", "AliasTarget": {"DNSName": "d1.cloudfront.net."}}]},
        "iam list-roles": {"Roles": [
            {"RoleName": "wtfa-site-github-deploy", "Arn": "arn:aws:iam::%s:role/wtfa-site-github-deploy" % ACCOUNT,
             "AssumeRolePolicyDocument": trust(f"{SUB_PREFIX}:environment:production")},
            {"RoleName": "other-ci", "Arn": "arn:aws:iam::%s:role/other-ci" % ACCOUNT,
             "AssumeRolePolicyDocument": trust("repo:someone@5/other-repo@6:environment:production")}]},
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
        self.assertEqual(records[f"ZPARENT/{REDIRECT_HOST}./AAAA"]["ownership"], "confirmed")
        self.assertEqual([r["id"] for r in report["resources"] if r["type"] == "cloudfront-function"], [FUNCTION])
        self.assertIn(("budget", "wtfa-site-monthly"), by)
        self.assertNotIn(("budget", "household"), by)
        self.assertEqual(by[("tagged-resource", "arn:aws:sns:us-west-2:%s:wtfa-alerts" % ACCOUNT)]["ownership"], "uncertain")

    def test_certificate_with_the_redirect_name_is_still_the_projects(self):
        r = responses()
        cert = "arn:aws:acm:us-east-1:%s:certificate/a" % ACCOUNT
        for names, ownership in (([HOST, REDIRECT_HOST], "confirmed"), ([HOST, "shop.bermanoc.net"], "uncertain")):
            r["acm describe-certificate"] = {"Certificate": {"SubjectAlternativeNames": names, "Status": "ISSUED"}}
            code, out, _ = run(["--account", ACCOUNT], r)
            by = {x["id"]: x for x in json.loads(out)["resources"]}
            self.assertEqual(by[cert]["ownership"], ownership, names)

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


class TrustPolicyTests(unittest.TestCase):
    """Structural trust reading (CodeQL py/incomplete-url-substring-sanitization, alert #1)."""

    def read(self, doc):
        return inventory_aws.github_trust(doc, PROVIDER)

    def classify(self, name, doc, prefix=SUB_PREFIX):
        return inventory_aws.classify_role(name, self.read(doc), prefix)

    def test_exact_provider_and_immutable_subject_is_confirmed(self):
        for env in ("production-plan", "production", "production-publish", "site-stats"):
            own, ev = self.classify("wtfa-site-github-x", trust(f"{SUB_PREFIX}:environment:{env}"))
            self.assertEqual(own, "confirmed", env)
            self.assertTrue(any("immutable" in e for e in ev))

    def test_statistics_role_trust_as_rendered(self):
        rendered = (ROOT / "iam" / "trust-policy.json.tmpl").read_text(encoding="utf-8")
        import string
        doc = json.loads(string.Template(rendered).substitute(
            ACCOUNT_ID=ACCOUNT, GITHUB_SUB_PREFIX=SUB_PREFIX, ENVIRONMENT="site-stats"))
        self.assertEqual(self.classify("wtfa-site-github-stats", doc)[0], "confirmed")

    def test_name_alone_is_never_ownership(self):
        own, ev = self.classify("wtfa-site-github-x", {"Version": "2012-10-17", "Statement": []})
        self.assertEqual(own, "uncertain")
        own, ev = self.classify("wtfa-site-anything", trust("repo:someone@5/other@6:environment:production"))
        self.assertEqual(own, "uncertain")
        self.assertIn("trust does not name this repository's environments", ev)

    def test_project_trust_without_project_name_is_likely_not_confirmed(self):
        self.assertEqual(self.classify("ci-role", trust(f"{SUB_PREFIX}:environment:production"))[0], "likely")

    def test_mutable_subject_or_missing_prefix_is_at_most_likely(self):
        self.assertEqual(self.classify("wtfa-site-x", trust("repo:Berman510/wintelefluxana-infra:environment:production"))[0], "likely")
        self.assertEqual(self.classify("wtfa-site-x", trust(f"{SUB_PREFIX}:environment:production"), prefix=None)[0], "likely")

    def test_wrong_ids_or_unknown_environment_or_branch_do_not_match(self):
        for sub in ("repo:Berman510@999/wintelefluxana-infra@1490854678:environment:production",
                    f"{SUB_PREFIX}:environment:staging", f"{SUB_PREFIX}:ref:refs/heads/master",
                    "repo:Berman510@103206092/wintelefluxana-infra-fork@1:environment:production"):
            own, _ = self.classify("wtfa-site-x", trust(sub))
            self.assertNotEqual(own, "confirmed", sub)

    def test_lookalike_providers_are_not_this_provider(self):
        for fed in (f"arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com.evil.example",
                    f"arn:aws:iam::{ACCOUNT}:oidc-provider/evil.example/token.actions.githubusercontent.com",
                    "arn:aws:iam::999999999999:oidc-provider/token.actions.githubusercontent.com",
                    f"arn:aws-cn:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com",
                    "x/token.actions.githubusercontent.com"):
            t = self.read(trust(f"{SUB_PREFIX}:environment:production", federated=fed))
            self.assertFalse(t["uses_provider"], fed)
            self.assertEqual(t["subjects"], [])

    def test_hostname_in_unrelated_fields_establishes_nothing(self):
        doc = {"Statement": [{"Sid": "tokenactionsgithubusercontentcom", "Effect": "Allow",
                              "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole",
                              "Condition": {"StringEquals": {"aws:SourceArn": "token.actions.githubusercontent.com",
                                                             "token.actions.githubusercontent.com:sub":
                                                                 f"{SUB_PREFIX}:environment:production"}}}]}
        t = self.read(doc)
        self.assertFalse(t["uses_provider"])
        self.assertIsNone(self.classify("ec2-role", doc)[0])

    def test_multiple_statements_principals_and_scalar_or_list_forms(self):
        doc = {"Statement": [
            statement(f"{SUB_PREFIX}:environment:production", federated=["arn:aws:iam::1:saml-provider/x", PROVIDER],
                      action=["sts:TagSession", "sts:AssumeRoleWithWebIdentity"]),
            {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
        self.assertEqual(self.classify("wtfa-site-x", doc)[0], "confirmed")
        single = {"Statement": statement(f"{SUB_PREFIX}:environment:production")}  # Statement as an object
        self.assertEqual(self.classify("wtfa-site-x", single)[0], "confirmed")
        listed = trust([f"{SUB_PREFIX}:environment:production", f"{SUB_PREFIX}:environment:site-stats"])
        self.assertEqual(self.classify("wtfa-site-x", listed)[0], "confirmed")

    def test_wildcards_and_ambiguous_trust_are_uncertain(self):
        cases = [trust(f"{SUB_PREFIX}:environment:*", op="StringLike"),
                 trust(None),
                 trust(f"{SUB_PREFIX}:environment:production", federated="*"),
                 trust(f"{SUB_PREFIX}:environment:production", action="sts:*"),
                 trust(f"{SUB_PREFIX}:environment:production", op="StringNotEquals"),
                 trust(f"{SUB_PREFIX}:environment:production", op="StringEqualsIfExists")]
        for doc in cases:
            own, ev = self.classify("wtfa-site-x", doc)
            self.assertNotIn(own, ("confirmed", "likely"), json.dumps(doc))
        notaction = trust(f"{SUB_PREFIX}:environment:production")
        notaction["Statement"][0]["NotAction"] = notaction["Statement"][0].pop("Action")
        self.assertEqual(self.classify("wtfa-site-x", notaction)[0], "uncertain")

    def test_other_repositories_on_the_same_provider(self):
        mixed = trust([f"{SUB_PREFIX}:environment:production", "repo:someone@5/other@6:environment:production"])
        own, ev = self.classify("wtfa-site-x", mixed)
        self.assertEqual(own, "uncertain")
        self.assertTrue(any("other subjects" in e for e in ev))
        other = self.read(trust("repo:someone@5/other@6:environment:production"))
        self.assertTrue(other["uses_provider"])

    def test_deny_only_policies_grant_nothing(self):
        deny = trust(f"{SUB_PREFIX}:environment:production", effect="Deny")
        t = self.read(deny)
        self.assertFalse(t["uses_provider"])
        self.assertIsNone(self.classify("ci", deny)[0])

    def test_malformed_policies_are_conservative(self):
        for doc in (None, "", "not json", "[1,2]", {"Statement": "x"}, {"Statement": [1]}, {}):
            t = self.read(doc)
            self.assertTrue(t["malformed"], repr(doc))
            self.assertEqual(self.classify("wtfa-site-x", doc)[0], "uncertain")
            self.assertIsNone(self.classify("ci", doc)[0])

    def test_url_encoded_and_json_text_policies_are_read(self):
        from urllib.parse import quote
        doc = trust(f"{SUB_PREFIX}:environment:production")
        for form in (json.dumps(doc), quote(json.dumps(doc))):
            self.assertEqual(self.classify("wtfa-site-x", form)[0], "confirmed")


class InventoryOwnershipTests(unittest.TestCase):
    def report(self, r, *extra):
        code, out, _ = run(["--account", ACCOUNT, "--github-sub-prefix", SUB_PREFIX, *extra], r)
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_shared_provider_is_preserved_when_another_repository_uses_it(self):
        report = self.report(responses())
        kept = [p for p in report["preserve"] if p["type"] == "iam-oidc-provider"]
        self.assertEqual(len(kept), 1)
        self.assertIn("other-ci", kept[0]["reason"])
        roles = {r["id"].rsplit("/", 1)[-1]: r for r in report["resources"] if r["type"] == "iam-role"}
        self.assertEqual(roles["wtfa-site-github-deploy"]["ownership"], "confirmed")
        self.assertNotIn("other-ci", roles)

    def test_provider_preserved_when_a_trust_policy_is_unreadable(self):
        r = responses()
        r["iam list-roles"]["Roles"][1]["AssumeRolePolicyDocument"] = "%%%not-json"
        kept = [p for p in self.report(r)["preserve"] if p["type"] == "iam-oidc-provider"]
        self.assertEqual(len(kept), 1)
        self.assertIn("unreadable", kept[0]["reason"])

    def test_provider_with_only_project_roles_is_listed_uncertain_never_confirmed(self):
        r = responses()
        r["iam list-roles"]["Roles"].append(
            {"RoleName": "wtfa-site-github-stats", "Arn": f"arn:aws:iam::{ACCOUNT}:role/wtfa-site-github-stats",
             "AssumeRolePolicyDocument": trust(f"{SUB_PREFIX}:environment:site-stats")})
        r["iam list-roles"]["Roles"].pop(1)
        report = self.report(r)
        oidc = [x for x in report["resources"] if x["type"] == "iam-oidc-provider"]
        self.assertEqual([x["ownership"] for x in oidc], ["uncertain"])
        self.assertEqual(oidc[0]["trusted_by"], ["wtfa-site-github-deploy", "wtfa-site-github-stats"])

    def test_lookalike_provider_in_the_account_is_ignored(self):
        r = responses()
        r["iam list-open-id-connect-providers"]["OpenIDConnectProviderList"] = [
            {"Arn": f"arn:aws:iam::{ACCOUNT}:oidc-provider/evil.example/token.actions.githubusercontent.com"}]
        report = self.report(r)
        self.assertFalse(any("oidc" in x["type"] for x in report["resources"] + report["preserve"]))

    def test_bad_sub_prefix_refused(self):
        code, _, _ = run(["--account", ACCOUNT, "--github-sub-prefix", "repo:Berman510/wintelefluxana-infra"])
        self.assertEqual(code, 2)

    def test_lookalike_origin_and_comment_do_not_confirm_a_distribution(self):
        r = responses()
        r["cloudfront list-distributions"]["DistributionList"]["Items"].append(
            {"Id": "ELOOK", "Aliases": {"Items": []}, "Comment": "WTFA mirror",
             "Origins": {"Items": [{"DomainName": f"wtfa-site-{ACCOUNT}-us-west-2.s3.us-west-2.amazonaws.com.evil.example"}]}})
        r["cloudfront list-distributions"]["DistributionList"]["Items"].append(
            {"Id": "EALIAS", "Aliases": {"Items": [HOST]}, "Comment": "WTFA",
             "Origins": {"Items": [{"DomainName": "elsewhere.example.com"}]}})
        by = {x["id"]: x for x in self.report(r)["resources"] if x["type"] == "cloudfront-distribution"}
        self.assertEqual(by["EWTFA"]["ownership"], "confirmed")
        self.assertEqual(by["ELOOK"]["ownership"], "uncertain")
        self.assertNotIn("origin is this account's wtfa-site bucket", by["ELOOK"]["evidence"])
        self.assertEqual(by["EALIAS"]["ownership"], "uncertain")

    def test_tagged_resources_are_deduplicated_by_exact_identifier(self):
        r = responses()
        r["resourcegroupstaggingapi get-resources"] = {"ResourceTagMappingList": [
            {"ResourceARN": f"arn:aws:cloudfront::{ACCOUNT}:distribution/EWTFA"},
            {"ResourceARN": f"arn:aws:s3:::{SITE}"},
            {"ResourceARN": f"arn:aws:sns:us-west-2:{ACCOUNT}:EWT"},   # a substring of EWTFA
            {"ResourceARN": f"arn:aws:sns:us-west-2:{ACCOUNT}:wtfa"},  # a substring of many ids
            {"ResourceARN": f"arn:aws:sns:us-west-2:{ACCOUNT}:{SITE}"}]}  # same name as the bucket, another service
        tagged = sorted(x["id"] for x in self.report(r)["resources"] if x["type"] == "tagged-resource")
        self.assertEqual(tagged, sorted([f"arn:aws:sns:us-west-2:{ACCOUNT}:EWT", f"arn:aws:sns:us-west-2:{ACCOUNT}:wtfa",
                                         f"arn:aws:sns:us-west-2:{ACCOUNT}:{SITE}"]))

    def test_lookalike_bucket_names_are_not_confirmed(self):
        r = responses()
        r["s3api list-buckets"]["Buckets"].append({"Name": f"wtfa-site-{ACCOUNT}-us-west-2-copy"})
        by = {x["id"]: x for x in self.report(r)["resources"] if x["type"] == "s3-bucket"}
        self.assertEqual(by[f"wtfa-site-{ACCOUNT}-us-west-2-copy"]["ownership"], "uncertain")
        self.assertEqual(by[SITE]["ownership"], "confirmed")
