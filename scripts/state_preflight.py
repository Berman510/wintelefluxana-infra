#!/usr/bin/env python3
"""Fail closed unless the Terraform state bucket is the intended, protected bucket.

Read-only: it never repairs or changes the bucket. Run before every credentialed `terraform init`.
Settings (environment): AWS_ACCOUNT_ID, TF_STATE_BUCKET, TF_STATE_REGION.
"""
from __future__ import annotations

import json
import os
import sys

from wtfa_common import (Aws, AwsError, GuardError, require, require_env, state_bucket_name,
                         validate_identity_settings)

# Deleting state history must be denied to everyone by the bucket policy (see iam/state-bucket-policy.json.tmpl).
# Each action is checked against the resource it actually applies to: bucket-level actions are authorised on the
# bucket ARN, object-version deletion on object ARNs. A Deny on the wrong resource does not protect anything.
REQUIRED_BUCKET_DENIES = {"s3:DeleteBucket", "s3:PutBucketVersioning", "s3:PutLifecycleConfiguration"}
REQUIRED_OBJECT_DENIES = {"s3:DeleteObjectVersion"}
REQUIRED_DENIED_ACTIONS = REQUIRED_BUCKET_DENIES | REQUIRED_OBJECT_DENIES
EVERYONE = ("*", {"AWS": "*"})


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _principals(principal) -> list[str]:
    """Flatten a policy Principal into strings; '*' for everyone."""
    if principal in EVERYONE:
        return ["*"]
    if isinstance(principal, dict):
        return [f"{kind}:{v}" for kind, vals in principal.items() for v in _as_list(vals)]
    return [f"?:{principal}"]


def _in_account(entry: str, account: str) -> bool:
    kind, _, value = entry.partition(":")
    return kind == "AWS" and (value == account or value.startswith(f"arn:aws:iam::{account}:"))


def _action_matches(pattern: str, action: str) -> bool:
    if pattern == "s3:*":
        return True
    if pattern.endswith("*"):
        return action.startswith(pattern[:-1])
    return pattern == action


def check_policy(policy: dict, bucket: str, account: str = "") -> None:
    bucket_arn, objects_arn = f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"
    tls_ok = False
    denied_on: dict[str, set[str]] = {bucket_arn: set(), objects_arn: set()}
    for st in _as_list(policy.get("Statement")):
        effect = st.get("Effect")
        require("NotPrincipal" not in st and "NotAction" not in st and "NotResource" not in st,
                f"State bucket policy statement {st.get('Sid', '?')} uses NotPrincipal/NotAction/NotResource; "
                "it cannot be verified.")
        principal = st.get("Principal")
        actions = _as_list(st.get("Action"))
        resources = set(_as_list(st.get("Resource")))
        cond = st.get("Condition") or {}
        if effect == "Allow":
            # Access comes from IAM policies in this account; the bucket policy may grant nothing to anyone else.
            outside = [p for p in _principals(principal) if not (account and _in_account(p, account))]
            require(not outside, f"State bucket policy allows principals outside account {account or '?'}: "
                                 + ", ".join(outside))
            continue
        if effect != "Deny" or principal not in EVERYONE:
            continue
        if (cond.get("Bool", {}).get("aws:SecureTransport") in ("false", False) and "s3:*" in actions
                and {bucket_arn, objects_arn} <= resources and len(cond) == 1):
            tls_ok = True
        if cond:
            continue                                   # conditional denies do not protect state history
        for arn in denied_on:
            if arn in resources:
                denied_on[arn] |= {a for a in REQUIRED_DENIED_ACTIONS if any(_action_matches(p, a) for p in actions)}
    require(tls_ok, "State bucket policy does not deny non-TLS access to the bucket and its objects.")
    missing = sorted(REQUIRED_BUCKET_DENIES - denied_on[bucket_arn])
    missing += sorted(REQUIRED_OBJECT_DENIES - denied_on[objects_arn])
    require(not missing, "State bucket policy does not deny state deletion for everyone on the right resources; "
                         "missing unconditional Deny of: " + ", ".join(
                             f"{a} on {bucket_arn if a in REQUIRED_BUCKET_DENIES else objects_arn}" for a in missing)
                         + " (apply iam/state-bucket-policy.json.tmpl).")


def check_state_bucket(aws: Aws, env: dict) -> list[str]:
    s = require_env(env, "AWS_ACCOUNT_ID", "TF_STATE_BUCKET", "TF_STATE_REGION")
    account, bucket, region = s["AWS_ACCOUNT_ID"], s["TF_STATE_BUCKET"], s["TF_STATE_REGION"]
    validate_identity_settings(account, region)
    require(bucket == state_bucket_name(account, region),
            f"TF_STATE_BUCKET must be the dedicated state bucket {state_bucket_name(account, region)}.")

    caller = aws.json("sts", "get-caller-identity")
    require(caller.get("Account") == account, "Credentials are for a different AWS account than AWS_ACCOUNT_ID.")

    owner = ("--expected-bucket-owner", account)
    try:
        aws.run("s3api", "head-bucket", "--bucket", bucket, *owner)
    except AwsError as e:
        raise GuardError(f"State bucket is missing, inaccessible or not owned by the account ({e.code}).") from None

    loc = aws.json("s3api", "get-bucket-location", "--bucket", bucket, *owner).get("LocationConstraint")
    require((loc or "us-east-1") == region, "State bucket is not in TF_STATE_REGION.")

    ver = aws.json("s3api", "get-bucket-versioning", "--bucket", bucket, *owner)
    require(ver.get("Status") == "Enabled", "State bucket versioning is not enabled.")

    enc = aws.json("s3api", "get-bucket-encryption", "--bucket", bucket, *owner)
    rules = enc.get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
    algos = {r.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm") for r in rules}
    require(bool(algos) and algos <= {"AES256", "aws:kms", "aws:kms:dsse"},
            "State bucket default encryption is not configured.")

    pab = aws.json("s3api", "get-public-access-block", "--bucket", bucket, *owner)
    cfg = pab.get("PublicAccessBlockConfiguration", {})
    flags = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
    require(all(cfg.get(f) is True for f in flags), "State bucket public access block is not fully enabled.")

    own = aws.json("s3api", "get-bucket-ownership-controls", "--bucket", bucket, *owner)
    modes = {r.get("ObjectOwnership") for r in own.get("OwnershipControls", {}).get("Rules", [])}
    require(modes == {"BucketOwnerEnforced"}, "State bucket object ownership is not BucketOwnerEnforced.")

    raw = aws.json("s3api", "get-bucket-policy", "--bucket", bucket, *owner).get("Policy", "{}")
    check_policy(json.loads(raw), bucket, account)
    return [f"State bucket {bucket} verified: owner, region, versioning, encryption, public access block, "
            "ownership, TLS-only and deletion-deny policy."]


def main() -> int:
    try:
        for line in check_state_bucket(Aws(), dict(os.environ)):
            print(line)
        return 0
    except GuardError as e:
        print(f"State preflight failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
