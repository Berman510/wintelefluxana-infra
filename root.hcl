# Shared Terragrunt configuration, included by every unit (today only infra/).
#
# Deliberately no remote_state block: Terragrunt would then create or "fix" the state bucket (versioning,
# encryption, TLS policy). The state bucket is bootstrapped and checked separately (scripts/state_preflight.py)
# and must never be changed by CI. The backend stays a partial `backend "s3"` block in infra/versions.tf, so
# the module still refuses to run with local state, and Terragrunt only supplies the bucket and region.
#
# Every setting comes from the environment and has no default: a missing value stops Terragrunt before
# Terraform runs. Required: AWS_ACCOUNT_ID, AWS_REGION, ROUTE53_ZONE_ID, TF_STATE_BUCKET, TF_STATE_REGION.

terragrunt_version_constraint = ">= 1.2.4, < 2.0.0"

terraform {
  extra_arguments "backend" {
    commands = ["init"]
    arguments = [
      "-input=false",
      "-lockfile=readonly",
      "-backend-config=bucket=${get_env("TF_STATE_BUCKET")}",
      "-backend-config=region=${get_env("TF_STATE_REGION")}",
    ]
  }

  extra_arguments "locking" {
    commands  = ["plan", "apply"]
    arguments = ["-input=false", "-lock-timeout=5m"]
  }
}

inputs = {
  aws_account_id = get_env("AWS_ACCOUNT_ID")
  aws_region     = get_env("AWS_REGION")
  hosted_zone_id = get_env("ROUTE53_ZONE_ID")
}
