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
REQUIRED_DENIED_ACTIONS = {"s3:DeleteBucket", "s3:DeleteObjectVersion", "s3:PutBucketVersioning",
                           "s3:PutLifecycleConfiguration"}


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def check_policy(policy: dict, bucket: str) -> None:
    bucket_arn = f"arn:aws:s3:::{bucket}"
    statements = _as_list(policy.get("Statement"))
    tls_ok = False
    denied: set[str] = set()
    for st in statements:
        effect = st.get("Effect")
        principal = st.get("Principal")
        actions = set(_as_list(st.get("Action")))
        resources = set(_as_list(st.get("Resource")))
        cond = st.get("Condition") or {}
        if effect == "Allow":
            # A state bucket policy must never grant anything to everyone.
            require(principal != "*" and principal != {"AWS": "*"},
                    "State bucket policy allows a public principal.")
        if effect != "Deny" or principal not in ("*", {"AWS": "*"}):
            continue
        covers_bucket = {bucket_arn, f"{bucket_arn}/*"} <= resources
        if (cond.get("Bool", {}).get("aws:SecureTransport") in ("false", False)
                and ("s3:*" in actions) and covers_bucket and len(cond) == 1):
            tls_ok = True
        if not cond and (bucket_arn in resources or f"{bucket_arn}/*" in resources):
            denied |= actions
    require(tls_ok, "State bucket policy does not deny non-TLS access to the bucket and its objects.")
    missing = sorted(REQUIRED_DENIED_ACTIONS - denied) if "s3:*" not in denied else []
    require(not missing, "State bucket policy does not deny state deletion for everyone; missing unconditional "
                         "Deny of: " + ", ".join(missing) + " (apply iam/state-bucket-policy.json.tmpl).")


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
    check_policy(json.loads(raw), bucket)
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
