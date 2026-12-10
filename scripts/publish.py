#!/usr/bin/env python3
"""Publish site/ to the production bucket and prove the new revision is live.

Order of operations:
 1. Build and validate the manifest of site/ (allowlisted files only) before touching AWS.
 2. Independently verify the target: account, bucket identity and security, bucket policy scoped to the
    distribution, and the distribution's alias, origin, OAC, TLS and methods.
 3. Upload assets, then HTML pages (index.html last), each with an S3-verified SHA-256 checksum.
 4. Upload deploy-manifest.json, invalidate CloudFront and wait.
 5. Smoke test the live site against the manifest (hashes, revision, headers, 404, HTTPS redirect).
 6. Only after a passing smoke test, delete objects that neither this nor the previous revision uses.
    Deletions leave noncurrent versions (bucket versioning) for rollback.

Settings (environment): AWS_ACCOUNT_ID, AWS_REGION, TF_STATE_BUCKET. Optional: GITHUB_SHA.
Usage: publish.py [--dry-run]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

import site_manifest
import smoke_test
from wtfa_common import (HOSTNAME, MANIFEST_KEY, PROJECT_TAG_KEY, PROJECT_TAG_VALUE, Aws, AwsError, GuardError,
                         require, require_env, site_bucket_name, terraform_outputs, validate_identity_settings)

SMOKE_ATTEMPTS = 10
SMOKE_DELAY_SECONDS = 15


def verify_targets(aws: Aws, outputs: dict, env: dict) -> dict:
    s = require_env(env, "AWS_ACCOUNT_ID", "AWS_REGION", "TF_STATE_BUCKET")
    account, region = s["AWS_ACCOUNT_ID"], s["AWS_REGION"]
    validate_identity_settings(account, region)
    bucket = outputs.get("website_bucket") or ""
    dist_id = outputs.get("distribution_id") or ""
    require(outputs.get("account_id") == account, "Terraform state belongs to a different AWS account.")
    require(outputs.get("website_url") == f"https://{HOSTNAME}", f"Terraform output website_url is not https://{HOSTNAME}.")
    require(bucket == site_bucket_name(account, region), "Terraform website_bucket is not the dedicated site bucket.")
    require(bucket != s["TF_STATE_BUCKET"], "Website bucket must never be the state bucket.")
    require(dist_id.isalnum() and dist_id.isupper(), "Terraform distribution_id is missing or malformed.")

    caller = aws.json("sts", "get-caller-identity")
    require(caller.get("Account") == account, "Credentials are for a different AWS account than AWS_ACCOUNT_ID.")

    owner = ("--expected-bucket-owner", account)
    try:
        aws.run("s3api", "head-bucket", "--bucket", bucket, *owner)
    except AwsError as e:
        raise GuardError(f"Website bucket is missing, inaccessible or owned by another account ({e.code}).") from None
    pab = aws.json("s3api", "get-public-access-block", "--bucket", bucket, *owner).get("PublicAccessBlockConfiguration", {})
    require(all(pab.get(k) is True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy",
                                               "RestrictPublicBuckets")), "Website bucket public access block is not fully enabled.")
    own = aws.json("s3api", "get-bucket-ownership-controls", "--bucket", bucket, *owner)
    require({r.get("ObjectOwnership") for r in own.get("OwnershipControls", {}).get("Rules", [])} == {"BucketOwnerEnforced"},
            "Website bucket object ownership is not BucketOwnerEnforced.")
    enc = aws.json("s3api", "get-bucket-encryption", "--bucket", bucket, *owner)
    require(bool(enc.get("ServerSideEncryptionConfiguration", {}).get("Rules")), "Website bucket encryption is not configured.")
    ver = aws.json("s3api", "get-bucket-versioning", "--bucket", bucket, *owner)
    require(ver.get("Status") == "Enabled", "Website bucket versioning (rollback history) is not enabled.")
    tags = {t["Key"]: t["Value"] for t in aws.json("s3api", "get-bucket-tagging", "--bucket", bucket, *owner).get("TagSet", [])}
    require(tags.get(PROJECT_TAG_KEY) == PROJECT_TAG_VALUE, "Website bucket is not tagged as this project's bucket.")

    dist = aws.json("cloudfront", "get-distribution", "--id", dist_id).get("Distribution", {})
    dist_arn = f"arn:aws:cloudfront::{account}:distribution/{dist_id}"
    require(dist.get("ARN") == dist_arn, "Distribution ARN does not match the account and ID.")
    cfg = dist.get("DistributionConfig", {})
    require(cfg.get("Enabled") is True, "Distribution is disabled.")
    require(cfg.get("Aliases", {}).get("Items") == [HOSTNAME], f"Distribution aliases are not exactly [{HOSTNAME}].")
    origins = cfg.get("Origins", {}).get("Items") or []
    require(len(origins) == 1, "Distribution must have exactly one origin.")
    o = origins[0]
    require(o.get("DomainName") == f"{bucket}.s3.{region}.amazonaws.com", "Distribution origin is not the site bucket.")
    require(bool(o.get("OriginAccessControlId")), "Distribution origin does not use Origin Access Control.")
    require((o.get("S3OriginConfig") or {}).get("OriginAccessIdentity", "") == "", "Legacy OAI must not be configured.")
    dcb = cfg.get("DefaultCacheBehavior", {})
    require(dcb.get("ViewerProtocolPolicy") == "redirect-to-https", "Distribution does not redirect HTTP to HTTPS.")
    require(sorted(dcb.get("AllowedMethods", {}).get("Items") or []) == ["GET", "HEAD"], "Distribution allows methods beyond GET/HEAD.")
    vc = cfg.get("ViewerCertificate", {})
    require(str(vc.get("ACMCertificateArn", "")).startswith(f"arn:aws:acm:us-east-1:{account}:certificate/"),
            "Distribution does not use this account's ACM certificate.")
    require(vc.get("MinimumProtocolVersion") == "TLSv1.2_2021", "Distribution minimum TLS version changed.")

    policy = json.loads(aws.json("s3api", "get-bucket-policy", "--bucket", bucket, *owner).get("Policy", "{}"))
    allows = [st for st in policy.get("Statement", []) if st.get("Effect") == "Allow"]
    require(len(allows) == 1, "Website bucket policy must have exactly one Allow statement (CloudFront read).")
    a = allows[0]
    require(a.get("Principal") == {"Service": "cloudfront.amazonaws.com"} and a.get("Action") == "s3:GetObject",
            "Website bucket policy grants something other than CloudFront read.")
    require(a.get("Condition", {}).get("StringEquals", {}).get("AWS:SourceArn") == dist_arn,
            "Website bucket policy is not scoped to this distribution.")
    return {"account": account, "region": region, "bucket": bucket, "distribution_id": dist_id}


def previous_manifest(aws: Aws, bucket: str, account: str) -> dict | None:
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "previous.json")
        try:
            aws.run("s3api", "get-object", "--bucket", bucket, "--key", MANIFEST_KEY,
                    "--expected-bucket-owner", account, target)
        except AwsError as e:
            if e.code in ("NoSuchKey", "404"):
                return None
            raise
        with open(target, encoding="utf-8") as fh:
            return json.load(fh)


def put(aws: Aws, t: dict, key: str, path: str, content_type: str, cache: str, sha256_b64: str) -> None:
    aws.run("s3api", "put-object", "--bucket", t["bucket"], "--key", key, "--body", path,
            "--content-type", content_type, "--cache-control", cache, "--checksum-sha256", sha256_b64,
            "--expected-bucket-owner", t["account"])


def run_publish(aws: Aws, outputs: dict, env: dict, site_root: Path, revision: str,
                smoke: Callable[[dict], list[str]], sleep: Callable[[float], None] = time.sleep,
                dry_run: bool = False) -> list[str]:
    entries = site_manifest.build(site_root)          # 1. before any AWS call
    manifest = site_manifest.manifest_document(entries, revision)
    t = verify_targets(aws, outputs, env)              # 2.
    log = [f"Verified target bucket {t['bucket']} and distribution {t['distribution_id']}."]
    if dry_run:
        return log + [f"Dry run: would upload {len(entries)} files for revision {revision}."]

    previous = previous_manifest(aws, t["bucket"], t["account"])
    for e in site_manifest.upload_order(entries):      # 3.
        put(aws, t, e["key"], e["path"], e["content_type"], e["cache_control"], e["sha256_b64"])
    log.append(f"Uploaded {len(entries)} files (assets before HTML).")

    with tempfile.TemporaryDirectory() as tmp:         # 4.
        mpath = Path(tmp) / MANIFEST_KEY
        data = json.dumps(manifest, indent=2, sort_keys=True).encode()
        mpath.write_bytes(data)
        put(aws, t, MANIFEST_KEY, str(mpath), "application/json", site_manifest.CACHE_MANIFEST,
            base64.b64encode(hashlib.sha256(data).digest()).decode())
    inv = aws.json("cloudfront", "create-invalidation", "--distribution-id", t["distribution_id"],
                   "--paths", "/*").get("Invalidation", {}).get("Id")
    require(bool(inv), "CloudFront did not return an invalidation ID.")
    aws.run("cloudfront", "wait", "invalidation-completed", "--distribution-id", t["distribution_id"], "--id", inv)
    log.append(f"CloudFront invalidation {inv} completed.")

    last_error = None                                  # 5.
    for attempt in range(1, SMOKE_ATTEMPTS + 1):
        try:
            log += smoke(manifest)
            break
        except GuardError as e:
            last_error = e
            if attempt < SMOKE_ATTEMPTS:
                sleep(SMOKE_DELAY_SECONDS)
    else:
        prev = (previous or {}).get("revision", "unknown")
        raise GuardError(f"Smoke test failed after upload: {last_error}. Nothing was deleted; the previous "
                         f"revision's files are still in the bucket. Roll back by publishing revision {prev} "
                         "(see docs/operations.md#content-rollback).")

    keep = set(manifest["files"]) | set((previous or {}).get("files", {})) | {MANIFEST_KEY}   # 6.
    listing = aws.json("s3api", "list-objects-v2", "--bucket", t["bucket"], "--expected-bucket-owner", t["account"])
    stale = sorted(o["Key"] for o in listing.get("Contents") or [] if o["Key"] not in keep)
    for key in stale:
        aws.run("s3api", "delete-object", "--bucket", t["bucket"], "--key", key, "--expected-bucket-owner", t["account"])
    log.append(f"Removed {len(stale)} objects unused by this and the previous revision (versions retained).")
    return log


def git_revision(env: dict) -> str:
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    if env.get("GITHUB_SHA"):
        require(env["GITHUB_SHA"] == head, "GITHUB_SHA does not match the checked-out commit.")
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "site"], capture_output=True, text=True,
                           check=True).stdout.strip()
    require(not dirty, "site/ has uncommitted changes; publish only committed content.")
    return head


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true", help="verify the target and content without uploading")
    a = p.parse_args(argv)
    env = dict(os.environ)
    root = Path(__file__).resolve().parents[1]
    try:
        revision = git_revision(env)
        outputs = terraform_outputs(chdir=str(root / "infra"))
        smoke = lambda m: smoke_test.verify(f"https://{HOSTNAME}", m)  # noqa: E731
        for line in run_publish(Aws(), outputs, env, root / "site", revision, smoke, dry_run=a.dry_run):
            print(line)
    except (GuardError, subprocess.CalledProcessError) as e:
        print(f"Publish failed: {e}", file=sys.stderr)
        return 1
    if env.get("GITHUB_STEP_SUMMARY") and not a.dry_run:
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"### Website published\n\nhttps://{HOSTNAME}/ serves revision `{revision}`.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
