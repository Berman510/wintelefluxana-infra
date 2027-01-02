#!/usr/bin/env python3
"""Validate a saved Terraform plan (terraform show -json) before it may be applied.

Rejects: unknown resources or types, deletes, replacements, forgets (removed blocks), imports, moved
resources, incomplete/errored plans, unexpected variables, and DNS/bucket/alias values outside the
production invariants. In CI it also rejects updates to the website bucket's guardrail settings (bucket policy,
lifecycle, versioning, public access block, ownership): those are administrative changes (--admin, local only).

Prints a non-sensitive summary and a change-set digest: SHA-256 over every changed resource's address,
actions, prior values (before), proposed values (after) and their unknown/sensitive markers. An approved
deployment re-plans and must produce the same digest, i.e. the same changes from the same starting point.
It is not a byte-identical plan: unchanged resources and plan metadata are not part of the digest.

Usage: plan_guard.py PLAN_JSON --mode {plan,apply,publish} --account ID --region R --zone-id Z
                     [--admin] [--expect-digest HEX] [--github-output FILE] [--summary FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys

from wtfa_common import (HOSTNAME, REDIRECT_HOSTNAME, SITE_NAMES, ZONE_NAME, GuardError, require,
                         site_bucket_name)

ALLOWED_MANAGED = {
    "aws_s3_bucket.site",
    "aws_s3_bucket_ownership_controls.site",
    "aws_s3_bucket_public_access_block.site",
    "aws_s3_bucket_server_side_encryption_configuration.site",
    "aws_s3_bucket_versioning.site",
    "aws_s3_bucket_lifecycle_configuration.site",
    "aws_s3_bucket_policy.site",
    "aws_acm_certificate.site",
    "aws_acm_certificate_validation.site",
    "aws_route53_record.certificate",
    "aws_route53_record.certificate_redirect",
    'aws_route53_record.site["A"]',
    'aws_route53_record.site["AAAA"]',
    'aws_route53_record.redirect["A"]',
    'aws_route53_record.redirect["AAAA"]',
    "aws_cloudfront_function.redirect",
    "aws_cloudfront_origin_access_control.site",
    "aws_cloudfront_cache_policy.site",
    "aws_cloudfront_response_headers_policy.site",
    "aws_cloudfront_distribution.site",
}
ALLOWED_DATA = {"data.aws_caller_identity.current", "data.aws_route53_zone.site"}
ALLOWED_ACTIONS = {"no-op", "create", "update", "read"}
CHANGE_ACTIONS = {"create", "update"}
# Settings that protect the bucket and its rollback history. CI may create them (first deployment) but only an
# administrator may change them later; the deploy role's IAM policy denies these writes as well.
ADMIN_ONLY_UPDATES = {
    "aws_s3_bucket_policy.site",
    "aws_s3_bucket_lifecycle_configuration.site",
    "aws_s3_bucket_versioning.site",
    "aws_s3_bucket_public_access_block.site",
    "aws_s3_bucket_ownership_controls.site",
}


def _type_of(address: str) -> str:
    return address.removeprefix("data.").split(".", 1)[0]


def _known(change: dict, key: str):
    """Return the planned value for key, or None when it is only known after apply."""
    if (change.get("after_unknown") or {}).get(key) is True:
        return None
    return (change.get("after") or {}).get(key)


def check_values(rc: dict, account: str, region: str, zone_id: str) -> None:
    address, change = rc["address"], rc["change"]
    if not set(change["actions"]) & CHANGE_ACTIONS:
        return
    rtype = rc["type"]
    if rtype == "aws_route53_record":
        z = _known(change, "zone_id")
        require(z in (None, zone_id), f"{address}: DNS change targets another hosted zone.")
        name = (_known(change, "name") or "").rstrip(".").lower()
        rtype_val = _known(change, "type")
        if address.startswith(("aws_route53_record.site[", "aws_route53_record.redirect[")):
            host = HOSTNAME if address.startswith("aws_route53_record.site[") else REDIRECT_HOSTNAME
            require(name in ("", host), f"{address}: unexpected record name.")
            require(rtype_val in (None, "A", "AAAA"), f"{address}: unexpected record type.")
        else:
            host = REDIRECT_HOSTNAME if address == "aws_route53_record.certificate_redirect" else HOSTNAME
            require(name == "" or (name.startswith("_") and name.endswith("." + host)),
                    f"{address}: validation record must be _*.{host}.")
            require(rtype_val in (None, "CNAME"), f"{address}: validation record must be a CNAME.")
        require(_known(change, "allow_overwrite") in (None, False), f"{address}: allow_overwrite must be false.")
    elif rtype == "aws_s3_bucket":
        b = _known(change, "bucket")
        require(b in (None, site_bucket_name(account, region)), f"{address}: unexpected bucket name.")
        require(_known(change, "force_destroy") in (None, False), f"{address}: force_destroy must be false.")
    elif rtype == "aws_cloudfront_distribution":
        aliases = _known(change, "aliases")
        require(aliases is None or sorted(aliases) == sorted(SITE_NAMES),
                f"{address}: aliases must be {sorted(SITE_NAMES)}.")
    elif rtype == "aws_acm_certificate":
        d = _known(change, "domain_name")
        require(d in (None, HOSTNAME), f"{address}: certificate must be for {HOSTNAME}.")
        # ACM lists domain_name among the names; the configuration lists only the others.
        sans = _known(change, "subject_alternative_names")
        require(not sans or (set(sans) <= set(SITE_NAMES) and REDIRECT_HOSTNAME in sans),
                f"{address}: unexpected subject alternative names.")


def guard(plan: dict, mode: str, account: str, region: str, zone_id: str,
          admin: bool = False) -> tuple[str, list[str]]:
    require(mode in ("plan", "apply", "publish"), "mode must be plan, apply or publish.")
    require(plan.get("errored") is not True, "Terraform reported the plan as errored.")
    require(plan.get("complete", True) is True, "Plan is incomplete (deferred changes); refusing.")
    variables = {k: v.get("value") for k, v in (plan.get("variables") or {}).items()}
    expected_vars = {"domain_name": HOSTNAME, "redirect_domain_name": REDIRECT_HOSTNAME,
                     "hosted_zone_name": ZONE_NAME, "aws_account_id": account,
                     "aws_region": region, "hosted_zone_id": zone_id}
    for key, want in expected_vars.items():
        require(variables.get(key) == want, f"Plan variable {key} is not the production value.")

    summary: list[str] = []
    changes: list[dict] = []
    for rc in plan.get("resource_changes") or []:
        address = rc.get("address", "?")
        change = rc.get("change") or {}
        actions = list(change.get("actions") or [])
        mode_kind = rc.get("mode", "managed")
        allowed = ALLOWED_DATA if mode_kind == "data" else ALLOWED_MANAGED
        require(address in allowed, f"Unexpected resource in plan: {address}")
        require(rc.get("type") == _type_of(address), f"{address}: unexpected resource type {rc.get('type')}.")
        require(rc.get("module_address") is None, f"{address}: modules are not expected.")
        require("previous_address" not in rc, f"{address}: moved/renamed resources need a reviewed manual change.")
        require("importing" not in change, f"{address}: imports are not allowed in automated deployments.")
        require(actions and set(actions) <= ALLOWED_ACTIONS,
                f"{address}: action {'/'.join(actions) or 'none'} is not allowed (no delete, replace or forget).")
        if mode_kind == "data":
            require(set(actions) <= {"read", "no-op"}, f"{address}: unexpected data source action.")
            continue
        check_values(rc, account, region, zone_id)
        require(admin or "update" not in actions or address not in ADMIN_ONLY_UPDATES,
                f"{address}: changing this bucket guardrail is an administrative change; apply it locally with "
                "the admin identity (docs/operations.md#infrastructure-changes).")
        if set(actions) & CHANGE_ACTIONS:
            summary.append(f"{'+'.join(actions)}: {address}")
            changes.append({"address": address, "actions": actions,
                            "before": change.get("before"), "before_sensitive": change.get("before_sensitive"),
                            "after": change.get("after"), "after_unknown": change.get("after_unknown"),
                            "after_sensitive": change.get("after_sensitive")})

    if mode == "publish":
        require(not changes, "Infrastructure changes are pending; run the 'apply' operation instead of 'publish'.")

    canonical = json.dumps(sorted(changes, key=lambda c: c["address"]), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    return digest, summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("plan_json")
    p.add_argument("--mode", required=True)
    p.add_argument("--account", required=True)
    p.add_argument("--region", required=True)
    p.add_argument("--zone-id", required=True)
    p.add_argument("--admin", action="store_true",
                   help="allow changes to bucket guardrails (local administrator only; never in CI)")
    p.add_argument("--expect-digest")
    p.add_argument("--github-output")
    p.add_argument("--summary")
    a = p.parse_args(argv)
    try:
        with open(a.plan_json, encoding="utf-8") as fh:
            plan = json.load(fh)
        digest, summary = guard(plan, a.mode, a.account, a.region, a.zone_id, admin=a.admin)
        if a.expect_digest is not None:
            require(a.expect_digest == digest,
                    "This plan differs from the plan that was reviewed and approved. Run the operation again.")
    except (GuardError, OSError, ValueError, KeyError) as e:
        print(f"Plan guard failed: {e}", file=sys.stderr)
        return 1

    lines = summary or ["No infrastructure changes."]
    print("Plan guard passed.")
    print("\n".join(lines))
    print(f"Change-set digest: {digest}")
    if a.github_output:
        with open(a.github_output, "a", encoding="utf-8") as fh:
            fh.write(f"digest={digest}\nchanges={len(summary)}\n")
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as fh:
            fh.write("### Terraform plan guard\n\n" + "\n".join(f"- `{x}`" for x in lines)
                     + f"\n\nChange-set digest: `{digest}`\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
