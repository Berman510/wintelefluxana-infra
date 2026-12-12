#!/usr/bin/env python3
"""Read-only inventory of AWS resources created (or possibly created) by this project.

For discovery before decommissioning and for verification afterwards (docs/decommission.md). It never
creates, changes or deletes anything: every AWS call goes through ReadOnlyAws, which refuses any operation
that is not get-/list-/describe-/head-. It does not read Terraform state contents or website objects, and
prints no credentials. Ownership is reported with its evidence; it is never decided from a name alone.

Usage: scripts/inventory-aws.sh --account 123456789012 [--zone-id Z...] [--region us-west-2] [--pretty]
Exit status: 0 = ran; 2 = account mismatch or bad arguments.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from wtfa_common import ACCOUNT_RE, HOSTNAME, PROJECT_TAG_KEY, PROJECT_TAG_VALUE, ZONE_NAME, Aws, AwsError

READ_ONLY_PREFIXES = ("get-", "list-", "describe-", "head-")
NAME_PREFIXES = ("wtfa-site", "wtfa-tfstate")
ACM_KEY_TYPES = "keyTypes=RSA_1024,RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1,EC_secp521r1"


class ReadOnlyAws(Aws):
    def run(self, *args: str) -> str:
        op = args[1] if len(args) > 1 else ""
        if not op.startswith(READ_ONLY_PREFIXES):
            raise PermissionError(f"inventory is read-only; refused aws {' '.join(args[:2])}")
        return super().run(*args)


class Inventory:
    def __init__(self, aws: ReadOnlyAws, account: str, region: str, zone_id: str | None):
        self.aws, self.account, self.region, self.zone_id = aws, account, region, zone_id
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
            expected = {f"wtfa-site-{self.account}-", f"wtfa-tfstate-{self.account}-"}
            ev.append("name includes this account ID" if any(name.startswith(p) for p in expected) else "name lacks account ID")
            confirmed = tags.get(PROJECT_TAG_KEY) == PROJECT_TAG_VALUE and any(name.startswith(p) for p in expected)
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
    def cloudfront(self):
        items = self.aws.json("cloudfront", "list-distributions").get("DistributionList", {}).get("Items") or []
        for d in items:
            aliases = d.get("Aliases", {}).get("Items") or []
            origins = [o.get("DomainName", "") for o in d.get("Origins", {}).get("Items") or []]
            ev = []
            if HOSTNAME in aliases:
                ev.append(f"alias {HOSTNAME}")
            if any(o.startswith(f"wtfa-site-{self.account}-") for o in origins):
                ev.append("origin is the wtfa-site bucket")
            if "WTFA" in (d.get("Comment") or ""):
                ev.append("comment mentions WTFA")
            if ev:
                own = "confirmed" if HOSTNAME in aliases and len(ev) >= 2 else "uncertain"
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
            ev = [f"domain {HOSTNAME}"] + (["no other names"] if sans in ([], [HOSTNAME]) else [f"other names {sans}"])
            self.add("acm-certificate", arn, "confirmed" if sans in ([], [HOSTNAME]) else "uncertain", ev,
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
            if name == HOSTNAME or name.endswith("." + HOSTNAME):
                validation = name.startswith("_") and r["Type"] == "CNAME"
                own = "confirmed" if (name == HOSTNAME and r["Type"] in ("A", "AAAA") and "AliasTarget" in r) or validation else "uncertain"
                target = r.get("AliasTarget", {}).get("DNSName") or [v["Value"] for v in r.get("ResourceRecords", [])]
                self.add("route53-record", f"{zone_id}/{r['Name']}/{r['Type']}", own,
                         [f"name under {HOSTNAME}", "ACM validation CNAME" if validation else f"type {r['Type']}"],
                         "terraform", "no (alias queries to CloudFront are free)", target=target)

    # --- IAM / OIDC ---------------------------------------------------------------------------------
    def iam(self):
        roles = self.aws.json("iam", "list-roles").get("Roles", [])
        github_trusting = []
        for role in roles:
            doc = json.dumps(role.get("AssumeRolePolicyDocument", {}))
            if "token.actions.githubusercontent.com" in doc:
                github_trusting.append(role["RoleName"])
            ev = []
            if role["RoleName"].startswith("wtfa-site-"):
                ev.append("name prefix wtfa-site-")
            if "wintelefluxana-infra" in doc:
                ev.append("trust policy names Berman510/wintelefluxana-infra")
            if ev:
                inline = self.aws.json("iam", "list-role-policies", "--role-name", role["RoleName"]).get("PolicyNames", [])
                attached = [p["PolicyArn"] for p in self.aws.json("iam", "list-attached-role-policies", "--role-name",
                                                                  role["RoleName"]).get("AttachedPolicies", [])]
                self.add("iam-role", role["Arn"], "confirmed" if len(ev) == 2 else "uncertain", ev, "manual (iam/README.md)",
                         "no", inline_policies=inline, attached_policies=attached)
        for user in self.aws.json("iam", "list-users").get("Users", []):
            if user["UserName"].startswith(("wtfa", "wintelefluxana")):
                keys = self.aws.json("iam", "list-access-keys", "--user-name", user["UserName"]).get("AccessKeyMetadata", [])
                self.add("iam-user", user["Arn"], "uncertain", ["name prefix"], "manual", "no",
                         access_keys=[f"...{k['AccessKeyId'][-4:]} ({k['Status']})" for k in keys])
        for p in self.aws.json("iam", "list-open-id-connect-providers").get("OpenIDConnectProviderList", []):
            arn = p["Arn"]
            if not arn.endswith("/token.actions.githubusercontent.com"):
                continue
            others = [r for r in github_trusting if not r.startswith("wtfa-site-")]
            if others:
                self.keep("iam-oidc-provider", arn, f"shared: also trusted by {', '.join(sorted(others))}")
            else:
                self.add("iam-oidc-provider", arn, "uncertain",
                         ["only wtfa-site-* roles trust it in this account",
                          "may have existed before this project; confirm with CloudTrail CreateOpenIDConnectProvider"],
                         "manual", "no", trusted_by=sorted(github_trusting))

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

    def tagged(self):
        known = json.dumps(self.resources)
        for region in sorted({self.region, "us-east-1"}):
            res = self.aws.json("resourcegroupstaggingapi", "get-resources", "--region", region, "--tag-filters",
                                f"Key={PROJECT_TAG_KEY},Values={PROJECT_TAG_VALUE}")
            for r in res.get("ResourceTagMappingList", []):
                arn = r["ResourceARN"]
                ident = arn.split(":")[-1].split("/")[-1]
                if ident not in known:
                    self.add("tagged-resource", arn, "uncertain", [f"tag {PROJECT_TAG_KEY}={PROJECT_TAG_VALUE}",
                                                                   "not matched by the specific checks above"],
                             "unknown: investigate", "unknown")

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
        }


def main(argv: list[str] | None = None, aws: ReadOnlyAws | None = None) -> int:
    p = argparse.ArgumentParser(description="Read-only WTFA AWS inventory")
    p.add_argument("--account", required=True, help="expected AWS account ID (required)")
    p.add_argument("--zone-id", help="public hosted zone ID of the parent zone")
    p.add_argument("--region", default="us-west-2")
    p.add_argument("--pretty", action="store_true")
    a = p.parse_args(argv)
    if not ACCOUNT_RE.match(a.account):
        print("--account must be a 12-digit account ID", file=sys.stderr)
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
    report = Inventory(aws, a.account, a.region, a.zone_id).run()
    print(json.dumps(report, indent=2 if a.pretty else None, sort_keys=True))
    print(f"{len(report['resources'])} project resource(s), {len(report['preserve'])} shared/unrelated to preserve, "
          f"{len(report['errors'])} section error(s).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
