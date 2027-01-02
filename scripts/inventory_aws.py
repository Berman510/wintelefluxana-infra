#!/usr/bin/env python3
"""Read-only inventory of AWS resources created (or possibly created) by this project.

For discovery before decommissioning and for verification afterwards (docs/decommission.md). It never
creates, changes or deletes anything: every AWS call goes through ReadOnlyAws, which refuses any operation
that is not get-/list-/describe-/head-. It does not read Terraform state contents or website objects, and
prints no credentials. Ownership is reported with its evidence; it is never decided from a name alone.

Usage: scripts/inventory-aws.sh --account 123456789012 [--zone-id Z...] [--region us-west-2]
       [--github-sub-prefix repo:OWNER@OWNER_ID/REPO@REPO_ID] [--pretty]
Exit status: 0 = ran; 2 = account mismatch or bad arguments.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from urllib.parse import unquote

from wtfa_common import ACCOUNT_RE, HOSTNAME, PROJECT_TAG_KEY, PROJECT_TAG_VALUE, SITE_NAMES, ZONE_NAME, Aws, AwsError

READ_ONLY_PREFIXES = ("get-", "list-", "describe-", "head-")
NAME_PREFIXES = ("wtfa-site", "wtfa-tfstate")
REGION_PATTERN = r"[a-z]{2}(?:-gov)?-[a-z]+-[0-9]"
ACM_KEY_TYPES = "keyTypes=RSA_1024,RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1,EC_secp521r1"
GITHUB_OIDC_HOST = "token.actions.githubusercontent.com"
PROJECT_REPOSITORY = "Berman510/wintelefluxana-infra"
# The GitHub environments whose OIDC tokens this project's roles trust (iam/README.md).
PROJECT_ENVIRONMENTS = ("production-plan", "production", "production-publish", "site-stats")
SUB_PREFIX_RE = re.compile(r"^repo:[A-Za-z0-9-]+@[0-9]+/[A-Za-z0-9._-]+@[0-9]+$")
SUB_RE = re.compile(r"^repo:(?P<owner>[A-Za-z0-9-]+)(?:@(?P<owner_id>[0-9]+))?/(?P<repo>[A-Za-z0-9._-]+)"
                    r"(?:@(?P<repo_id>[0-9]+))?:(?P<rest>.+)$")
WEB_IDENTITY = "sts:assumerolewithwebidentity"


def as_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def parse_policy(doc):
    """A policy document as a dict, or None if it is missing or malformed. Accepts a dict, JSON text or
    URL-encoded JSON text (the raw IAM API returns trust policies URL-encoded)."""
    if isinstance(doc, dict):
        return doc
    if not isinstance(doc, str) or not doc.strip():
        return None
    for text in (doc, unquote(doc)):
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        return parsed if isinstance(parsed, dict) else None
    return None


def oidc_provider_arn(partition: str, account: str) -> str:
    return f"arn:{partition}:iam::{account}:oidc-provider/{GITHUB_OIDC_HOST}"


def github_trust(doc, provider_arn: str) -> dict:
    """Structural reading of a role trust policy for the account's GitHub OIDC provider.

    This is not an IAM authorization evaluation: it reports which Allow statements name the exact provider
    ARN for sts:AssumeRoleWithWebIdentity and which `sub` values they accept, and flags anything it cannot
    read precisely (wildcards, NotPrincipal/NotAction, negated or IfExists operators, malformed input).
    Text anywhere else in the policy (Sid, other conditions, lookalike ARNs) is ignored.
    """
    out = {"malformed": False, "uses_provider": False, "subjects": [], "issues": []}
    policy = parse_policy(doc)
    statements = as_list(policy.get("Statement")) if policy else []
    if policy is None or not statements or not all(isinstance(st, dict) for st in statements):
        out.update(malformed=True, issues=["trust policy missing or malformed"])
        return out
    for st in statements:
        effect = st.get("Effect")
        if effect not in ("Allow", "Deny"):
            out["issues"].append(f"statement with Effect {effect!r}")
            continue
        if effect == "Deny":
            continue  # a Deny never grants trust; it does not make a role a consumer of the provider
        if "NotPrincipal" in st:
            out["issues"].append("Allow with NotPrincipal")
        principal = st.get("Principal")
        if principal == "*":
            federated = ["*"]
        elif isinstance(principal, dict):
            federated = as_list(principal.get("Federated"))
            if any(v == "*" for k in ("AWS", "Service") for v in as_list(principal.get(k))):
                out["issues"].append("Allow with a wildcard principal")
        else:
            federated = []
        exact = provider_arn in federated
        wildcard = "*" in federated
        if not (exact or wildcard):
            continue  # another provider, a lookalike ARN or no federated principal: not this provider
        actions = [a.lower() for a in as_list(st.get("Action")) if isinstance(a, str)]
        if "NotAction" in st:
            out["issues"].append("Allow with NotAction for a federated principal")
        elif not any(a in (WEB_IDENTITY, "sts:*", "*") for a in actions):
            continue  # not a web-identity grant
        elif WEB_IDENTITY not in actions:
            out["issues"].append("wildcard action for the GitHub provider")
        out["uses_provider"] = True
        if wildcard:
            out["issues"].append("wildcard federated principal")
        subjects = []
        conditions = st.get("Condition")
        if conditions is not None and not isinstance(conditions, dict):
            out["issues"].append("malformed Condition")
            conditions = {}
        for operator, block in (conditions or {}).items():
            if not isinstance(block, dict):
                out["issues"].append(f"malformed {operator} block")
                continue
            for key, values in block.items():
                if key.lower() != f"{GITHUB_OIDC_HOST}:sub":
                    continue
                for value in as_list(values):
                    if not isinstance(value, str):
                        out["issues"].append("non-string sub condition value")
                        continue
                    subjects.append({"operator": operator, "value": value})
        if not subjects:
            out["issues"].append("GitHub trust without a sub condition (any repository could assume it)")
        for sub in subjects:
            op = sub["operator"]
            if op not in ("StringEquals", "ForAnyValue:StringEquals", "StringLike", "ForAnyValue:StringLike"):
                out["issues"].append(f"sub condition uses {op}")
            elif "Like" in op and any(c in sub["value"] for c in "*?"):
                out["issues"].append(f"wildcard sub condition {sub['value']}")
        out["subjects"] += subjects
    return out


def project_subject(value: str, sub_prefix: str | None) -> tuple[bool, bool]:
    """(names this repository and a project environment, verified by immutable owner and repository IDs)."""
    m = SUB_RE.match(value)
    if not m or f"{m['owner']}/{m['repo']}".lower() != PROJECT_REPOSITORY.lower():
        return False, False
    if m["rest"] not in tuple(f"environment:{e}" for e in PROJECT_ENVIRONMENTS):
        return False, False
    verified = bool(sub_prefix) and value.startswith(sub_prefix + ":")
    return True, verified


def classify_role(name: str, trust: dict, sub_prefix: str | None) -> tuple[str | None, list[str]]:
    """Ownership of a role from its trust policy; the name is supporting evidence only."""
    ev = []
    by_name = name.startswith("wtfa-site-")
    if by_name:
        ev.append("name prefix wtfa-site- (not evidence on its own)")
    if trust["malformed"]:
        return ("uncertain" if by_name else None), ev + ["trust policy missing or malformed"]
    matches = [(s, *project_subject(s["value"], sub_prefix)) for s in trust["subjects"]]
    ours = [s for s, mine, _ in matches if mine]
    others = [s["value"] for s, mine, _ in matches if not mine]
    if not ours:
        return ("uncertain" if by_name else None), ev + (["trust does not name this repository's environments"]
                                                         if by_name else [])
    envs = sorted({s["value"].rsplit(":", 1)[-1] for s in ours})
    ev.append(f"trust: GitHub OIDC for {PROJECT_REPOSITORY}, environment {', '.join(envs)}")
    if others:
        ev.append(f"trust also accepts other subjects: {', '.join(sorted(others))}")
    ev += trust["issues"]
    if others or trust["issues"]:
        return "uncertain", ev
    if all(verified for _, _, verified in matches):
        ev.append("immutable owner and repository IDs match --github-sub-prefix")
        return ("confirmed" if by_name else "likely"), ev
    ev.append("repository matched by name only; pass --github-sub-prefix to check the immutable IDs")
    return "likely", ev


class ReadOnlyAws(Aws):
    def run(self, *args: str) -> str:
        op = args[1] if len(args) > 1 else ""
        if not op.startswith(READ_ONLY_PREFIXES):
            raise PermissionError(f"inventory is read-only; refused aws {' '.join(args[:2])}")
        return super().run(*args)


class Inventory:
    def __init__(self, aws: ReadOnlyAws, account: str, region: str, zone_id: str | None,
                 partition: str = "aws", sub_prefix: str | None = None):
        self.aws, self.account, self.region, self.zone_id = aws, account, region, zone_id
        self.partition, self.sub_prefix = partition, sub_prefix
        self.resources: list[dict] = []
        self.preserve: list[dict] = []
        self.errors: list[str] = []

    def add(self, kind, ident, ownership, evidence, managed_by, recurring_cost, **extra):
        self.resources.append({"type": kind, "id": ident, "ownership": ownership, "evidence": evidence,
                               "managed_by": managed_by, "recurring_cost": recurring_cost, **extra})

    def keep(self, kind, ident, reason):
        self.preserve.append({"type": kind, "id": ident, "reason": reason})

    def section(self, name, fn):
        try:
            fn()
        except AwsError as e:
            self.errors.append(f"{name}: {e}")

    # --- S3 -----------------------------------------------------------------------------------------
    def s3(self):
        for b in self.aws.json("s3api", "list-buckets").get("Buckets", []):
            name = b["Name"]
            if not name.startswith(NAME_PREFIXES):
                continue
            ev = [f"name prefix {name.split('-')[0]}-{name.split('-')[1]}-"]
            owner = ("--expected-bucket-owner", self.account)
            tags = {}
            try:
                tags = {t["Key"]: t["Value"] for t in self.aws.json("s3api", "get-bucket-tagging", "--bucket", name,
                                                                    *owner).get("TagSet", [])}
            except AwsError as e:
                ev.append(f"tags unreadable ({e.code})")
            if tags.get(PROJECT_TAG_KEY) == PROJECT_TAG_VALUE:
                ev.append(f"tag {PROJECT_TAG_KEY}={PROJECT_TAG_VALUE}")
            exact = re.fullmatch(rf"wtfa-(site|tfstate)-{self.account}-{REGION_PATTERN}", name) is not None
            ev.append("name is wtfa-site|tfstate-<this account>-<region>" if exact else "name does not match this account's pattern")
            confirmed = tags.get(PROJECT_TAG_KEY) == PROJECT_TAG_VALUE and exact
            versions = self.aws.json("s3api", "list-object-versions", "--bucket", name, *owner, "--max-items", "1000",
                                     "--query", "{v: length(Versions || `[]`), d: length(DeleteMarkers || `[]`)}")
            uploads = self.aws.json("s3api", "list-multipart-uploads", "--bucket", name, *owner,
                                    "--query", "length(Uploads || `[]`)")
            is_state = name.startswith("wtfa-tfstate-")
            self.add("s3-bucket", name, "confirmed" if confirmed else "uncertain", ev,
                     "bootstrap-state.sh (outside Terraform)" if is_state else "terraform",
                     "yes (storage, requests)", object_versions=versions.get("v"),
                     delete_markers=versions.get("d"), incomplete_multipart_uploads=uploads,
                     counts_capped_at=1000)

    # --- CloudFront ---------------------------------------------------------------------------------
    def site_origin(self, domain: str) -> bool:
        """The origin is this account's site bucket's S3 endpoint, exactly (no lookalike suffixes)."""
        m = re.fullmatch(rf"wtfa-site-{self.account}-(?P<region>{REGION_PATTERN})\.s3"
                         rf"(?:\.(?P<endpoint>{REGION_PATTERN}))?\.amazonaws\.com", domain or "")
        return bool(m) and m["endpoint"] in (None, m["region"])

    def cloudfront(self):
        items = self.aws.json("cloudfront", "list-distributions").get("DistributionList", {}).get("Items") or []
        for d in items:
            aliases = d.get("Aliases", {}).get("Items") or []
            origins = [o.get("DomainName", "") for o in d.get("Origins", {}).get("Items") or []]
            ev = []
            if HOSTNAME in aliases:
                ev.append(f"alias {HOSTNAME}")
            origin_match = any(self.site_origin(o) for o in origins)
            if origin_match:
                ev.append("origin is this account's wtfa-site bucket")
            if "WTFA" in (d.get("Comment") or ""):
                ev.append("comment mentions WTFA (weak)")
            if ev:
                own = "confirmed" if HOSTNAME in aliases and origin_match else "uncertain"
                self.add("cloudfront-distribution", d["Id"], own, ev, "terraform", "yes (requests, transfer)",
                         enabled=d.get("Enabled"), status=d.get("Status"), aliases=aliases)
            else:
                self.keep("cloudfront-distribution", d["Id"], "unrelated distribution: no WTFA alias, origin or comment")
        for kind, op, key, sub in (
                ("cloudfront-origin-access-control", "list-origin-access-controls", "OriginAccessControlList", None),
                ("cloudfront-cache-policy", "list-cache-policies", "CachePolicyList", "CachePolicy"),
                ("cloudfront-response-headers-policy", "list-response-headers-policies", "ResponseHeadersPolicyList",
                 "ResponseHeadersPolicy")):
            args = ["cloudfront", op] + (["--type", "custom"] if sub else [])
            for it in self.aws.json(*args).get(key, {}).get("Items") or []:
                obj = it[sub] if sub else it
                cfg = obj.get(f"{sub}Config", {}) if sub else obj
                name, ident = cfg.get("Name", ""), obj.get("Id")
                if name == f"wtfa-site-{self.account}":
                    self.add(kind, ident, "likely", [f"name {name}"], "terraform", "no",
                             note="confirm it is referenced only by the WTFA distribution")
        for fn in self.aws.json("cloudfront", "list-functions").get("FunctionList", {}).get("Items") or []:
            name, arn = fn.get("Name", ""), fn.get("FunctionMetadata", {}).get("FunctionARN", "")
            # list-functions lists the DEVELOPMENT and LIVE stage of a published function.
            if name == f"wtfa-site-{self.account}" and arn not in {r["id"] for r in self.resources}:
                self.add("cloudfront-function", arn, "likely", [f"name {name}"], "terraform",
                         "yes (invocations beyond the free tier)",
                         note="confirm it is associated only with the WTFA distribution")

    # --- ACM ----------------------------------------------------------------------------------------
    def acm(self):
        certs = self.aws.json("acm", "list-certificates", "--region", "us-east-1", "--includes", ACM_KEY_TYPES)
        for c in certs.get("CertificateSummaryList", []):
            if c.get("DomainName") != HOSTNAME:
                continue
            arn = c["CertificateArn"]
            desc = self.aws.json("acm", "describe-certificate", "--region", "us-east-1", "--certificate-arn", arn)
            cert = desc.get("Certificate", {})
            sans = cert.get("SubjectAlternativeNames") or []
            ours = set(sans) <= set(SITE_NAMES)
            others = sorted(set(sans) - {HOSTNAME})
            ev = [f"domain {HOSTNAME}"] + ([f"other names {others}"] if others else ["no other names"])
            self.add("acm-certificate", arn, "confirmed" if ours else "uncertain", ev,
                     "terraform", "no (public certificate)", in_use_by=cert.get("InUseBy", []),
                     status=cert.get("Status"))

    # --- Route 53 -----------------------------------------------------------------------------------
    def route53(self):
        zone_id = self.zone_id
        if not zone_id:
            zones = self.aws.json("route53", "list-hosted-zones-by-name", "--dns-name", ZONE_NAME).get("HostedZones", [])
            public = [z for z in zones if z["Name"] == f"{ZONE_NAME}." and not z.get("Config", {}).get("PrivateZone")]
            if len(public) != 1:
                self.errors.append(f"route53: expected one public {ZONE_NAME} zone, found {len(public)}; pass --zone-id")
                return
            zone_id = public[0]["Id"].split("/")[-1]
        self.keep("route53-hosted-zone", zone_id, f"shared parent zone {ZONE_NAME}: never delete or modify beyond WTFA records")
        records = self.aws.json("route53", "list-resource-record-sets", "--hosted-zone-id", zone_id).get("ResourceRecordSets", [])
        for r in records:
            name = r["Name"].rstrip(".").lower()
            host = next((h for h in SITE_NAMES if name == h or name.endswith("." + h)), None)
            if host:
                validation = name.startswith("_") and r["Type"] == "CNAME"
                own = "confirmed" if (name == host and r["Type"] in ("A", "AAAA") and "AliasTarget" in r) or validation else "uncertain"
                target = r.get("AliasTarget", {}).get("DNSName") or [v["Value"] for v in r.get("ResourceRecords", [])]
                self.add("route53-record", f"{zone_id}/{r['Name']}/{r['Type']}", own,
                         [f"name under {host}", "ACM validation CNAME" if validation else f"type {r['Type']}"],
                         "terraform", "no (alias queries to CloudFront are free)", target=target)

    # --- IAM / OIDC ---------------------------------------------------------------------------------
    def iam(self):
        provider = oidc_provider_arn(self.partition, self.account)
        consumers, unreadable = {}, []
        for role in self.aws.json("iam", "list-roles").get("Roles", []):
            name = role["RoleName"]
            trust = github_trust(role.get("AssumeRolePolicyDocument"), provider)
            if trust["malformed"]:
                unreadable.append(name)
            ownership, ev = classify_role(name, trust, self.sub_prefix)
            if trust["uses_provider"]:
                consumers[name] = ownership
            if ownership:
                inline = self.aws.json("iam", "list-role-policies", "--role-name", name).get("PolicyNames", [])
                attached = [p["PolicyArn"] for p in self.aws.json("iam", "list-attached-role-policies", "--role-name",
                                                                  name).get("AttachedPolicies", [])]
                self.add("iam-role", role["Arn"], ownership, ev, "manual (iam/README.md)", "no",
                         inline_policies=inline, attached_policies=attached,
                         trust_subjects=sorted(s["value"] for s in trust["subjects"]))
        for user in self.aws.json("iam", "list-users").get("Users", []):
            if user["UserName"].startswith(("wtfa", "wintelefluxana")):
                keys = self.aws.json("iam", "list-access-keys", "--user-name", user["UserName"]).get("AccessKeyMetadata", [])
                self.add("iam-user", user["Arn"], "uncertain", ["name prefix"], "manual", "no",
                         access_keys=[f"...{k['AccessKeyId'][-4:]} ({k['Status']})" for k in keys])
        for p in self.aws.json("iam", "list-open-id-connect-providers").get("OpenIDConnectProviderList", []):
            arn = p.get("Arn", "")
            if arn != provider:
                continue  # another provider, or a GitHub provider in another partition or account
            others = sorted(n for n, own in consumers.items() if own not in ("confirmed", "likely"))
            if others or unreadable:
                reason = []
                if others:
                    reason.append(f"also trusted by roles not proven to be this project's: {', '.join(others)}")
                if unreadable:
                    reason.append(f"trust policies unreadable for: {', '.join(sorted(unreadable))}")
                self.keep("iam-oidc-provider", arn, "shared or possibly shared: " + "; ".join(reason))
            else:
                self.add("iam-oidc-provider", arn, "uncertain",
                         ["only roles proven to be this project's trust it in this account",
                          "may have existed before this project, or be used by another account's roles or a "
                          "future repository; confirm with CloudTrail CreateOpenIDConnectProvider"],
                         "manual", "no", trusted_by=sorted(consumers))

    # --- Budgets, monitoring, tagging, CloudFormation -----------------------------------------------
    def budgets(self):
        for b in self.aws.json("budgets", "describe-budgets", "--account-id", self.account).get("Budgets") or []:
            if "wtfa" in b["BudgetName"].lower():
                self.add("budget", b["BudgetName"], "likely", ["name contains wtfa"], "manual", "no (first budgets free)")

    def monitoring(self):
        for region in sorted({self.region, "us-east-1"}):
            for g in self.aws.json("logs", "describe-log-groups", "--region", region, "--log-group-name-prefix",
                                   "wtfa").get("logGroups", []):
                self.add("cloudwatch-log-group", f"{region}:{g['logGroupName']}", "likely", ["name prefix wtfa"],
                         "manual", "yes (storage)")
            for a in self.aws.json("cloudwatch", "describe-alarms", "--region", region, "--alarm-name-prefix",
                                   "wtfa").get("MetricAlarms", []):
                self.add("cloudwatch-alarm", f"{region}:{a['AlarmName']}", "likely", ["name prefix wtfa"], "manual",
                         "yes (per alarm)")

    def known_arns(self) -> set[str]:
        """ARNs of resources already listed, built from their type and ID, for exact comparison."""
        p, acct = self.partition, self.account
        forms = {"s3-bucket": f"arn:{p}:s3:::{{}}",
                 "cloudfront-distribution": f"arn:{p}:cloudfront::{acct}:distribution/{{}}",
                 "cloudfront-origin-access-control": f"arn:{p}:cloudfront::{acct}:origin-access-control/{{}}",
                 "cloudfront-cache-policy": f"arn:{p}:cloudfront::{acct}:cache-policy/{{}}",
                 "cloudfront-response-headers-policy": f"arn:{p}:cloudfront::{acct}:response-headers-policy/{{}}",
                 "budget": f"arn:{p}:budgets::{acct}:budget/{{}}"}
        known = set()
        for r in self.resources:
            ident = str(r["id"])
            if ident.startswith("arn:"):
                known.add(ident)
            elif r["type"] in forms:
                known.add(forms[r["type"]].format(ident))
        return known

    def tagged(self):
        known = self.known_arns()
        for region in sorted({self.region, "us-east-1"}):
            res = self.aws.json("resourcegroupstaggingapi", "get-resources", "--region", region, "--tag-filters",
                                f"Key={PROJECT_TAG_KEY},Values={PROJECT_TAG_VALUE}")
            for r in res.get("ResourceTagMappingList", []):
                arn = r["ResourceARN"]
                if arn not in known:
                    self.add("tagged-resource", arn, "uncertain", [f"tag {PROJECT_TAG_KEY}={PROJECT_TAG_VALUE}",
                                                                   "not matched by the specific checks above"],
                             "unknown: investigate", "unknown")
                    known.add(arn)

    def cloudformation(self):
        for region in sorted({self.region, "us-east-1"}):
            stacks = self.aws.json("cloudformation", "list-stacks", "--region", region).get("StackSummaries", [])
            for s in stacks:
                if "wtfa" in s["StackName"].lower() and s.get("StackStatus") != "DELETE_COMPLETE":
                    self.add("cloudformation-stack", f"{region}:{s['StackName']}", "uncertain", ["name contains wtfa"],
                             "cloudformation", "depends on stack")

    def run(self) -> dict:
        for name in ("s3", "cloudfront", "acm", "route53", "iam", "budgets", "monitoring", "cloudformation", "tagged"):
            self.section(name, getattr(self, name))
        return {
            "schema": 1,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "account": self.account,
            "hostname": HOSTNAME,
            "resources": self.resources,
            "preserve": self.preserve,
            "errors": self.errors,
            "coverage_note": ("No single AWS API lists every resource type. Checked: S3, CloudFront (distributions, "
                              "OAC, cache and response headers policies), ACM us-east-1, Route 53 records in the "
                              "parent zone, IAM roles/users/OIDC, Budgets, CloudWatch logs/alarms, CloudFormation and "
                              "the Resource Groups Tagging API. Also review CloudTrail (docs/decommission.md, section 5)."),
            "trust_note": ("Role ownership comes from a structural reading of trust policies (exact provider ARN, "
                           "web-identity action, sub conditions). It is not a full IAM authorization evaluation."),
        }


def main(argv: list[str] | None = None, aws: ReadOnlyAws | None = None) -> int:
    p = argparse.ArgumentParser(description="Read-only WTFA AWS inventory")
    p.add_argument("--account", required=True, help="expected AWS account ID (required)")
    p.add_argument("--zone-id", help="public hosted zone ID of the parent zone")
    p.add_argument("--region", default="us-west-2")
    p.add_argument("--github-sub-prefix", help="immutable OIDC subject prefix repo:OWNER@OWNER_ID/REPO@REPO_ID "
                   "(gh api repos/OWNER/REPO/actions/oidc/customization/sub); without it roles are at most 'likely'")
    p.add_argument("--pretty", action="store_true")
    a = p.parse_args(argv)
    if not ACCOUNT_RE.match(a.account):
        print("--account must be a 12-digit account ID", file=sys.stderr)
        return 2
    if a.github_sub_prefix and not SUB_PREFIX_RE.match(a.github_sub_prefix):
        print("--github-sub-prefix must be the immutable form repo:OWNER@OWNER_ID/REPO@REPO_ID", file=sys.stderr)
        return 2
    aws = aws or ReadOnlyAws()
    identity = aws.json("sts", "get-caller-identity")
    caller = identity.get("Account")
    if str(identity.get("Arn", "")).endswith(":root"):
        print("Refusing to use the AWS account root user. Use temporary, non-root administrative credentials "
              "(docs/operations.md#local-administrative-credentials).", file=sys.stderr)
        return 2
    if caller != a.account:
        print(f"Refusing: credentials are for account {caller}, not {a.account}.", file=sys.stderr)
        return 2
    arn_parts = str(identity.get("Arn", "")).split(":")
    partition = arn_parts[1] if len(arn_parts) > 1 and arn_parts[0] == "arn" and arn_parts[1] else "aws"
    report = Inventory(aws, a.account, a.region, a.zone_id, partition, a.github_sub_prefix).run()
    print(json.dumps(report, indent=2 if a.pretty else None, sort_keys=True))
    print(f"{len(report['resources'])} project resource(s), {len(report['preserve'])} shared/unrelated to preserve, "
          f"{len(report['errors'])} section error(s).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
