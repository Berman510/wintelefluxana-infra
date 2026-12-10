#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_ACCOUNT_ID:?Set AWS_ACCOUNT_ID}"
: "${AWS_REGION:?Set AWS_REGION}"
: "${TF_STATE_BUCKET:?Set TF_STATE_BUCKET}"
bucket="$(terraform -chdir=infra output -raw website_bucket)"
distribution="$(terraform -chdir=infra output -raw distribution_id)"
url="$(terraform -chdir=infra output -raw website_url)"
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$AWS_ACCOUNT_ID" ]]
[[ "$bucket" == "wtfa-site-${AWS_ACCOUNT_ID}-${AWS_REGION}" && "$bucket" != "$TF_STATE_BUCKET" ]]
[[ -n "$distribution" && "$url" == https://wtfa.bermanoc.net ]]
aws s3api head-bucket --bucket "$bucket" --expected-bucket-owner "$AWS_ACCOUNT_ID"
python3 scripts/check-site.py
# Upload only the public document root, never state, credentials, or Terraform sources.
aws s3 sync site/ "s3://$bucket/" --delete --cache-control 'public,max-age=300' --only-show-errors
invalidation="$(aws cloudfront create-invalidation --distribution-id "$distribution" --paths '/*' --query Invalidation.Id --output text)"
aws cloudfront wait invalidation-completed --distribution-id "$distribution" --id "$invalidation"
# DNS propagation can briefly lag the first apply; retries also catch cached error pages.
for attempt in $(seq 1 20); do
  if html="$(curl --fail --silent --show-error --max-time 20 "$url/")" && grep -Fq 'Your PC.' <<< "$html" && curl --fail --silent --show-error --max-time 20 "$url/assets/site.css" >/dev/null; then
    printf 'Deployed and verified: %s\n' "$url"
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then printf '### Website deployed\n\n%s\n' "$url" >> "$GITHUB_STEP_SUMMARY"; fi
    exit 0
  fi
  sleep 15
done
echo 'Publish completed, but HTTPS smoke test failed. Check DNS, distribution status, and S3 permissions.' >&2
exit 1
