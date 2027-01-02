"""Repository invariants: workflow safety, header/CSP sync, IAM template shape, decommission inventory coverage."""
import json
import re
import string
import unittest

from helpers import ROOT

import plan_guard
from wtfa_common import EXPECTED_HEADERS

WORKFLOWS = ROOT / ".github" / "workflows"
CI = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
CI_CODE = re.sub(r"(?m)(^|\s)#.*$", "", CI)  # comments may mention what is deliberately absent
DEPLOY = (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8")
ROOT_HCL = (ROOT / "root.hcl").read_text(encoding="utf-8")
MAIN_TF = (ROOT / "infra" / "main.tf").read_text(encoding="utf-8")


def tf_sources() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "infra").glob("*.tf")))


class WorkflowTests(unittest.TestCase):
    def test_actions_are_pinned_to_full_commit_shas(self):
        for wf in WORKFLOWS.glob("*.yml"):
            for line in wf.read_text(encoding="utf-8").splitlines():
                m = re.search(r"uses:\s*([^\s#]+)", line)
                if m and not m.group(1).startswith("./"):
                    self.assertRegex(m.group(1), r"@[0-9a-f]{40}$", f"{wf.name}: {line.strip()}")
                    self.assertIn("# v", line, f"{wf.name}: pinned action needs a version comment")

    def test_no_privileged_triggers(self):
        for wf in WORKFLOWS.glob("*.yml"):
            text = wf.read_text(encoding="utf-8")
            self.assertNotIn("pull_request_target", text, wf.name)
            self.assertNotIn("workflow_run", text, wf.name)

    def test_ci_is_credential_free(self):
        self.assertNotIn("id-token", CI_CODE)
        self.assertNotIn("secrets.", CI_CODE)
        self.assertNotIn("environment:", CI_CODE)
        self.assertNotIn("configure-aws-credentials", CI_CODE)
        self.assertRegex(CI, r"(?m)^permissions:\n  contents: read$")
        self.assertIn("persist-credentials: false", CI)

    def test_security_and_codeql_workflows_are_credential_free(self):
        for name, writable in (("security.yml", set()), ("codeql.yml", {"security-events"})):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
            self.assertNotIn("id-token", text, name)
            self.assertNotIn("secrets.", text, name)
            self.assertNotIn("vars.", text, name)
            self.assertNotIn("configure-aws-credentials", text, name)
            writes = set(re.findall(r"^\s+([a-z-]+): write", text, re.M))
            self.assertEqual(writes, writable, name)

    def test_no_dependency_caches(self):
        # A cache restored into a later run is code nobody reviewed; setup-go caches unless told not to.
        for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
            text = wf.read_text(encoding="utf-8")
            self.assertNotIn("actions/cache", text, wf.name)
            for block in re.findall(r"uses: actions/setup-[a-z]+@.*\n((?:\s{8,}.*\n)*)", text):
                self.assertIn("cache: false", block, wf.name)

    def test_deploy_requires_validated_commit_in_a_job_without_credentials(self):
        text = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
        jobs = re.split(r"^  (?=[a-z]+:\n)", text.split("\njobs:\n", 1)[1], flags=re.M)
        jobs = {j.split(":", 1)[0]: j for j in jobs if j.strip()}
        self.assertEqual(list(jobs), ["verify", "plan", "apply", "publish"])
        verify = re.sub(r"\s+#.*", "", jobs["verify"])
        self.assertIn("require_ci_passed.py", verify)
        for forbidden in ("id-token", "environment:", "configure-aws-credentials", "vars.", "secrets."):
            self.assertNotIn(forbidden, verify)
        self.assertEqual(set(re.findall(r"^      ([a-z-]+): (?:read|write)", verify, re.M)), {"contents", "actions"})
        self.assertIn("needs: verify", jobs["plan"])
        self.assertNotIn("require_ci_passed", "".join(jobs[j] for j in ("plan", "apply", "publish")))
        self.assertEqual(text.count("actions: read"), 1, "only the verify job reads workflow runs")
        for job in ("apply", "publish"):
            self.assertRegex(jobs[job], r"needs: \[?plan")

    def test_publish_scans_content_before_any_aws_call(self):
        src = (ROOT / "scripts/publish.py").read_text(encoding="utf-8")
        body = src[src.index("def run_publish"):]
        self.assertLess(body.index("content_scan.scan_entries"), body.index("verify_targets("))

    def test_deploy_has_no_destroy_and_no_static_keys(self):
        self.assertNotRegex(DEPLOY, r"options:.*destroy")
        self.assertNotIn("destroy", re.sub(r"(?m)^#.*$", "", DEPLOY).replace("docs/decommission.md", ""))
        self.assertNotIn("secrets.", DEPLOY)
        self.assertNotIn("aws-access-key-id", DEPLOY)
        self.assertNotIn("s3 rm", DEPLOY)

    def test_deploy_permissions_are_job_scoped(self):
        self.assertRegex(DEPLOY, r"(?m)^permissions: \{\}$")
        jobs = re.split(r"(?m)^  (?=[a-z]+:\n)", DEPLOY.split("\njobs:\n", 1)[1])
        for job in filter(None, jobs):
            if "id-token: write" in job:
                self.assertRegex(job, r"environment:", "id-token only in jobs bound to an environment")
                self.assertIn("github.ref == 'refs/heads/master'", job)

    def test_deploy_binds_apply_to_reviewed_plan(self):
        self.assertIn("--expect-digest \"$REVIEWED_DIGEST\"", DEPLOY)
        self.assertIn("needs.plan.outputs.digest", DEPLOY)
        self.assertIn("environment: production-plan", DEPLOY)
        self.assertIn("name: production", DEPLOY)
        self.assertNotIn("upload-artifact", DEPLOY)

    def _job(self, name):
        jobs = DEPLOY.split("\njobs:\n", 1)[1]
        return re.search(rf"(?ms)^  {name}:\n(.*?)(?=^  [a-z]+:\n|\Z)", jobs).group(1)

    def test_publishing_uses_its_own_role_and_environment(self):
        publish, apply = self._job("publish"), self._job("apply")
        self.assertIn("name: production-publish", publish)
        self.assertIn("vars.AWS_PUBLISH_ROLE_ARN", publish)
        self.assertIn("scripts/publish.py", publish)
        self.assertNotIn("terraform", publish)
        self.assertNotIn("TF_STATE", publish.replace("TF_STATE_REGION", ""))
        self.assertNotIn("publish.py", apply)
        self.assertIn("vars.AWS_ROLE_ARN", apply)

    def test_rendered_policies_are_not_published_in_logs(self):
        self.assertNotIn("render.py", DEPLOY)
        self.assertNotIn("terraform output", DEPLOY)

    def test_terraform_init_uses_readonly_lockfile(self):
        for text in (CI, DEPLOY):
            for line in text.splitlines():
                if "terraform init" in line:
                    self.assertIn("-lockfile=readonly", line)
        self.assertIn('"-lockfile=readonly"', ROOT_HCL)

    def test_deploy_runs_terraform_only_through_terragrunt(self):
        for command in ("terraform init", "terraform plan", "terraform apply", "terraform show"):
            self.assertNotIn(command, DEPLOY)
        self.assertIn("terragrunt apply production.tfplan", DEPLOY)
        self.assertNotIn("TF_VAR_", DEPLOY)
        self.assertIn("TG_NO_AUTO_INIT: 'true'", DEPLOY)
        self.assertIn("install-tools.sh \"$RUNNER_TEMP/bin\" terragrunt", DEPLOY)

    def test_terragrunt_never_manages_the_state_bucket(self):
        for text in (ROOT_HCL, (ROOT / "infra" / "terragrunt.hcl").read_text(encoding="utf-8")):
            code = re.sub(r"(?m)#.*$", "", text)
            self.assertNotIn("remote_state", code)
            self.assertNotRegex(code, r"(?m)^\s*source\s*=")   # run in place: committed lock file and state key
        self.assertIn('backend "s3"', (ROOT / "infra" / "versions.tf").read_text(encoding="utf-8"))
        self.assertNotRegex(re.sub(r"(?m)#.*$", "", ROOT_HCL), r'get_env\("[A-Z_]+",')   # no defaults: fail closed

    def test_ci_tools_are_checksum_pinned(self):
        text = (ROOT / "scripts" / "ci" / "install-tools.sh").read_text(encoding="utf-8")
        fetches = re.findall(r"(?ms)^fetch (\S+) (\S+) \\\n\s+([0-9a-f]+) ", text)
        self.assertEqual({f[0] for f in fetches}, {"actionlint", "shellcheck", "gitleaks", "tflint", "terragrunt", "trivy"})
        for name, url, sha in fetches:
            self.assertRegex(sha, r"^[0-9a-f]{64}$", name)
            self.assertTrue(url.startswith("https://github.com/"), name)


class InfrastructureTests(unittest.TestCase):
    def test_response_headers_match_smoke_test_expectations(self):
        for name, value in EXPECTED_HEADERS.items():
            if name in ("x-content-type-options", "strict-transport-security", "x-frame-options", "referrer-policy"):
                continue  # expressed as typed blocks in Terraform; checked below
            self.assertIn(value, MAIN_TF, name)
        self.assertIn('frame_option = "DENY"', MAIN_TF)
        self.assertIn('referrer_policy = "no-referrer"', MAIN_TF.replace("  ", " ").replace("  ", " "))
        self.assertIn("access_control_max_age_sec = 31536000", MAIN_TF)
        self.assertIn("include_subdomains         = false", MAIN_TF)

    def test_every_managed_resource_is_in_the_plan_guard_allowlist(self):
        addresses = set()
        for rtype, name, body in re.findall(r'(?ms)^resource "([a-z0-9_]+)" "([a-z0-9_]+)" \{(.*?)^\}', tf_sources()):
            m = re.search(r'for_each\s*=\s*toset\(\[([^\]]*)\]\)', body)
            if m:
                for key in re.findall(r'"([^"]+)"', m.group(1)):
                    addresses.add(f'{rtype}.{name}["{key}"]')
            else:
                addresses.add(f"{rtype}.{name}")
        self.assertEqual(addresses, plan_guard.ALLOWED_MANAGED)

    def test_every_resource_type_is_in_the_decommission_inventory(self):
        doc = (ROOT / "docs" / "decommission.md").read_text(encoding="utf-8")
        types = set(re.findall(r'(?m)^resource "([a-z0-9_]+)"', tf_sources()))
        missing = sorted(t for t in types if f"`{t}`" not in doc)
        self.assertEqual(missing, [], "Add these to docs/decommission.md (inventory and runbook)")

    def test_critical_resources_are_protected(self):
        for address in ('resource "aws_s3_bucket" "site"', 'resource "aws_cloudfront_distribution" "site"',
                        'resource "aws_route53_record" "certificate"'):
            block = MAIN_TF.split(address, 1)[1].split("\nresource ", 1)[0]
            self.assertIn("prevent_destroy = true", block, address)
        self.assertNotIn("force_destroy = true", MAIN_TF)
        records = re.findall(r'(?ms)^resource "aws_route53_record" "([a-z_]+)" \{(.*?)^\}', MAIN_TF)
        self.assertEqual([name for name, _ in records], ["certificate", "certificate_redirect", "site", "redirect"])
        for name, body in records:
            self.assertIn("allow_overwrite = false", body, name)
            if name.startswith("certificate"):   # ACM renewal re-uses them; a new certificate must not replace them
                self.assertIn("prevent_destroy = true", body, name)
                self.assertIn("ignore_changes  = [name, type, records]", body, name)

    def test_gitignore_excludes_sensitive_terraform_files(self):
        gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for pattern in ("*.tfstate", "*.tfstate.*", "*.tfplan", "*.tfvars", ".terraform/"):
            self.assertIn(pattern, gi)

    def test_trivy_exceptions_are_justified_and_expire(self):
        text = (ROOT / ".trivyignore.yaml").read_text(encoding="utf-8")
        ids = re.findall(r"- id: (AWS-\d+)", text)
        self.assertEqual(sorted(ids), ["AWS-0010", "AWS-0011", "AWS-0089", "AWS-0132"])
        self.assertEqual(text.count("statement:"), len(ids))
        self.assertEqual(text.count("expired_at:"), len(ids))


class IamTemplateTests(unittest.TestCase):
    DUMMY = dict(ACCOUNT_ID="123456789012", REGION="us-west-2", HOSTNAME="wtfa.bermanoc.net",
                 REDIRECT_HOSTNAME="ltfa.bermanoc.net",
                 GITHUB_SUB_PREFIX="repo:o@1/r@2", ENVIRONMENT="production", ZONE_ID="Z0123456789ABC",
                 DISTRIBUTION_ID="E1ABCDEF", OAC_ID="E2ABC", CACHE_POLICY_ID="c-1", RESPONSE_HEADERS_POLICY_ID="r-1",
                 CERTIFICATE_ARN="arn:aws:acm:us-east-1:123456789012:certificate/x", STATE_BUCKET="s", SITE_BUCKET="w")

    def load(self, name):
        text = (ROOT / "iam" / name).read_text(encoding="utf-8")
        return json.loads(string.Template(text).substitute(self.DUMMY))

    def statements(self, name):
        return self.load(name)["Statement"]

    def test_templates_are_valid_iam_json(self):
        allowed_keys = {"Sid", "Effect", "Principal", "Action", "Resource", "NotResource", "Condition"}
        for name in ("trust-policy.json.tmpl", "plan-policy.json.tmpl", "deploy-policy.json.tmpl",
                     "state-bucket-policy.json.tmpl", "bootstrap-plan-policy.json.tmpl", "publish-policy.json.tmpl",
                     "bootstrap-deploy-policy.json.tmpl", "stats-policy.json.tmpl"):
            for st in self.statements(name):
                self.assertLessEqual(set(st), allowed_keys, f"{name}: unsupported policy element")

    def test_no_wildcard_allows(self):
        for name in ("plan-policy.json.tmpl", "deploy-policy.json.tmpl"):
            for st in self.statements(name):
                if st["Effect"] != "Allow":
                    continue
                actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
                resources = st["Resource"] if isinstance(st["Resource"], list) else [st["Resource"]]
                self.assertNotIn("*", resources, f"{name} {st['Sid']}")
                for a in actions:
                    self.assertFalse(a == "*" or a.endswith(":*"), f"{name} {st['Sid']}: {a}")
                    self.assertFalse(a.startswith(("iam:", "sts:", "organizations:")), a)

    def test_plan_policy_is_read_only_except_the_lock(self):
        for st in self.statements("plan-policy.json.tmpl"):
            actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
            writes = [a for a in actions if re.match(r"^[a-z0-9]+:(Put|Delete|Create|Update|Change|Tag|Untag)", a)]
            if writes:
                self.assertEqual(st["Sid"], "StateLockFile")
                self.assertTrue(st["Resource"].endswith(".tflock"))

    def test_deploy_policy_denies_destruction_and_escalation(self):
        deny = next(s for s in self.statements("deploy-policy.json.tmpl") if s["Effect"] == "Deny")
        for action in ("s3:DeleteBucket", "s3:DeleteObjectVersion", "cloudfront:DeleteDistribution",
                       "acm:DeleteCertificate", "iam:*", "s3:PutBucketPublicAccessBlock"):
            self.assertIn(action, deny["Action"])

    def test_route53_changes_are_record_scoped_with_null_checks(self):
        dns = [s for s in self.statements("deploy-policy.json.tmpl") if s["Action"] == "route53:ChangeResourceRecordSets"]
        self.assertEqual(len(dns), 2)
        for st in dns:
            cond = st["Condition"]
            self.assertEqual(set(cond["Null"].values()), {"false"})
            self.assertEqual(len(cond["Null"]), 3)
            eq = cond["ForAllValues:StringEquals"]
            self.assertEqual(eq["route53:ChangeResourceRecordSetsActions"], ["CREATE", "UPSERT"])

    def test_dns_writes_name_exactly_the_two_site_hosts(self):
        for name in ("deploy-policy.json.tmpl", "bootstrap-deploy-policy.json.tmpl"):
            by = {s["Sid"]: s for s in self.statements(name)}
            key = "route53:ChangeResourceRecordSetsNormalizedRecordNames"
            self.assertEqual(by["DnsSiteAliasRecordsOnly"]["Condition"]["ForAllValues:StringEquals"][key],
                             ["wtfa.bermanoc.net", "ltfa.bermanoc.net"], name)
            self.assertEqual(by["DnsCertificateValidationRecordOnly"]["Condition"]["ForAllValues:StringLike"][key],
                             ["_*.wtfa.bermanoc.net", "_*.ltfa.bermanoc.net"], name)

    def test_function_permissions_name_the_one_function(self):
        arn = "arn:aws:cloudfront::123456789012:function/wtfa-site-123456789012"
        self.assertIn('name    = "wtfa-site-${data.aws_caller_identity.current.account_id}"', MAIN_TF)
        read = {"cloudfront:DescribeFunction", "cloudfront:GetFunction", "cloudfront:ListTagsForResource"}
        write = {"cloudfront:UpdateFunction", "cloudfront:PublishFunction", "cloudfront:TagResource",
                 "cloudfront:UntagResource"}
        for name, sid, actions in (
                ("plan-policy.json.tmpl", "CloudFrontRedirectFunctionRead", read),
                ("bootstrap-plan-policy.json.tmpl", "CloudFrontRedirectFunctionRead", read),
                ("bootstrap-deploy-policy.json.tmpl", "CloudFrontRedirectFunctionRead", read),
                ("deploy-policy.json.tmpl", "CloudFrontRedirectFunction", read | write)):
            with self.subTest(name):
                st = next(s for s in self.statements(name) if s["Sid"] == sid)
                self.assertEqual((st["Effect"], set(st["Action"]), st["Resource"]), ("Allow", actions, arn))
        for name in self.IDENTITY:
            allowed = {a for s in self.statements(name) if s["Effect"] == "Allow" for a in self.as_list(s["Action"])}
            # Creating needs Resource "*" (AWS offers no narrower form), so it is the administrator's job.
            self.assertFalse({"cloudfront:CreateFunction", "cloudfront:DeleteFunction"} & allowed, name)

    def test_bootstrap_wildcards_are_create_only_and_conditioned(self):
        untaggable = {"cloudfront:CreateOriginAccessControl", "cloudfront:CreateCachePolicy",
                      "cloudfront:CreateResponseHeadersPolicy"}
        for st in self.statements("bootstrap-deploy-policy.json.tmpl"):
            if st["Effect"] != "Allow":
                continue
            actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
            resources = st["Resource"] if isinstance(st["Resource"], list) else [st["Resource"]]
            for a in actions:
                self.assertFalse(a == "*" or a.endswith(":*"), a)
                self.assertFalse(a.startswith(("iam:", "sts:", "organizations:")), a)
                self.assertNotRegex(a, r"^(cloudfront|acm):(Update|Delete|Untag|RemoveTags|Export)", a)
            broad = any(r == "*" or r.endswith(("distribution/*", "certificate/*")) for r in resources)
            read_only = all(re.match(r"^[a-z0-9]+:(Get|List|Describe)", a) for a in actions)
            if broad and not read_only and not set(actions) <= untaggable:
                self.assertIn("Condition", st, f"{st['Sid']}: broad write must be conditioned")

    def test_bootstrap_never_modifies_existing_cloudfront_or_acm(self):
        deny = [s for s in self.statements("bootstrap-deploy-policy.json.tmpl")
                if s["Effect"] == "Deny" and s.get("Resource") == "*"][0]
        for action in ("cloudfront:UpdateDistribution", "cloudfront:UpdateCachePolicy",
                       "cloudfront:UpdateResponseHeadersPolicy", "cloudfront:UpdateOriginAccessControl",
                       "cloudfront:DeleteDistribution", "cloudfront:UntagResource", "acm:DeleteCertificate",
                       "cloudfront:UpdateFunction", "cloudfront:DeleteFunction",
                       "acm:RemoveTagsFromCertificate", "s3:DeleteBucket", "s3:DeleteObjectVersion", "iam:*"):
            self.assertIn(action, deny["Action"])
        guard = next(s for s in self.statements("bootstrap-deploy-policy.json.tmpl")
                     if s["Sid"] == "BucketGuardrailsOnlyOnSiteBucket")
        self.assertEqual(guard["NotResource"], "arn:aws:s3:::w")
        self.assertIn("s3:CreateBucket", guard["Action"])

    def test_bootstrap_certificate_request_is_limited_to_the_site(self):
        st = next(s for s in self.statements("bootstrap-deploy-policy.json.tmpl")
                  if s["Sid"] == "CertificateRequestForSiteOnly")
        self.assertEqual(st["Condition"]["ForAllValues:StringEquals"]["acm:DomainNames"],
                         ["wtfa.bermanoc.net", "ltfa.bermanoc.net"])
        self.assertEqual(st["Condition"]["Null"]["acm:DomainNames"], "false")
        self.assertEqual(st["Condition"]["StringEquals"]["acm:ValidationMethod"], "DNS")
        self.assertEqual(st["Condition"]["StringEquals"]["aws:RequestTag/Project"], "wtfa-site")

    def test_bootstrap_plan_policy_is_read_only(self):
        for st in self.statements("bootstrap-plan-policy.json.tmpl"):
            actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
            writes = [a for a in actions if not re.match(r"^[a-z0-9]+:(Get|List|Describe)", a)]
            if writes:
                self.assertEqual(st["Sid"], "StateLockFile")
                self.assertTrue(st["Resource"].endswith(".tflock"))

    def test_publisher_is_limited_to_website_content(self):
        sts = self.statements("publish-policy.json.tmpl")
        text = json.dumps(sts)
        for forbidden in ("route53:", "acm:", "tfstate", "${STATE_BUCKET}", "s3:*", "cloudfront:Update"):
            allows = json.dumps([s for s in sts if s["Effect"] == "Allow"])
            self.assertNotIn(forbidden, allows.replace("arn:aws:s3:::w", "SITE"))
        deny = next(s for s in sts if s["Effect"] == "Deny")
        for action in ("s3:DeleteObjectVersion", "s3:PutLifecycleConfiguration", "s3:PutBucketPolicy",
                       "s3:PutBucketVersioning", "cloudfront:TagResource", "iam:*"):
            self.assertIn(action, deny["Action"])
        inval = next(s for s in sts if s["Sid"] == "ProjectDistributionReadAndInvalidate")
        self.assertEqual(inval["Condition"]["StringEquals"]["aws:ResourceTag/Project"], "wtfa-site")
        self.assertIn("s3:GetObjectVersion", text)

    def test_infrastructure_role_cannot_rewrite_content_or_history(self):
        sts = self.statements("deploy-policy.json.tmpl")
        allowed = {a for s in sts if s["Effect"] == "Allow"
                   for a in (s["Action"] if isinstance(s["Action"], list) else [s["Action"]])}
        for action in ("s3:PutLifecycleConfiguration", "s3:PutBucketPolicy", "cloudfront:CreateInvalidation"):
            self.assertNotIn(action, allowed)
        denied = {a for s in sts if s["Effect"] == "Deny" for a in s["Action"]}
        for action in ("s3:PutLifecycleConfiguration", "s3:PutBucketPolicy", "s3:DeleteObjectVersion",
                       "s3:PutObject", "s3:DeleteObject", "cloudfront:CreateInvalidation"):
            self.assertIn(action, denied)
        content = next(s for s in sts if s["Sid"] == "NoWebsiteContentWrites")
        self.assertEqual(content["Resource"][0], "arn:aws:s3:::w/*")   # never the state bucket

    def test_trust_policy_is_exact_repository_environment(self):
        st = self.statements("trust-policy.json.tmpl")[0]
        eq = st["Condition"]["StringEquals"]
        self.assertEqual(eq["token.actions.githubusercontent.com:aud"], "sts.amazonaws.com")
        self.assertTrue(eq["token.actions.githubusercontent.com:sub"].endswith(":environment:production"))
        self.assertNotIn("StringLike", st["Condition"])

    IDENTITY = ("plan-policy.json.tmpl", "deploy-policy.json.tmpl", "publish-policy.json.tmpl",
                "bootstrap-plan-policy.json.tmpl", "bootstrap-deploy-policy.json.tmpl")

    @staticmethod
    def as_list(value):
        return value if isinstance(value, list) else [value]

    def test_roles_can_only_touch_the_four_site_services(self):
        # Escalation guard: no IAM, STS, Organizations, KMS, compute or secrets access in any allow, in any phase.
        for name in self.IDENTITY:
            for st in self.statements(name):
                if st["Effect"] != "Allow":
                    continue
                for action in self.as_list(st["Action"]):
                    self.assertIn(action.split(":")[0], {"s3", "cloudfront", "acm", "route53"}, f"{name}: {action}")
                    self.assertNotIn("*", action.split(":")[1][:1], f"{name}: {action} starts with a wildcard")
                self.assertNotIn("NotAction", st, name)

    def test_statistics_role_only_reads_metrics_in_us_east_1(self):
        # CloudWatch metric reads cannot be limited to one distribution or namespace (docs/website-statistics.md).
        (st,) = self.statements("stats-policy.json.tmpl")
        self.assertEqual((st["Effect"], self.as_list(st["Action"])), ("Allow", ["cloudwatch:GetMetricData"]))
        self.assertEqual(st["Condition"], {"StringEquals": {"aws:RequestedRegion": "us-east-1"}})

    def test_statistics_workflow_uses_its_own_role_and_environment(self):
        text = (WORKFLOWS / "site-stats.yml").read_text(encoding="utf-8")
        jobs = text.split("\n  persist:\n")
        collect, persist = jobs[0].split("\n  collect:\n")[1], jobs[1]
        self.assertIn("vars.SITE_STATS_ENABLED", text.split("\n  collect:\n")[0])  # enablement is repository-level
        self.assertIn("environment: site-stats", collect)
        self.assertIn("role-duration-seconds: 900", collect)
        self.assertIn("id-token: write", collect)
        self.assertNotIn("contents: write", collect)
        self.assertNotIn("id-token", persist)
        self.assertNotIn("configure-aws-credentials", persist)
        self.assertIn("--object-format=sha256", persist)
        self.assertNotIn("--force", persist)
        self.assertLess(collect.index("misconfigured"), collect.index("configure-aws-credentials"))
        for other in ("AWS_PLAN_ROLE_ARN", "AWS_ROLE_ARN }}", "AWS_PUBLISH_ROLE_ARN", "secrets."):
            self.assertNotIn(other, text)
        self.assertNotIn("pull_request", text)

    def test_publisher_wildcard_resource_is_only_for_listing(self):
        for st in self.statements("publish-policy.json.tmpl"):
            if st["Effect"] == "Allow" and "*" in self.as_list(st["Resource"]):
                self.assertEqual(self.as_list(st["Action"]), ["cloudfront:ListDistributions"], st["Sid"])

    def test_trust_is_only_this_accounts_github_oidc_provider(self):
        doc = self.load("trust-policy.json.tmpl")
        self.assertEqual(len(doc["Statement"]), 1)
        st = doc["Statement"][0]
        self.assertEqual(st["Principal"], {
            "Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"})
        self.assertEqual(st["Action"], "sts:AssumeRoleWithWebIdentity")
        self.assertNotIn("NotPrincipal", st)
        self.assertEqual(set(st["Condition"]), {"StringEquals"})
        sub = st["Condition"]["StringEquals"]["token.actions.githubusercontent.com:sub"]
        self.assertRegex(sub, r"^repo:[^/@]+@\d+/[^/@]+@\d+:environment:[a-z-]+$",
                         "immutable owner and repository IDs, exactly one environment, no wildcards")

    def test_state_bucket_policy_grants_nothing(self):
        sts = self.statements("state-bucket-policy.json.tmpl")
        self.assertEqual({s["Effect"] for s in sts}, {"Deny"}, "only denies: access comes from the roles' policies")
        tls = next(s for s in sts if s["Sid"] == "DenyInsecureTransport")
        self.assertEqual(tls["Condition"], {"Bool": {"aws:SecureTransport": "false"}})


if __name__ == "__main__":
    unittest.main()
