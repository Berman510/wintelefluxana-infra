#!/usr/bin/env python3
"""Fail closed when the production workflow's settings are missing or malformed (before any credentials).

Environment: OPERATION, AWS_ACCOUNT_ID, AWS_REGION, TF_STATE_BUCKET, TF_STATE_REGION, ROUTE53_ZONE_ID,
ROLE_ARN (the role this job will assume).
"""
from __future__ import annotations

import os
import re
import sys

from wtfa_common import (ZONE_ID_RE, GuardError, require, require_env, state_bucket_name,
                         validate_identity_settings)

OPERATIONS = ("plan", "publish", "apply")


def check(env: dict) -> str:
    s = require_env(env, "OPERATION", "AWS_ACCOUNT_ID", "AWS_REGION", "TF_STATE_BUCKET", "TF_STATE_REGION",
                    "ROUTE53_ZONE_ID", "ROLE_ARN")
    require(s["OPERATION"] in OPERATIONS, f"OPERATION must be one of {', '.join(OPERATIONS)}.")
    validate_identity_settings(s["AWS_ACCOUNT_ID"], s["AWS_REGION"])
    validate_identity_settings(s["AWS_ACCOUNT_ID"], s["TF_STATE_REGION"])
    require(s["TF_STATE_BUCKET"] == state_bucket_name(s["AWS_ACCOUNT_ID"], s["TF_STATE_REGION"]),
            "TF_STATE_BUCKET is not the dedicated state bucket for this account and region.")
    require(bool(ZONE_ID_RE.match(s["ROUTE53_ZONE_ID"])), "ROUTE53_ZONE_ID must be a bare hosted zone ID.")
    require(bool(re.fullmatch(rf"arn:aws:iam::{s['AWS_ACCOUNT_ID']}:role/wtfa-site-[a-z0-9-]+", s["ROLE_ARN"])),
            "Role ARN must be a wtfa-site-* role in the production account.")
    return f"Deployment settings valid for operation '{s['OPERATION']}'."


def main() -> int:
    try:
        print(check(dict(os.environ)))
        return 0
    except GuardError as e:
        print(f"Deployment settings check failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
