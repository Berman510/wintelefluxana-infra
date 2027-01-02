#!/usr/bin/env python3
"""Render the IAM templates in this directory with real identifiers, outside the repository.

Rendered files contain account and resource IDs (not secrets) and are never meant to be committed, so the
output directory must be outside this repository. Nothing is applied to AWS; see iam/README.md.

Before the first deployment (no resource IDs yet), render the one-time bootstrap policies:

  python3 iam/render.py --bootstrap --out ../wtfa-iam-bootstrap --account ACCOUNT_ID --zone-id ZONE_ID \
      --region us-west-2 --github-sub-prefix "repo:OWNER@OWNER_ID/REPO@REPO_ID" [--validate]

After the first deployment, render the steady-state policies pinned to the created resources:

  terraform -chdir=infra output -json > ../wtfa-outputs.json
  python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json \
      --region us-west-2 --github-sub-prefix "repo:OWNER@OWNER_ID/REPO@REPO_ID" [--validate]
"""
from __future__ import annotations

import argparse
import json
import re
import string
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "scripts"))
from wtfa_common import (ACCOUNT_RE, HOSTNAME, REDIRECT_HOSTNAME, REGION_RE, ZONE_ID_RE,  # noqa: E402
                         site_bucket_name, state_bucket_name)

OUTPUTS = {
    "trust-plan.json": ("trust-policy.json.tmpl", {"ENVIRONMENT": "production-plan"}),
    "trust-deploy.json": ("trust-policy.json.tmpl", {"ENVIRONMENT": "production"}),
    "trust-publish.json": ("trust-policy.json.tmpl", {"ENVIRONMENT": "production-publish"}),
    "plan-policy.json": ("plan-policy.json.tmpl", {}),
    "publish-policy.json": ("publish-policy.json.tmpl", {}),
    "deploy-policy.json": ("deploy-policy.json.tmpl", {}),
    "state-bucket-policy.json": ("state-bucket-policy.json.tmpl", {}),
    # Proposed, not applied: the read-only role for the website statistics workflow (docs/website-statistics.md).
    "trust-stats.json": ("trust-policy.json.tmpl", {"ENVIRONMENT": "site-stats"}),
    "stats-policy.json": ("stats-policy.json.tmpl", {}),
}
BOOTSTRAP_OUTPUTS = {
    "trust-plan.json": OUTPUTS["trust-plan.json"],
    "trust-deploy.json": OUTPUTS["trust-deploy.json"],
    "trust-publish.json": OUTPUTS["trust-publish.json"],
    "publish-policy.json": OUTPUTS["publish-policy.json"],
    "bootstrap-plan-policy.json": ("bootstrap-plan-policy.json.tmpl", {}),
    "bootstrap-deploy-policy.json": ("bootstrap-deploy-policy.json.tmpl", {}),
    "state-bucket-policy.json": OUTPUTS["state-bucket-policy.json"],
}
PINNED_IDS = ("DISTRIBUTION_ID", "OAC_ID", "CACHE_POLICY_ID", "RESPONSE_HEADERS_POLICY_ID", "CERTIFICATE_ARN")
POLICY_TYPES = {"bootstrap-plan-policy.json": ("IDENTITY_POLICY", None),
                "bootstrap-deploy-policy.json": ("IDENTITY_POLICY", None),
"trust-plan.json": ("RESOURCE_POLICY", "AWS::IAM::AssumeRolePolicyDocument"),
                "trust-deploy.json": ("RESOURCE_POLICY", "AWS::IAM::AssumeRolePolicyDocument"),
                "trust-publish.json": ("RESOURCE_POLICY", "AWS::IAM::AssumeRolePolicyDocument"),
                "publish-policy.json": ("IDENTITY_POLICY", None),
                "trust-stats.json": ("RESOURCE_POLICY", "AWS::IAM::AssumeRolePolicyDocument"),
                "stats-policy.json": ("IDENTITY_POLICY", None),
                "plan-policy.json": ("IDENTITY_POLICY", None), "deploy-policy.json": ("IDENTITY_POLICY", None),
                "state-bucket-policy.json": ("RESOURCE_POLICY", "AWS::S3::Bucket")}


def values_from(args) -> dict:
    tf = {}
    if args.terraform_outputs:
        raw = json.loads(Path(args.terraform_outputs).read_text(encoding="utf-8"))
        tf = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in raw.items()}
    account = args.account or tf.get("account_id")
    v = {
        "ACCOUNT_ID": account,
        "REGION": args.region,
        "HOSTNAME": HOSTNAME,
        "REDIRECT_HOSTNAME": REDIRECT_HOSTNAME,
        "GITHUB_SUB_PREFIX": args.github_sub_prefix,
        "ZONE_ID": args.zone_id or tf.get("hosted_zone_id"),
        "DISTRIBUTION_ID": args.distribution_id or tf.get("distribution_id"),
        "OAC_ID": args.oac_id or tf.get("origin_access_control_id"),
        "CACHE_POLICY_ID": args.cache_policy_id or tf.get("cache_policy_id"),
        "RESPONSE_HEADERS_POLICY_ID": args.response_headers_policy_id or tf.get("response_headers_policy_id"),
        "CERTIFICATE_ARN": args.certificate_arn or tf.get("certificate_arn"),
    }
    if getattr(args, "bootstrap", False):
        for k in PINNED_IDS:
            v.pop(k)
    missing = [k for k, x in v.items() if not x]
    if missing:
        sys.exit("Missing values: " + ", ".join(missing))
    if not ACCOUNT_RE.match(account) or not REGION_RE.match(args.region) or not ZONE_ID_RE.match(v["ZONE_ID"]):
        sys.exit("Account, region or zone ID is malformed.")
    if not re.fullmatch(r"repo:[A-Za-z0-9-]+@[0-9]+/[A-Za-z0-9._-]+@[0-9]+", v["GITHUB_SUB_PREFIX"]):
        sys.exit("--github-sub-prefix must be the immutable form repo:OWNER@OWNER_ID/REPO@REPO_ID "
                 "(gh api repos/OWNER/REPO/actions/oidc/customization/sub -> sub_claim_prefix).")
    if "CERTIFICATE_ARN" in v and not re.fullmatch(rf"arn:aws:acm:us-east-1:{account}:certificate/[0-9a-f-]+",
                                                    v["CERTIFICATE_ARN"]):
        sys.exit("Certificate ARN must be a us-east-1 certificate in the same account.")
    v["STATE_BUCKET"] = state_bucket_name(account, args.state_region or args.region)
    v["SITE_BUCKET"] = site_bucket_name(account, args.region)
    return v


def render(values: dict, bootstrap: bool = False) -> dict[str, str]:
    rendered = {}
    for name, (template, extra) in (BOOTSTRAP_OUTPUTS if bootstrap else OUTPUTS).items():
        text = string.Template((HERE / template).read_text(encoding="utf-8")).substitute({**values, **extra})
        json.loads(text)  # must be valid JSON
        if "${" in text:
            raise SystemExit(f"{name}: unrendered placeholder remains")
        rendered[name] = text
    return rendered



ROOT_REFUSAL = "Refusing to use the AWS account root user. Use temporary, non-root administrative credentials (docs/operations.md#local-administrative-credentials)."


def refuse_root_caller(run=subprocess.run) -> str:
    """The caller's ARN; exits if it is the account root user (never use root credentials for these checks)."""
    res = run(["aws", "sts", "get-caller-identity", "--query", "Arn", "--output", "text"],
              capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f"Cannot identify the AWS caller: {res.stderr.strip()}")
    arn = res.stdout.strip()
    if arn.endswith(":root"):
        sys.exit(ROOT_REFUSAL)
    return arn


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Render WTFA IAM policies (no AWS changes).")
    p.add_argument("--out", required=True)
    p.add_argument("--terraform-outputs")
    p.add_argument("--account")
    p.add_argument("--region", required=True)
    p.add_argument("--state-region")
    p.add_argument("--zone-id")
    p.add_argument("--github-sub-prefix", required=True)
    p.add_argument("--distribution-id")
    p.add_argument("--oac-id")
    p.add_argument("--cache-policy-id")
    p.add_argument("--response-headers-policy-id")
    p.add_argument("--certificate-arn")
    p.add_argument("--bootstrap", action="store_true",
                   help="render the one-time policies for the first deployment (no resource IDs needed)")
    p.add_argument("--validate", action="store_true", help="run IAM Access Analyzer validate-policy (read-only)")
    a = p.parse_args(argv)
    out = Path(a.out).resolve()
    if out == REPO or REPO in out.parents:
        sys.exit("--out must be outside the repository (rendered policies are never committed).")
    out.mkdir(parents=True, exist_ok=True)
    if a.validate:
        print(f"AWS caller: {refuse_root_caller()}")
    failed = False
    for name, text in render(values_from(a), a.bootstrap).items():
        (out / name).write_text(text, encoding="utf-8")
        print(f"wrote {out / name}")
        if a.validate:
            ptype, rtype = POLICY_TYPES[name]
            cmd = ["aws", "accessanalyzer", "validate-policy", "--policy-type", ptype, "--policy-document",
                   text, "--query", "findings[].[findingType,issueCode,learnMoreLink]", "--output", "text"]
            if rtype:
                cmd[5:5] = ["--validate-policy-resource-type", rtype]
            res = subprocess.run(cmd, capture_output=True, text=True)
            findings = res.stdout.strip()
            print(f"  Access Analyzer: {findings or 'no findings'}" if res.returncode == 0 else f"  {res.stderr.strip()}")
            failed |= res.returncode != 0 or any(f.startswith(("ERROR", "SECURITY_WARNING")) for f in findings.splitlines())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
