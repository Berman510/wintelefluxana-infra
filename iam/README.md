# IAM for the WTFA website

Templates for the two GitHub Actions roles and the state bucket policy. Nothing here is applied by Terraform
or CI: the owner renders the templates with real IDs, validates and simulates them, and applies them with an
administrative identity. Operational context: [docs/operations.md](../docs/operations.md) (checklist steps
2 and 4).

**Never commit rendered files.** `render.py` refuses an output directory inside the repository. The rendered
JSON holds account and resource IDs (not secrets) and belongs in `../wtfa-iam-rendered`.

## Templates

| Template | Rendered as | Purpose |
|---|---|---|
| `trust-policy.json.tmpl` | `trust-plan.json`, `trust-deploy.json` | OIDC trust for one repository and one environment (`production-plan` or `production`) |
| `plan-policy.json.tmpl` | `plan-policy.json` | Read-only role for the workflow's plan job: state read + lock file, read this stack's resources |
| `deploy-policy.json.tmpl` | `deploy-policy.json` | Deploy job: write state, update (never create/delete) this stack's resources, publish `site/` |
| `state-bucket-policy.json.tmpl` | `state-bucket-policy.json` | State bucket resource policy: TLS only, and nobody may delete the bucket or state history |
| `render.py` | | Substitutes placeholders, checks values, optional Access Analyzer validation (read-only) |
| `simulate.py` | | 47 allow/deny cases via `aws iam simulate-custom-policy` (read-only, no account data) |

## Placeholders

| Placeholder | Value | Source in `render.py` |
|---|---|---|
| `ACCOUNT_ID` | 12-digit account | `--account` or Terraform output `account_id` |
| `REGION` | Site bucket region, e.g. `us-west-2` | `--region` (used to derive `SITE_BUCKET`, and `STATE_BUCKET` unless `--state-region`) |
| `STATE_BUCKET` | `wtfa-tfstate-<ACCOUNT_ID>-<REGION>` | Derived (`--state-region` overrides the region) |
| `SITE_BUCKET` | `wtfa-site-<ACCOUNT_ID>-<REGION>` | Derived |
| `ZONE_ID` | Public `bermanoc.net` hosted zone ID | `--zone-id` or output `hosted_zone_id` |
| `DISTRIBUTION_ID` | CloudFront distribution ID | `--distribution-id` or output `distribution_id` |
| `OAC_ID` | Origin access control ID | `--oac-id` or output `origin_access_control_id` |
| `CACHE_POLICY_ID` | Cache policy ID | `--cache-policy-id` or output `cache_policy_id` |
| `RESPONSE_HEADERS_POLICY_ID` | Response headers policy ID | `--response-headers-policy-id` or output `response_headers_policy_id` |
| `CERTIFICATE_ARN` | ACM certificate ARN; must be us-east-1, same account | `--certificate-arn` or output `certificate_arn` |
| `HOSTNAME` | `wtfa.bermanoc.net` | `scripts/wtfa_common.py` |
| `GITHUB_SUB_PREFIX` | `repo:OWNER@OWNER_ID/REPO@REPO_ID` (immutable form only) | `--github-sub-prefix` |
| `ENVIRONMENT` | `production-plan` or `production` | Fixed per trust output file |

## Role design

| Role | Trusted for | Policy | Max session | Workflow requests |
|---|---|---|---|---|
| `wtfa-site-github-plan` | environment `production-plan` | `plan-policy.json` | 3600 s | 1800 s, session `wtfa-plan-<run_id>-<attempt>` |
| `wtfa-site-github-deploy` | environment `production` | `deploy-policy.json` | 3600 s | 3600 s, session `wtfa-deploy-<run_id>-<attempt>` |

**Why two roles.** The plan job runs before any human approval, so it gets a role that cannot change
anything except the state lock file: it can read state and this stack's configuration, and nothing else (it
cannot even read website objects). Write access exists only in the deploy job, which runs after a required
reviewer approves and only if the re-plan matches the reviewed digest.

**Why publishing is part of the deploy role.** Publishing needs the same verification reads plus object
writes and an invalidation on the same distribution. A third role would add another trust policy and another
environment for no reduction in what a compromised deploy job could do to this site.

**Why there is no destroy role.** Decommissioning a small static site is rare and must be deliberate. It is a
local, admin-only procedure with a code change ([docs/decommission.md](../docs/decommission.md)); a standing
role able to delete the distribution, certificate, DNS records or buckets would be pure risk.

**Trust policy.** Exact `StringEquals` on `aud = sts.amazonaws.com` and
`sub = <GITHUB_SUB_PREFIX>:environment:<ENVIRONMENT>`. The repository uses GitHub's immutable subject format
(`repo:OWNER@OWNER_ID/REPO@REPO_ID`), which survives renames and cannot be claimed by a re-created repository
of the same name. The plain `repo:OWNER/REPO:...` form was rejected by STS for this repository in practice.
Get the prefix with:

```bash
gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix
```

Both environments must allow only the `master` branch (`production` does today; `production-plan` is created
that way in docs/operations.md, checklist step 5), so the environment claim implies `master`.

## Why the first creation is admin-local

Every permission is pinned to an exact ARN (distribution, OAC, cache policy, response headers policy,
certificate, hosted zone, buckets), so the policies can only be rendered after the resources exist. The
create calls could not be scoped anyway. In the AWS Service Authorization Reference,
`cloudfront:CreateDistribution`, `cloudfront:CreateOriginAccessControl`, `cloudfront:CreateCachePolicy`,
`cloudfront:CreateResponseHeadersPolicy` and `acm:RequestCertificate` have no resource type, which means they
need `Resource: "*"`. Granting them would let the CI role create (and pay for) arbitrary distributions and
certificates in an account that holds other sites. So the owner creates the stack once with an admin identity
(docs/operations.md, checklist step 3), then renders and applies these policies.

Other scoping notes:

- `route53:GetChange` is scoped to `arn:aws:route53:::change/*` (change IDs are not known in advance).
- `route53:ListHostedZones` only supports `*`, and is not needed: Terraform looks the zone up by its explicit ID
  (`GetHostedZone` on the pinned zone).
- `sts:GetCallerIdentity` needs no IAM permission; the guards use it to verify the account.

## Deploy policy, statement by statement

| Sid | What and why |
|---|---|
| `StateBucketPreflightRead` | Bucket-level reads that `scripts/state_preflight.py` and the S3 backend need on the state bucket |
| `StateObjectReadWrite` | Get/Put on the one state key `wtfa-site/production.tfstate` only. No `DeleteObject` on state |
| `StateLockFile` | Get/Put/Delete on `production.tfstate.tflock` only (native S3 locking) |
| `SiteBucketConfigurationRead` | `s3:Get*`/`s3:List*` on the site bucket ARN (bucket-level only; Terraform refresh and publish verification) |
| `SiteBucketConfigurationWrite` | Bucket policy, encryption, lifecycle and tags, so Terraform can update those resources |
| `SiteObjectsPublish` | Get/Put/Delete objects in the site bucket. Deletes only add delete markers: versioning keeps the content |
| `CloudFrontDistribution` | Read, update, tag and invalidate this distribution only |
| `CloudFrontPolicies` | Read and update this OAC, cache policy and response headers policy only |
| `Certificate` | Describe and tag this certificate only |
| `HostedZoneRead` | Read the pinned zone and its records |
| `DnsChangeStatus` | `GetChange` on `change/*` so Terraform can wait for DNS changes |
| `DnsSiteAliasRecordsOnly` | `ChangeResourceRecordSets` on the zone if every change is a `CREATE`/`UPSERT` of an `A`/`AAAA` record named exactly the hostname |
| `DnsCertificateValidationRecordOnly` | Same, for `CNAME` records matching `_*.wtfa.bermanoc.net` (the ACM validation record) |
| `NeverDestroyOrEscalate` | Explicit deny on `*` (see below) |

**DNS conditions.** The statements use the Route 53 condition keys
`route53:ChangeResourceRecordSetsNormalizedRecordNames`, `...RecordTypes` and `...Actions` with
`ForAllValues`, so every change in a batch must match; one record outside the set denies the whole batch.
`ForAllValues` also evaluates to true when the key is absent from the request, so each statement pairs it
with a `Null: false` check on all three keys: a request without them is never allowed. `DELETE` is never in
the allowed actions, so the role cannot remove any record, including its own. Wildcard records cannot slip
through the `_*` pattern: in normalized names a `*` label appears as the octal escape `\052`, which starts with
`\`, not `_`, so `\052.wtfa.bermanoc.net` never matches (the simulation covers this case).

**`NeverDestroyOrEscalate`.** An explicit deny wins over any allow, including allows added by mistake later.
It denies: deleting the site bucket or its policy, deleting object versions, changing versioning, the public
access block, ownership controls or ACLs; deleting the distribution, OAC, cache policy or response headers
policy; deleting or exporting certificates; all of `iam:*` and `organizations:*`; and `sts:AssumeRole` (no
pivoting into other roles).

Accepted residual risk: `s3:PutLifecycleConfiguration` on the site bucket is needed for Terraform to manage the
lifecycle rule, and a malicious lifecycle rule could expire old website versions. The site content is public
and reproducible from git, and the state bucket's lifecycle is denied by its bucket policy.

## Plan policy

Same state preflight reads, `GetObject` on the state key (no write), Get/Put/Delete on the lock file, and
Get/Describe/List on the pinned site bucket (bucket level), distribution, CloudFront policies, certificate and
zone. No object reads or writes, no updates, no DNS changes.

## State bucket policy

`DenyInsecureTransport` (all `s3:*` without TLS) and `DenyStateDeletion`: `s3:DeleteBucket`,
`s3:DeleteObjectVersion`, `s3:PutBucketVersioning` and `s3:PutLifecycleConfiguration` denied to `Principal: *`,
admins included, so state history cannot be destroyed by any role or by accident. `scripts/state_preflight.py`
fails closed when either statement is missing. Decommissioning replaces this policy deliberately first.

## Render, validate, simulate

Prerequisite: the stack exists (docs/operations.md, checklist step 3) and AWS CLI credentials are the owner's
admin identity (validation and simulation need `access-analyzer:ValidatePolicy` and
`iam:SimulateCustomPolicy`; both are read-only).

```bash
terraform -chdir=infra output -json > ../wtfa-outputs.json
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered
```

`render.py --validate` runs IAM Access Analyzer `validate-policy` on each file and exits non-zero on any
`ERROR` or `SECURITY_WARNING`. `simulate.py` exits non-zero on any unexpected decision.

Recorded results (rendered with the real IDs, 2026-12-09):

- Access Analyzer: no findings for the permission policies `plan-policy.json` and `deploy-policy.json`.
- Trust policies: `WARNING SPECIFIC_GITHUB_REPO_AND_BRANCH_RECOMMENDED` and
  `SUGGESTION CONFIRM_AUDIENCE_CLAIM_TYPE`. Reviewed as a false positive: the checker does not parse GitHub's
  immutable subject format. The condition is an exact `StringEquals` on repository and environment, and both
  environments are restricted to `master`.
- Simulation: 47 cases (39 deploy, 8 plan), 0 unexpected decisions. Covered: site A/AAAA and validation CNAME
  allowed; deletes, apex/MX/NS/SOA, other subdomains, wildcards, mixed batches, missing context and other zones
  denied; other distributions, create/delete of distributions and certificates, other buckets, bucket and
  version deletion, public access block, versioning, state deletion, other state keys, IAM and role chaining
  denied; plan role cannot write state, update the distribution, change DNS or read/write website objects.

## Apply (owner only, admin identity)

```bash
R=../wtfa-iam-rendered
# Plan role (new)
aws iam create-role --role-name wtfa-site-github-plan --assume-role-policy-document file://$R/trust-plan.json \
  --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
aws iam put-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan \
  --policy-document file://$R/plan-policy.json
# Deploy role (exists; replace trust and inline policy)
aws iam update-assume-role-policy --role-name wtfa-site-github-deploy --policy-document file://$R/trust-deploy.json
aws iam update-role --role-name wtfa-site-github-deploy --max-session-duration 3600
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy \
  --policy-document file://$R/deploy-policy.json
# Confirm no other policies are attached to either role
for r in wtfa-site-github-plan wtfa-site-github-deploy; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

The state bucket policy is applied with `aws s3api put-bucket-policy` (docs/operations.md, checklist step 2).
Then set `AWS_PLAN_ROLE_ARN` on environment `production-plan` and `AWS_ROLE_ARN` on `production`
(checklist step 5). Role names must stay `wtfa-site-*`: `scripts/check_deploy_settings.py` rejects others.

Re-render and re-apply after any change to these templates or to a pinned resource ID (for example a
certificate or distribution replaced by a local admin apply), then re-run the simulation.

The GitHub OIDC provider (`token.actions.githubusercontent.com`) is account-wide and may be shared with other
projects; check with `scripts/inventory-aws.sh` before ever removing it.
