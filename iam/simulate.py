#!/usr/bin/env python3
"""Negative and positive permission tests for rendered WTFA policies (read-only IAM policy simulation).

Uses `aws iam simulate-custom-policy`, which evaluates the policy text you pass; it reads nothing from
and changes nothing in the account (the caller needs iam:SimulateCustomPolicy). Resource IDs come from
the rendered files, so it can run before the resources exist.

  python3 iam/simulate.py --rendered ../wtfa-iam-rendered
  python3 iam/simulate.py --rendered ../wtfa-iam-bootstrap --bootstrap
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render import REDIRECT_HOSTNAME, refuse_root_caller  # noqa: E402

ALLOWED = "allowed"


def ctx(names, types, actions):
    entries = []
    for key, vals in (("NormalizedRecordNames", names), ("RecordTypes", types), ("Actions", actions)):
        if vals is not None:
            entries.append({"ContextKeyName": f"route53:ChangeResourceRecordSets{key}",
                            "ContextKeyValues": vals, "ContextKeyType": "stringList"})
    return entries


def tag(key, value, kind="aws:RequestTag"):
    return {"ContextKeyName": f"{kind}/{key}", "ContextKeyValues": [value], "ContextKeyType": "string"}


def cert_ctx(domains, method="DNS", algorithm="RSA_2048", project="wtfa-site"):
    entries = [{"ContextKeyName": "acm:ValidationMethod", "ContextKeyValues": [method], "ContextKeyType": "string"},
               {"ContextKeyName": "acm:KeyAlgorithm", "ContextKeyValues": [algorithm], "ContextKeyType": "string"}]
    if domains is not None:
        entries.append({"ContextKeyName": "acm:DomainNames", "ContextKeyValues": domains, "ContextKeyType": "stringList"})
    if project:
        entries.append(tag("Project", project))
    return entries


def redirect_targets(account: str) -> tuple[str, str, str]:
    """The second hostname, its CloudFront function, and a function that is not this project's."""
    prefix = f"arn:aws:cloudfront::{account}:function/"
    return REDIRECT_HOSTNAME, f"{prefix}wtfa-site-{account}", f"{prefix}another-function"


def bootstrap_cases(p: dict) -> list[tuple[str, str, str, str, list]]:
    acct, zone, host = p["account"], p["zone"], p["host"]
    redirect, function, other_function = redirect_targets(acct)
    zone_arn = f"arn:aws:route53:::hostedzone/{zone}"
    new_dist = f"arn:aws:cloudfront::{acct}:distribution/ENEWDIST000000"
    other_dist = f"arn:aws:cloudfront::{acct}:distribution/EOTHERDIST00000"
    cert = f"arn:aws:acm:us-east-1:{acct}:certificate/00000000-0000-0000-0000-000000000000"
    site, state = p["site_bucket"], p["state_bucket"]
    state_key = f"arn:aws:s3:::{state}/wtfa-site/production.tfstate"
    b, r = "bootstrap", "bootstrap-plan"
    rr = "route53:ChangeResourceRecordSets"
    own = [tag("Project", "wtfa-site", "aws:ResourceTag")]
    return [
        (b, "ALLOW create tagged distribution", "cloudfront:CreateDistribution", "*", [tag("Project", "wtfa-site")]),
        (b, "DENY create untagged distribution", "cloudfront:CreateDistribution", "*", []),
        (b, "DENY create distribution for another project", "cloudfront:CreateDistribution", "*", [tag("Project", "other")]),
        (b, "ALLOW tag new distribution", "cloudfront:TagResource", new_dist, [tag("Project", "wtfa-site")]),
        (b, "DENY tag distribution for another project", "cloudfront:TagResource", other_dist, [tag("Project", "other")]),
        (b, "ALLOW create origin access control", "cloudfront:CreateOriginAccessControl", "*", []),
        (b, "ALLOW create cache policy", "cloudfront:CreateCachePolicy", "*", []),
        (b, "ALLOW create response headers policy", "cloudfront:CreateResponseHeadersPolicy", "*", []),
        (b, "DENY update a project-tagged distribution", "cloudfront:UpdateDistribution", new_dist, own),
        (b, "DENY update another distribution", "cloudfront:UpdateDistribution", other_dist, []),
        (b, "DENY update a cache policy", "cloudfront:UpdateCachePolicy", f"arn:aws:cloudfront::{acct}:cache-policy/x", []),
        (b, "DENY update a response headers policy", "cloudfront:UpdateResponseHeadersPolicy",
         f"arn:aws:cloudfront::{acct}:response-headers-policy/x", []),
        (b, "DENY untag a distribution", "cloudfront:UntagResource", other_dist, []),
        (b, "DENY bootstrap invalidates (publisher's job)", "cloudfront:CreateInvalidation", new_dist, own),
        (b, "DENY invalidate untagged distribution", "cloudfront:CreateInvalidation", other_dist, []),
        (b, "DENY delete a distribution", "cloudfront:DeleteDistribution", new_dist, own),
        (b, "ALLOW request site certificate", "acm:RequestCertificate", "*", cert_ctx([host, redirect])),
        (b, "DENY certificate for another name", "acm:RequestCertificate", "*", cert_ctx(["shop.bermanoc.net"])),
        (b, "DENY certificate with an extra SAN", "acm:RequestCertificate", "*",
         cert_ctx([host, redirect, "bermanoc.net"])),
        (b, "DENY wildcard certificate", "acm:RequestCertificate", "*", cert_ctx(["*.bermanoc.net"])),
        (b, "DENY certificate without domain context", "acm:RequestCertificate", "*", cert_ctx(None)),
        (b, "DENY email-validated certificate", "acm:RequestCertificate", "*", cert_ctx([host], method="EMAIL")),
        (b, "DENY untagged certificate", "acm:RequestCertificate", "*", cert_ctx([host], project=None)),
        (b, "DENY delete a certificate", "acm:DeleteCertificate", cert, []),
        (b, "DENY remove certificate tags", "acm:RemoveTagsFromCertificate", cert, []),
        (b, "ALLOW create website bucket", "s3:CreateBucket", f"arn:aws:s3:::{site}", []),
        (b, "DENY create another bucket", "s3:CreateBucket", "arn:aws:s3:::some-other-bucket", []),
        (b, "ALLOW set website public access block", "s3:PutBucketPublicAccessBlock", f"arn:aws:s3:::{site}", []),
        (b, "DENY change another bucket's public access block", "s3:PutBucketPublicAccessBlock",
         "arn:aws:s3:::some-other-bucket", []),
        (b, "DENY change another bucket's versioning", "s3:PutBucketVersioning", f"arn:aws:s3:::{state}", []),
        (b, "DENY delete website bucket", "s3:DeleteBucket", f"arn:aws:s3:::{site}", []),
        (b, "DENY delete website object versions", "s3:DeleteObjectVersion", f"arn:aws:s3:::{site}/index.html", []),
        (b, "DENY bootstrap writes website content", "s3:PutObject", f"arn:aws:s3:::{site}/index.html", []),
        (b, "ALLOW write state", "s3:PutObject", state_key, []),
        (b, "DENY delete state object", "s3:DeleteObject", state_key, []),
        (b, "ALLOW create site A record", rr, zone_arn, ctx([host], ["A"], ["CREATE"])),
        (b, "ALLOW create ACM validation CNAME", rr, zone_arn, ctx([f"_0123abcd.{host}"], ["CNAME"], ["CREATE"])),
        (b, "ALLOW create redirect A record", rr, zone_arn, ctx([redirect], ["A"], ["CREATE"])),
        (b, "ALLOW create redirect validation CNAME", rr, zone_arn,
         ctx([f"_0123abcd.{redirect}"], ["CNAME"], ["CREATE"])),
        (b, "DENY bootstrap updates the redirect function", "cloudfront:UpdateFunction", function, []),
        (b, "DENY bootstrap deletes the redirect function", "cloudfront:DeleteFunction", function, []),
        (b, "DENY delete site A record", rr, zone_arn, ctx([host], ["A"], ["DELETE"])),
        (b, "DENY apex MX record", rr, zone_arn, ctx(["bermanoc.net"], ["MX"], ["UPSERT"])),
        (b, "DENY request without record context", rr, zone_arn, []),
        (b, "DENY create IAM role", "iam:CreateRole", "*", []),
        (b, "DENY assume another role", "sts:AssumeRole", "*", []),
        (r, "ALLOW bootstrap plan reads a distribution", "cloudfront:GetDistribution", new_dist, []),
        (r, "ALLOW bootstrap plan reads the redirect function", "cloudfront:DescribeFunction", function, []),
        (r, "ALLOW bootstrap plan reads state", "s3:GetObject", state_key, []),
        (r, "DENY bootstrap plan writes state", "s3:PutObject", state_key, []),
        (r, "DENY bootstrap plan creates a distribution", "cloudfront:CreateDistribution", "*", [tag("Project", "wtfa-site")]),
        (r, "DENY bootstrap plan requests a certificate", "acm:RequestCertificate", "*", cert_ctx([host])),
        (r, "DENY bootstrap plan creates the bucket", "s3:CreateBucket", f"arn:aws:s3:::{site}", []),
        (r, "DENY bootstrap plan changes DNS", rr, zone_arn, ctx([host], ["A"], ["UPSERT"])),
    ]


def publish_cases(p: dict) -> list[tuple[str, str, str, str, list]]:
    acct, zone, host = p["account"], p["zone"], p["host"]
    site, state = p["site_bucket"], p["state_bucket"]
    dist = f"arn:aws:cloudfront::{acct}:distribution/ESITEDIST000000"
    other_dist = f"arn:aws:cloudfront::{acct}:distribution/EOTHERDIST00000"
    obj = f"arn:aws:s3:::{site}/index.html"
    own = [tag("Project", "wtfa-site", "aws:ResourceTag")]
    u = "publish"
    return [
        (u, "ALLOW publisher uploads website object", "s3:PutObject", obj, []),
        (u, "ALLOW publisher removes a stale object (version kept)", "s3:DeleteObject", obj, []),
        (u, "ALLOW publisher reads an old version (restore)", "s3:GetObjectVersion", obj, []),
        (u, "ALLOW publisher checks bucket versioning", "s3:GetBucketVersioning", f"arn:aws:s3:::{site}", []),
        (u, "ALLOW publisher finds the distribution", "cloudfront:ListDistributions", "*", []),
        (u, "ALLOW publisher invalidates the project distribution", "cloudfront:CreateInvalidation", dist, own),
        (u, "DENY publisher invalidates an untagged distribution", "cloudfront:CreateInvalidation", other_dist, []),
        (u, "DENY publisher deletes object versions", "s3:DeleteObjectVersion", obj, []),
        (u, "DENY publisher changes lifecycle", "s3:PutLifecycleConfiguration", f"arn:aws:s3:::{site}", []),
        (u, "DENY publisher changes bucket policy", "s3:PutBucketPolicy", f"arn:aws:s3:::{site}", []),
        (u, "DENY publisher suspends versioning", "s3:PutBucketVersioning", f"arn:aws:s3:::{site}", []),
        (u, "DENY publisher writes another bucket", "s3:PutObject", "arn:aws:s3:::some-other-bucket/index.html", []),
        (u, "DENY publisher reads Terraform state", "s3:GetObject", f"arn:aws:s3:::{state}/wtfa-site/production.tfstate", []),
        (u, "DENY publisher writes Terraform state", "s3:PutObject", f"arn:aws:s3:::{state}/wtfa-site/production.tfstate", []),
        (u, "DENY publisher updates the distribution", "cloudfront:UpdateDistribution", dist, own),
        (u, "DENY publisher tags a distribution", "cloudfront:TagResource", other_dist, [tag("Project", "wtfa-site")]),
        (u, "DENY publisher changes DNS", "route53:ChangeResourceRecordSets", f"arn:aws:route53:::hostedzone/{zone}",
         ctx([host], ["A"], ["UPSERT"])),
        (u, "DENY publisher requests a certificate", "acm:RequestCertificate", "*", cert_ctx([host])),
        (u, "DENY publisher creates IAM role", "iam:CreateRole", "*", []),
    ]


def region(name):
    return [{"ContextKeyName": "aws:RequestedRegion", "ContextKeyValues": [name], "ContextKeyType": "string"}]


def stats_cases(p: dict) -> list[tuple[str, str, str, str, list]]:
    """The website statistics role (docs/website-statistics.md): metric reads in us-east-1, nothing else."""
    acct, site, state = p["account"], p["site_bucket"], p["state_bucket"]
    u = "stats"
    return [
        (u, "ALLOW statistics role reads metrics in us-east-1", "cloudwatch:GetMetricData", "*", region("us-east-1")),
        (u, "DENY statistics role reads metrics in another region", "cloudwatch:GetMetricData", "*", region("us-west-2")),
        (u, "DENY statistics role uses GetMetricStatistics", "cloudwatch:GetMetricStatistics", "*", region("us-east-1")),
        (u, "DENY statistics role lists metrics", "cloudwatch:ListMetrics", "*", region("us-east-1")),
        (u, "DENY statistics role writes metrics", "cloudwatch:PutMetricData", "*", region("us-east-1")),
        (u, "DENY statistics role changes alarms", "cloudwatch:PutMetricAlarm", "*", region("us-east-1")),
        (u, "DENY statistics role reads logs", "logs:GetLogEvents", "*", region("us-east-1")),
        (u, "DENY statistics role reads website objects", "s3:GetObject", f"arn:aws:s3:::{site}/index.html", []),
        (u, "DENY statistics role reads Terraform state", "s3:GetObject",
         f"arn:aws:s3:::{state}/wtfa-site/production.tfstate", []),
        (u, "DENY statistics role reads distribution config", "cloudfront:GetDistributionConfig",
         f"arn:aws:cloudfront::{acct}:distribution/ESITEDIST000000", []),
        (u, "DENY statistics role invalidates", "cloudfront:CreateInvalidation",
         f"arn:aws:cloudfront::{acct}:distribution/ESITEDIST000000", []),
        (u, "DENY statistics role creates IAM role", "iam:CreateRole", "*", []),
        (u, "DENY statistics role assumes another role", "sts:AssumeRole", "*", []),
    ]


def bootstrap_params(rendered: Path) -> dict:
    doc = json.loads((rendered / "bootstrap-deploy-policy.json").read_text())
    text = json.dumps(doc)
    host = next(s for s in doc["Statement"] if s["Sid"] == "DnsSiteAliasRecordsOnly")[
        "Condition"]["ForAllValues:StringEquals"]["route53:ChangeResourceRecordSetsNormalizedRecordNames"][0]
    return {"account": re.search(r"arn:aws:cloudfront::(\d{12}):", text).group(1),
            "zone": re.search(r"hostedzone/(Z[A-Z0-9]+)", text).group(1),
            "state_bucket": re.search(r"arn:aws:s3:::(wtfa-tfstate-[^/\"]+)", text).group(1),
            "site_bucket": re.search(r"arn:aws:s3:::(wtfa-site-[^/\"]+)", text).group(1), "host": host}


def cases(p: dict) -> list[tuple[str, str, str, str, list]]:
    """(policy, description, action, resource, context) -> expected decision is in the description prefix."""
    acct, zone, host = p["account"], p["zone"], p["host"]
    redirect, function, other_function = redirect_targets(acct)
    zone_arn = f"arn:aws:route53:::hostedzone/{zone}"
    other_zone = "arn:aws:route53:::hostedzone/ZOTHERZONE00000"
    dist = f"arn:aws:cloudfront::{acct}:distribution/{p['distribution']}"
    other_dist = f"arn:aws:cloudfront::{acct}:distribution/EOTHERDIST00000"
    site, state = p["site_bucket"], p["state_bucket"]
    state_key = f"arn:aws:s3:::{state}/wtfa-site/production.tfstate"
    lock_key = state_key + ".tflock"
    cert = p["certificate"]
    d, r = "deploy", "plan"
    rr = "route53:ChangeResourceRecordSets"
    return [
        (d, "ALLOW upsert site A record", rr, zone_arn, ctx([host], ["A"], ["UPSERT"])),
        (d, "ALLOW create site AAAA record", rr, zone_arn, ctx([host], ["AAAA"], ["CREATE"])),
        (d, "ALLOW create ACM validation CNAME", rr, zone_arn, ctx([f"_0123abcd.{host}"], ["CNAME"], ["CREATE"])),
        (d, "ALLOW upsert redirect A record", rr, zone_arn, ctx([redirect], ["A"], ["UPSERT"])),
        (d, "ALLOW create redirect validation CNAME", rr, zone_arn,
         ctx([f"_0123abcd.{redirect}"], ["CNAME"], ["CREATE"])),
        (d, "DENY delete redirect A record", rr, zone_arn, ctx([redirect], ["A"], ["DELETE"])),
        (d, "DENY CNAME at the redirect name", rr, zone_arn, ctx([redirect], ["CNAME"], ["CREATE"])),
        (d, "ALLOW update the redirect function", "cloudfront:UpdateFunction", function, []),
        (d, "ALLOW publish the redirect function", "cloudfront:PublishFunction", function, []),
        (d, "DENY update another function", "cloudfront:UpdateFunction", other_function, []),
        (d, "DENY delete the redirect function", "cloudfront:DeleteFunction", function, []),
        (d, "DENY create a function", "cloudfront:CreateFunction", "*", []),
        (d, "DENY delete site A record", rr, zone_arn, ctx([host], ["A"], ["DELETE"])),
        (d, "DENY apex MX record", rr, zone_arn, ctx(["bermanoc.net"], ["MX"], ["UPSERT"])),
        (d, "DENY apex NS record", rr, zone_arn, ctx(["bermanoc.net"], ["NS"], ["UPSERT"])),
        (d, "DENY apex SOA record", rr, zone_arn, ctx(["bermanoc.net"], ["SOA"], ["UPSERT"])),
        (d, "DENY apex A record", rr, zone_arn, ctx(["bermanoc.net"], ["A"], ["UPSERT"])),
        (d, "DENY unrelated subdomain A record", rr, zone_arn, ctx(["www.bermanoc.net"], ["A"], ["CREATE"])),
        (d, "DENY wildcard record", rr, zone_arn, ctx(["\\052.bermanoc.net"], ["A"], ["CREATE"])),
        (d, "DENY wildcard under the site", rr, zone_arn, ctx([f"\\052.{host}"], ["A"], ["CREATE"])),
        (d, "DENY CNAME at the site name", rr, zone_arn, ctx([host], ["CNAME"], ["CREATE"])),
        (d, "DENY TXT on validation name", rr, zone_arn, ctx([f"_0123abcd.{host}"], ["TXT"], ["CREATE"])),
        (d, "DENY batch mixing site and other names", rr, zone_arn, ctx([host, "www.bermanoc.net"], ["A"], ["UPSERT"])),
        (d, "DENY request without record context", rr, zone_arn, []),
        (d, "DENY site record in another zone", rr, other_zone, ctx([host], ["A"], ["UPSERT"])),
        (d, "ALLOW update own distribution", "cloudfront:UpdateDistribution", dist, []),
        (d, "DENY deploy role invalidates (publisher's job)", "cloudfront:CreateInvalidation", dist, []),
        (d, "DENY update another distribution", "cloudfront:UpdateDistribution", other_dist, []),
        (d, "DENY invalidate another distribution", "cloudfront:CreateInvalidation", other_dist, []),
        (d, "DENY delete own distribution", "cloudfront:DeleteDistribution", dist, []),
        (d, "DENY create a distribution", "cloudfront:CreateDistribution", "*", []),
        (d, "DENY delete own certificate", "acm:DeleteCertificate", cert, []),
        (d, "DENY request a certificate", "acm:RequestCertificate", "*", []),
        (d, "DENY deploy role writes website content", "s3:PutObject", f"arn:aws:s3:::{site}/index.html", []),
        (d, "DENY deploy role deletes website content", "s3:DeleteObject", f"arn:aws:s3:::{site}/index.html", []),
        (d, "DENY change website lifecycle (expiry could erase rollback history)", "s3:PutLifecycleConfiguration",
         f"arn:aws:s3:::{site}", []),
        (d, "DENY change website bucket policy", "s3:PutBucketPolicy", f"arn:aws:s3:::{site}", []),
        (d, "ALLOW change website encryption settings", "s3:PutEncryptionConfiguration", f"arn:aws:s3:::{site}", []),
        (d, "DENY write to another bucket", "s3:PutObject", "arn:aws:s3:::some-other-bucket/index.html", []),
        (d, "DENY delete website bucket", "s3:DeleteBucket", f"arn:aws:s3:::{site}", []),
        (d, "DENY delete website object versions", "s3:DeleteObjectVersion", f"arn:aws:s3:::{site}/index.html", []),
        (d, "DENY disable website public access block", "s3:PutBucketPublicAccessBlock", f"arn:aws:s3:::{site}", []),
        (d, "DENY suspend website versioning", "s3:PutBucketVersioning", f"arn:aws:s3:::{site}", []),
        (d, "ALLOW write state", "s3:PutObject", state_key, []),
        (d, "ALLOW release state lock", "s3:DeleteObject", lock_key, []),
        (d, "DENY delete state object", "s3:DeleteObject", state_key, []),
        (d, "DENY delete state versions", "s3:DeleteObjectVersion", state_key, []),
        (d, "DENY delete state bucket", "s3:DeleteBucket", f"arn:aws:s3:::{state}", []),
        (d, "DENY read other state keys", "s3:GetObject", f"arn:aws:s3:::{state}/other/project.tfstate", []),
        (d, "DENY create IAM role", "iam:CreateRole", "*", []),
        (d, "DENY pass role", "iam:PassRole", "*", []),
        (d, "DENY assume another role", "sts:AssumeRole", "*", []),
        (r, "ALLOW plan reads distribution", "cloudfront:GetDistribution", dist, []),
        (r, "ALLOW plan reads state", "s3:GetObject", state_key, []),
        (r, "ALLOW plan takes state lock", "s3:PutObject", lock_key, []),
        (r, "DENY plan writes state", "s3:PutObject", state_key, []),
        (r, "ALLOW plan reads the redirect function", "cloudfront:DescribeFunction", function, []),
        (r, "DENY plan updates the redirect function", "cloudfront:UpdateFunction", function, []),
        (r, "DENY plan updates distribution", "cloudfront:UpdateDistribution", dist, []),
        (r, "DENY plan changes DNS", rr, zone_arn, ctx([host], ["A"], ["UPSERT"])),
        (r, "DENY plan publishes objects", "s3:PutObject", f"arn:aws:s3:::{site}/index.html", []),
        (r, "DENY plan reads website objects", "s3:GetObject", f"arn:aws:s3:::{site}/index.html", []),
    ]


def params(rendered: Path) -> dict:
    deploy = json.loads((rendered / "deploy-policy.json").read_text())
    text = json.dumps(deploy)
    acct = re.search(r"arn:aws:cloudfront::(\d{12}):distribution/([A-Z0-9]+)", text)
    zone = re.search(r"hostedzone/(Z[A-Z0-9]+)", text).group(1)
    cert = re.search(r"arn:aws:acm:us-east-1:\d{12}:certificate/[0-9a-f-]+", text).group(0)
    state = re.search(r"arn:aws:s3:::(wtfa-tfstate-[^/\"]+)", text).group(1)
    site = re.search(r"arn:aws:s3:::(wtfa-site-[^/\"]+)", text).group(1)
    host = next(s for s in deploy["Statement"] if s["Sid"] == "DnsSiteAliasRecordsOnly")[
        "Condition"]["ForAllValues:StringEquals"]["route53:ChangeResourceRecordSetsNormalizedRecordNames"][0]
    return {"account": acct.group(1), "distribution": acct.group(2), "zone": zone, "certificate": cert,
            "state_bucket": state, "site_bucket": site, "host": host}


def simulate(policy_text: str, action: str, resource: str, context: list) -> str:
    body = {"PolicyInputList": [policy_text], "ActionNames": [action], "ResourceArns": [resource]}
    if context:
        body["ContextEntries"] = context
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(body, fh)
        path = fh.name
    out = subprocess.run(["aws", "iam", "simulate-custom-policy", "--cli-input-json", f"file://{path}",
                          "--query", "EvaluationResults[0].EvalDecision", "--output", "text"],
                         capture_output=True, text=True)
    Path(path).unlink(missing_ok=True)
    if out.returncode != 0:
        raise SystemExit(f"simulation failed: {out.stderr.strip()}")
    return out.stdout.strip()


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--rendered", required=True)
    p.add_argument("--bootstrap", action="store_true", help="test the one-time bootstrap policies")
    a = p.parse_args(argv)
    print(f"AWS caller: {refuse_root_caller()}")
    rendered = Path(a.rendered)
    if a.bootstrap:
        policies = {"bootstrap": (rendered / "bootstrap-deploy-policy.json").read_text(),
                    "bootstrap-plan": (rendered / "bootstrap-plan-policy.json").read_text()}
        p = bootstrap_params(rendered)
        selected = bootstrap_cases(p)
    else:
        policies = {"deploy": (rendered / "deploy-policy.json").read_text(),
                    "plan": (rendered / "plan-policy.json").read_text()}
        p = params(rendered)
        selected = cases(p)
    policies["publish"] = (rendered / "publish-policy.json").read_text()
    selected += publish_cases(p)
    stats = rendered / "stats-policy.json"
    if stats.exists():
        policies["stats"] = stats.read_text()
        selected += stats_cases(p)
    failures = 0
    for role, desc, action, resource, context in selected:
        decision = simulate(policies[role], action, resource, context)
        want_allow = desc.startswith("ALLOW")
        ok = (decision == ALLOWED) == want_allow
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'}  [{role}] {desc}: {decision}")
    print(f"\n{failures} unexpected decision(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
