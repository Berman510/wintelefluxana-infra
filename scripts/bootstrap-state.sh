#!/usr/bin/env bash
# Run once using a trusted local AWS CLI identity, not in GitHub Actions.
set -euo pipefail
region="${AWS_REGION:-us-west-2}"
account="$(aws sts get-caller-identity --query Account --output text)"
bucket="wtfa-tfstate-${account}-${region}"
[[ "$account" =~ ^[0-9]{12}$ ]] || { echo 'Invalid AWS account ID' >&2; exit 1; }
printf 'AWS account: %s\nState bucket: %s\nRegion: %s\n' "$account" "$bucket" "$region"
read -r -p 'Type the state bucket name to create it: ' answer
[[ "$answer" == "$bucket" ]] || exit 1
# Intentionally refuse an existing or inaccessible bucket, never reconfigure a shared bucket.
if aws s3api head-bucket --bucket "$bucket" >/dev/null 2>&1; then
  echo 'Bucket already exists; inspect it and reuse only if intentionally dedicated to this state.' >&2
  exit 1
fi
if [[ "$region" == us-east-1 ]]; then
  # S3 CreateBucket in us-east-1 can silently succeed on an already-owned bucket. Refuse this region
  # to avoid reconfiguring an existing bucket if the initial HEAD was denied.
  echo 'Use us-west-2 (default) or another non-us-east-1 region for state.' >&2
  exit 1
fi
aws s3api create-bucket --bucket "$bucket" --region "$region" --create-bucket-configuration "LocationConstraint=$region" --object-ownership BucketOwnerEnforced >/dev/null
aws s3api put-public-access-block --bucket "$bucket" --expected-bucket-owner "$account" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$bucket" --expected-bucket-owner "$account" --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket "$bucket" --expected-bucket-owner "$account" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
policy=$(printf '{"Version":"2012-10-17","Statement":[{"Sid":"DenyInsecureTransport","Effect":"Deny","Principal":"*","Action":"s3:*","Resource":["arn:aws:s3:::%s","arn:aws:s3:::%s/*"],"Condition":{"Bool":{"aws:SecureTransport":"false"}}}]}' "$bucket" "$bucket")
aws s3api put-bucket-policy --bucket "$bucket" --expected-bucket-owner "$account" --policy "$policy"
cat <<INFO
State bucket created. Set these GitHub production environment variables:
TF_STATE_BUCKET=$bucket
TF_STATE_REGION=$region
AWS_ACCOUNT_ID=$account
AWS_REGION=$region
Do not delete this bucket when destroying the site. Review versioning/encryption before first init.
INFO
