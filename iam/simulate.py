#!/usr/bin/env python3
"""Negative and positive permission tests for rendered WTFA policies (read-only IAM policy simulation).

Uses `aws iam simulate-custom-policy`, which evaluates the policy text you pass; it reads nothing from
and changes nothing in the account (the caller needs iam:SimulateCustomPolicy). Resource IDs come from
the rendered files, so it can run before the resources exist.

  python3 iam/simulate.py --rendered ../wtfa-iam-rendered
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ALLOWED = "allowed"


def ctx(names, types, actions):
    entries = []
    for key, vals in (("NormalizedRecordNames", names), ("RecordTypes", types), ("Actions", actions)):
        if vals is not None:
            entries.append({"ContextKeyName": f"route53:ChangeResourceRecordSets{key}",
                            "ContextKeyValues": vals, "ContextKeyType": "stringList"})
    return entries


def cases(p: dict) -> list[tuple[str, str, str, str, list]]:
    """(policy, description, action, resource, context) -> expected decision is in the description prefix."""
    acct, zone, host = p["account"], p["zone"], p["host"]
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
        (d, "ALLOW invalidate own distribution", "cloudfront:CreateInvalidation", dist, []),
        (d, "DENY update another distribution", "cloudfront:UpdateDistribution", other_dist, []),
        (d, "DENY invalidate another distribution", "cloudfront:CreateInvalidation", other_dist, []),
        (d, "DENY delete own distribution", "cloudfront:DeleteDistribution", dist, []),
        (d, "DENY create a distribution", "cloudfront:CreateDistribution", "*", []),
        (d, "DENY delete own certificate", "acm:DeleteCertificate", cert, []),
        (d, "DENY request a certificate", "acm:RequestCertificate", "*", []),
        (d, "ALLOW publish website object", "s3:PutObject", f"arn:aws:s3:::{site}/index.html", []),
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
    a = p.parse_args(argv)
    rendered = Path(a.rendered)
    policies = {"deploy": (rendered / "deploy-policy.json").read_text(),
                "plan": (rendered / "plan-policy.json").read_text()}
    failures = 0
    for role, desc, action, resource, context in cases(params(rendered)):
        decision = simulate(policies[role], action, resource, context)
        want_allow = desc.startswith("ALLOW")
        ok = (decision == ALLOWED) == want_allow
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'}  [{role}] {desc}: {decision}")
    print(f"\n{failures} unexpected decision(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
