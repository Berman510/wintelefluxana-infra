#!/usr/bin/env bash
# Create the dedicated Terraform state bucket ONCE, with a trusted administrative identity on your own
# machine. Never run in GitHub Actions. Refuses to touch any bucket that already exists.
#
#   AWS_ACCOUNT_ID=123456789012 AWS_REGION=us-west-2 ./scripts/bootstrap-state.sh
set -euo pipefail

expected_account="${AWS_ACCOUNT_ID:-}"
region="${AWS_REGION:-us-west-2}"
[[ "$expected_account" =~ ^[0-9]{12}$ ]] || { echo 'Set AWS_ACCOUNT_ID to the intended 12-digit account.' >&2; exit 1; }
[[ "$region" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]$ ]] || { echo 'AWS_REGION is not a region name.' >&2; exit 1; }
if [[ "$region" == us-east-1 ]]; then
  # CreateBucket in us-east-1 can silently succeed on a bucket you already own, which would let this
  # script reconfigure an existing bucket. Use another region for state.
  echo 'Use us-west-2 (default) or another non-us-east-1 region for state.' >&2
  exit 1
fi

caller_arn="$(aws sts get-caller-identity --query Arn --output text)"
[[ "$caller_arn" != *:root ]] || { echo 'Refusing to use the AWS account root user. Use temporary, non-root administrative credentials (docs/operations.md#local-administrative-credentials).' >&2; exit 1; }
account="$(aws sts get-caller-identity --query Account --output text)"
[[ "$account" == "$expected_account" ]] || { echo "Credentials are for account $account, not $expected_account." >&2; exit 1; }
bucket="wtfa-tfstate-${account}-${region}"
printf 'AWS account: %s\nState bucket: %s\nRegion: %s\n' "$account" "$bucket" "$region"
read -r -p 'Type the state bucket name to create it: ' answer
[[ "$answer" == "$bucket" ]] || { echo 'Confirmation did not match; nothing was created.' >&2; exit 1; }

# Refuse an existing bucket (ours or anyone's). 404 is the only answer that means "free to create".
if head_err="$(aws s3api head-bucket --bucket "$bucket" 2>&1 >/dev/null)"; then
  echo 'Bucket already exists in your account; inspect it instead of re-running bootstrap.' >&2; exit 1
elif [[ "$head_err" != *"Not Found"* && "$head_err" != *"404"* ]]; then
  echo "Bucket name is taken or not checkable ($head_err); refusing." >&2; exit 1
fi

step='create bucket'
on_error() {
  cat >&2 <<MSG
Bootstrap stopped during: $step
The bucket may exist with only some protections. Do not use it for state yet.
Either finish the remaining steps by hand (see docs/operations.md#state-bucket-bootstrap) and confirm with
  python3 scripts/state_preflight.py
or, if it holds no objects, delete it: aws s3api delete-bucket --bucket $bucket --expected-bucket-owner $account
MSG
}
trap on_error ERR

aws s3api create-bucket --bucket "$bucket" --region "$region" \
  --create-bucket-configuration "LocationConstraint=$region" --object-ownership BucketOwnerEnforced >/dev/null
owner=(--expected-bucket-owner "$account")
aws s3api head-bucket --bucket "$bucket" "${owner[@]}"
step='public access block'
aws s3api put-public-access-block --bucket "$bucket" "${owner[@]}" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
step='versioning'
aws s3api put-bucket-versioning --bucket "$bucket" "${owner[@]}" --versioning-configuration Status=Enabled
step='encryption'
aws s3api put-bucket-encryption --bucket "$bucket" "${owner[@]}" \
  --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'
step='tags'
aws s3api put-bucket-tagging --bucket "$bucket" "${owner[@]}" \
  --tagging 'TagSet=[{Key=Project,Value=wtfa-site},{Key=Purpose,Value=terraform-state},{Key=ManagedBy,Value=bootstrap-state.sh}]'
step='bucket policy'
# TLS only, and nobody (including the deploy roles) may delete the bucket, delete state versions,
# suspend versioning or add expiry rules. Decommissioning removes this policy deliberately first.
policy=$(printf '{"Version":"2012-10-17","Statement":[{"Sid":"DenyInsecureTransport","Effect":"Deny","Principal":"*","Action":"s3:*","Resource":["arn:aws:s3:::%s","arn:aws:s3:::%s/*"],"Condition":{"Bool":{"aws:SecureTransport":"false"}}},{"Sid":"DenyStateDeletion","Effect":"Deny","Principal":"*","Action":["s3:DeleteBucket","s3:DeleteObjectVersion","s3:PutBucketVersioning","s3:PutLifecycleConfiguration"],"Resource":["arn:aws:s3:::%s","arn:aws:s3:::%s/*"]}]}' "$bucket" "$bucket" "$bucket" "$bucket")
aws s3api put-bucket-policy --bucket "$bucket" "${owner[@]}" --policy "$policy"
trap - ERR

if command -v python3 >/dev/null 2>&1 || command -v python >/dev/null 2>&1; then
  py="$(command -v python3 || command -v python)"
  AWS_ACCOUNT_ID="$account" TF_STATE_BUCKET="$bucket" TF_STATE_REGION="$region" "$py" "$(dirname "$0")/state_preflight.py"
fi

cat <<INFO
State bucket created. Set these as GitHub repository variables (see docs/operations.md):
TF_STATE_BUCKET=$bucket
TF_STATE_REGION=$region
AWS_ACCOUNT_ID=$account
AWS_REGION=$region
INFO
