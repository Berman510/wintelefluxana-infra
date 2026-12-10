# IAM for the WTFA website

Templates for the two GitHub Actions roles and the state bucket policy. Nothing here is applied by Terraform
or CI (the CI roles have no IAM permissions): the owner renders the templates, validates and simulates them,
and applies them with an administrative identity. That happens twice, both one-time: a bootstrap grant before
the first deployment, and pinning after it. Everything else, including the first deployment, runs in CI.
Operational context: [docs/operations.md](../docs/operations.md).

**Never commit rendered files.** `render.py` refuses an output directory inside the repository. The rendered
JSON holds account and resource IDs (not secrets) and belongs in `../wtfa-iam-bootstrap` (bootstrap) or
`../wtfa-iam-rendered` (pinned).

## Lifecycle

1. **One-time IAM grant** (owner, admin identity): render the bootstrap policies, which need no resource IDs,
   and apply them with the trust policies and the state bucket policy
   ([below](#one-time-iam-grant-before-the-first-deployment)). This is the only step that cannot be automated:
   nothing can grant itself permissions.
2. **First deployment from CI**: Actions -> "Manage production website" -> operation `apply`. The plan job
   (read-only bootstrap plan policy) plans the creations; after approval the deploy job re-plans with the
   digest check, applies, publishes, smoke-tests, and prints the pinned steady-state policies in the job
   summary.
3. **Pin** (owner, admin identity): replace the bootstrap policies with the steady-state policies pinned to
   the created resources ([below](#after-the-first-deployment-pin-the-policies)). From then on publishing and
   infrastructure updates are CI only.

Re-bootstrapping is needed only if a pinned resource is replaced (new IDs), for example after a decommission
and re-create.

## Templates

| Template | Rendered as | Purpose |
|---|---|---|
| `trust-policy.json.tmpl` | `trust-plan.json`, `trust-deploy.json` | OIDC trust for one repository and one environment (`production-plan` or `production`) |
| `bootstrap-plan-policy.json.tmpl` | `bootstrap-plan-policy.json` | One-time, until pinned: read-only plan job before the resources exist (state read + lock file, reads on CloudFront/ACM by type) |
| `bootstrap-deploy-policy.json.tmpl` | `bootstrap-deploy-policy.json` | One-time, until pinned: first deployment. Create this stack's resources (tag- and name-conditioned), never update or delete existing ones |
| `plan-policy.json.tmpl` | `plan-policy.json` | Read-only role for the workflow's plan job: state read + lock file, read this stack's resources |
| `deploy-policy.json.tmpl` | `deploy-policy.json` | Deploy job: write state, update (never create/delete) this stack's resources, publish `site/` |
| `state-bucket-policy.json.tmpl` | `state-bucket-policy.json` | State bucket resource policy: TLS only, and nobody may delete the bucket or state history |
| `render.py` | | Substitutes placeholders, checks values, optional Access Analyzer validation (read-only). `--bootstrap` renders the trust, bootstrap and state bucket policies |
| `simulate.py` | | Allow/deny cases via `aws iam simulate-custom-policy` (read-only, no account data): 47 pinned, 49 with `--bootstrap` |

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

With `--bootstrap` the five resource IDs (`DISTRIBUTION_ID` to `CERTIFICATE_ARN`) are not used and not
required: the resources do not exist yet. `ACCOUNT_ID` and `ZONE_ID` then come from `--account` and
`--zone-id` (there are no Terraform outputs before the first deployment).

## Role design

| Role | Trusted for | Policy (bootstrap, then pinned) | Max session | Workflow requests |
|---|---|---|---|---|
| `wtfa-site-github-plan` | environment `production-plan` | `wtfa-site-plan-bootstrap`, then `wtfa-site-plan` | 3600 s | 1800 s, session `wtfa-plan-<run_id>-<attempt>` |
| `wtfa-site-github-deploy` | environment `production` | `wtfa-site-deploy-bootstrap`, then `wtfa-site-deploy` | 3600 s | 3600 s, session `wtfa-deploy-<run_id>-<attempt>` |

Each role carries exactly one inline policy at a time (the bootstrap one until pinning, then the pinned one)
and no managed policies.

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
The trust policies are the same in the bootstrap and pinned phases. Get the prefix with:

```bash
gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix
```

Both environments must allow only the `master` branch (`production` does today; `production-plan` is created
that way in docs/operations.md), so the environment claim implies `master`.

## Why the first deployment uses a bootstrap policy

Every steady-state permission is pinned to an exact ARN (distribution, OAC, cache policy, response headers
policy, certificate, hosted zone, buckets), so the pinned policies can only be rendered after the resources
exist, and they allow updates only, never creation. The create calls cannot be pinned: in the AWS Service
Authorization Reference, `cloudfront:CreateDistribution`, `cloudfront:CreateOriginAccessControl`,
`cloudfront:CreateCachePolicy`, `cloudfront:CreateResponseHeadersPolicy` and `acm:RequestCertificate` have no
resource type, which means they need `Resource: "*"`.

So that the first deployment can still run in CI (reviewed plan, digest binding, approval, smoke test) rather
than from an admin's machine, the roles get a one-time bootstrap policy that can create this stack and
nothing else, as narrowly as the create APIs allow (tag, name, validation method and key algorithm
conditions, and explicit denies on every update and delete). It is replaced by the pinned policies right after
the first deployment, which ends the bootstrap window. The owner chose this "bootstrap, then pin" model over a
permanently tag-scoped policy (2026-12-09): the steady state stays pinned to exact IDs.

Other scoping notes (both phases):

- `route53:GetChange` is scoped to `arn:aws:route53:::change/*` (change IDs are not known in advance).
- `route53:ListHostedZones` only supports `*`, and is not needed: Terraform looks the zone up by its explicit ID
  (`GetHostedZone` on the pinned zone).
- `sts:GetCallerIdentity` needs no IAM permission; the guards use it to verify the account.

## Bootstrap deploy policy, statement by statement

| Sid | What and why |
|---|---|
| `StateBucketPreflightRead`, `StateObjectReadWrite`, `StateLockFile` | As in the pinned deploy policy: state preflight reads, Get/Put on the one state key, the lock file |
| `SiteBucketCreateAndConfigure` | `CreateBucket`, `Get*`/`List*` and the public access block, ownership, versioning, policy, encryption, lifecycle and tag writes, on the site bucket ARN only |
| `SiteObjectsPublish` | Get/Put/Delete objects in the site bucket (the first publish) |
| `CloudFrontCreateTaggedDistribution` | `CreateDistribution` (`*`) only with request tag `Project=wtfa-site` |
| `CloudFrontTagNewDistribution` | `TagResource` on `distribution/*` only with request tag `Project=wtfa-site` and only the stack's tag keys. Needed because create-with-tags also authorizes `TagResource`, and the new distribution's ID is unknown |
| `CloudFrontCreateUntaggablePolicies` | `CreateOriginAccessControl`, `CreateCachePolicy`, `CreateResponseHeadersPolicy` on `*`: AWS has no resource type or condition keys for these creates |
| `CloudFrontRead` | Get/`ListTagsForResource` on any distribution, OAC, cache policy and response headers policy in the account (IDs unknown) |
| `CloudFrontInvalidateTaggedDistribution` | `CreateInvalidation`/`GetInvalidation` only on distributions tagged `Project=wtfa-site` (the first publish) |
| `CertificateRequestForSiteOnly` | `RequestCertificate` only for exactly `wtfa.bermanoc.net` (no extra SANs, no wildcard; the domain context must be present), DNS validation, `RSA_2048`, request tag `Project=wtfa-site` |
| `CertificateTagNew` | `AddTagsToCertificate` on us-east-1 certificates only with request tag `Project=wtfa-site` and the stack's tag keys |
| `CertificateRead` | Describe/list tags of us-east-1 certificates in the account |
| `HostedZoneRead`, `DnsChangeStatus`, `DnsSiteAliasRecordsOnly`, `DnsCertificateValidationRecordOnly` | Identical to the pinned deploy policy: the same record-scoped Route 53 conditions |
| `BucketGuardrailsOnlyOnSiteBucket` | Deny with `NotResource` = the site bucket: `CreateBucket`, public access block, ownership and versioning changes on any other bucket |
| `NeverModifyDestroyOrEscalate` | Explicit deny on `*`: every CloudFront `Update*`/`Delete*` and `UntagResource`; ACM delete, export, remove tags, `UpdateCertificateOptions`; S3 `DeleteBucket`, `DeleteBucketPolicy`, `DeleteObjectVersion`, ACLs; `iam:*`, `organizations:*`, `sts:AssumeRole` |

Because updates are denied, the bootstrap phase supports creation and publishing only: a later infrastructure
change fails on the explicit deny until the policies are pinned.

**Bootstrap plan policy.** State preflight reads, `GetObject` on the state key (no write), Get/Put/Delete on
the lock file, Get/List on the site bucket (bucket level), the same CloudFront and certificate reads as above
(by type, because the IDs are unknown) and the pinned zone. No create, write, DNS change or object access.

**Residual risk during the bootstrap window** (documented and accepted by the owner; the window ends when the
policies are pinned):

- `cloudfront:TagResource` must be allowed on `distribution/*` with request tag `Project=wtfa-site`, so a
  compromised, approved deploy job could tag an unrelated distribution in the account and then create
  invalidations on it (`CreateInvalidation` is allowed on `Project`-tagged distributions). Impact: cache flush
  and invalidation cost only. It cannot update, untag or delete that distribution.
- `CreateOriginAccessControl`/`CreateCachePolicy`/`CreateResponseHeadersPolicy` on `*` could create extra
  (free, unattached) policies.
- Both bootstrap roles can read the configuration of every distribution and CloudFront policy, and every
  us-east-1 certificate, in the account.

The pinned steady-state policies are unchanged by the bootstrap model.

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

## One-time IAM grant (before the first deployment)

Prerequisites: the state bucket exists (`scripts/bootstrap-state.sh`), AWS CLI credentials are the owner's
admin identity, and the deploy role `wtfa-site-github-deploy` has no policies (the old over-broad inline
policy `wtfa-site-deploy` was deleted on 2026-12-09). Validation and simulation need
`access-analyzer:ValidatePolicy` and `iam:SimulateCustomPolicy`; both are read-only.

Render, validate and simulate (no resource IDs needed):

```bash
python3 iam/render.py --bootstrap --out ../wtfa-iam-bootstrap --account <ACCOUNT_ID> --zone-id <ZONE_ID> \
  --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-bootstrap --bootstrap
```

This writes `trust-plan.json`, `trust-deploy.json`, `bootstrap-plan-policy.json`,
`bootstrap-deploy-policy.json` and `state-bucket-policy.json`. `render.py --validate` exits non-zero on any
Access Analyzer `ERROR` or `SECURITY_WARNING`; `simulate.py` exits non-zero on any unexpected decision.

Apply:

```bash
R=../wtfa-iam-bootstrap
export AWS_ACCOUNT_ID=<ACCOUNT_ID> TF_STATE_REGION=us-west-2
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-$TF_STATE_REGION
# State bucket policy. put-bucket-policy replaces the whole policy: check the current one first.
aws s3api get-bucket-policy --bucket "$TF_STATE_BUCKET" --expected-bucket-owner "$AWS_ACCOUNT_ID" \
  --query Policy --output text
aws s3api put-bucket-policy --bucket "$TF_STATE_BUCKET" --expected-bucket-owner "$AWS_ACCOUNT_ID" \
  --policy file://$R/state-bucket-policy.json
python3 scripts/state_preflight.py   # must print "State bucket ... verified"
# Plan role (new)
aws iam create-role --role-name wtfa-site-github-plan --assume-role-policy-document file://$R/trust-plan.json \
  --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
aws iam put-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan-bootstrap \
  --policy-document file://$R/bootstrap-plan-policy.json
# Deploy role (exists; replace trust, add the bootstrap inline policy)
aws iam update-assume-role-policy --role-name wtfa-site-github-deploy --policy-document file://$R/trust-deploy.json
aws iam update-role --role-name wtfa-site-github-deploy --max-session-duration 3600
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy-bootstrap \
  --policy-document file://$R/bootstrap-deploy-policy.json
# Confirm each role has exactly its one bootstrap inline policy and no managed policies
for r in wtfa-site-github-plan wtfa-site-github-deploy; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

Then configure GitHub (docs/operations.md): environment `production-plan` restricted to `master` with
`AWS_PLAN_ROLE_ARN`, `AWS_ROLE_ARN` and a required reviewer on `production`, and the repository-level
variables. Role names must stay `wtfa-site-*`: `scripts/check_deploy_settings.py` rejects others. Then run
the first deployment from CI (Actions -> "Manage production website" -> operation `apply`).

Recorded results (bootstrap policies rendered with the real IDs, 2026-12-09):

- Access Analyzer: no findings for the permission policies `bootstrap-plan-policy.json` and
  `bootstrap-deploy-policy.json`. Trust policies: same reviewed findings as below.
- Simulation: 49 cases (42 bootstrap deploy, 7 bootstrap plan), 0 unexpected decisions. Covered: tagged
  distribution create allowed, untagged or other-project create and tag denied; OAC/cache/response headers
  policy create allowed; every CloudFront update, untag and delete denied, including on a project-tagged
  distribution; invalidation only on project-tagged distributions; certificate request allowed only for the
  exact hostname with DNS validation and the project tag (other names, extra SAN, wildcard, missing domain
  context, email validation, untagged denied); certificate delete and untag denied; site bucket create and
  public access block allowed, other buckets denied (create, public access block, versioning); bucket and
  version deletion denied; publish and state write allowed, state delete denied; site A record and validation
  CNAME allowed, record delete, apex MX and missing record context denied; IAM and role chaining denied;
  bootstrap plan role reads only (no state write, create, certificate request, bucket create or DNS change).

## After the first deployment: pin the policies

Do this as soon as the first CI deployment has succeeded: it ends the bootstrap window. The deploy job's
summary ("Steady-state IAM policies") shows the pinned `deploy-policy.json` and `plan-policy.json` rendered
from the Terraform outputs; render them locally as well so they can be validated and simulated.

Credentials: the owner's admin identity. Either read the outputs from state (after `terraform -chdir=infra
init` with the backend settings from docs/operations.md):

```bash
terraform -chdir=infra output -json > ../wtfa-outputs.json
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered
```

or pass the IDs shown in the job summary's policies explicitly (no Terraform needed):

```bash
python3 iam/render.py --out ../wtfa-iam-rendered --account <ACCOUNT_ID> --zone-id <ZONE_ID> --region us-west-2 \
  --distribution-id <DISTRIBUTION_ID> --oac-id <OAC_ID> --cache-policy-id <CACHE_POLICY_ID> \
  --response-headers-policy-id <RESPONSE_HEADERS_POLICY_ID> --certificate-arn <CERTIFICATE_ARN> \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered
```

Compare the rendered `deploy-policy.json` and `plan-policy.json` with the job summary; they must be
identical. Then swap each role's policy: delete its bootstrap policy, then put the pinned one (putting first fails
on the deploy role because of IAM's inline-policy size limit):

```bash
R=../wtfa-iam-rendered
# Swap one role at a time: delete the bootstrap policy, then put the pinned one. IAM limits a role's inline
# policies to 10,240 characters in total, and bootstrap + pinned deploy policies together exceed it, so
# "put first" fails for the deploy role. The role has no permissions for a few seconds; do this while no
# deployment is running. Each line runs only if the previous one succeeded.
aws iam delete-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan-bootstrap &&
aws iam put-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan \
  --policy-document file://$R/plan-policy.json &&
aws iam delete-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy-bootstrap &&
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy \
  --policy-document file://$R/deploy-policy.json
# Confirm each role now has exactly its pinned inline policy and no managed policies
for r in wtfa-site-github-plan wtfa-site-github-deploy; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

The trust policies, session durations and state bucket policy from the bootstrap step stay as they are. From
then on everything (publish, infrastructure updates) is CI.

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

**Fallback: stack created locally by an admin.** If the first deployment was done with the local admin
procedure in docs/operations.md instead of CI, skip the bootstrap policies: create the plan role and update
the deploy role's trust and session duration as in the one-time grant above, apply the state bucket policy,
and put `wtfa-site-plan` and `wtfa-site-deploy` directly (nothing to delete).

## Changes later

Re-render, re-simulate and re-apply the pinned policies after any change to these templates or to a pinned
resource ID (for example a certificate or distribution replaced by a local admin apply, which the CI roles
cannot do). If the pinned resources are gone and must be created again (after a decommission and re-create),
repeat the bootstrap: put the bootstrap policies back, deploy from CI, and pin again.

The GitHub OIDC provider (`token.actions.githubusercontent.com`) is account-wide and may be shared with other
projects; check with `scripts/inventory-aws.sh` before ever removing it.
