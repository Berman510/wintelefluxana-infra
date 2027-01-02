# IAM for the WTFA website

Templates for the three GitHub Actions roles (plan, infrastructure, publish) and the state bucket policy.
Nothing here is applied by Terraform or CI (the CI roles have no IAM permissions): the owner renders the
templates, validates and simulates them, and applies them with an administrative identity. That happens
twice, both one-time: a bootstrap grant before the first deployment, and pinning after it. Everything else,
including the first deployment, runs in CI. Operational context: [docs/operations.md](../docs/operations.md).

**Never commit rendered files.** `render.py` refuses an output directory inside the repository. The rendered
JSON holds account and resource IDs (not secrets) and belongs in `../wtfa-iam-bootstrap` (bootstrap) or
`../wtfa-iam-rendered` (pinned). CI does not render or print these policies; render them locally.

## Lifecycle

1. **One-time IAM grant** (owner, admin identity): render the bootstrap policies and the publisher policy,
   which need no resource IDs, and apply them with the trust policies and the state bucket policy
   ([below](#one-time-iam-grant-before-the-first-deployment)). This is the only step that cannot be automated:
   nothing can grant itself permissions.
2. **First deployment from CI**: Actions -> "Manage production website" -> operation `apply`. The plan job
   (read-only bootstrap plan policy) plans the creations; after approval the apply job (infrastructure role)
   re-plans with the digest check and applies; then the publish job (publisher role) uploads `site/`,
   verifies the live revision and smoke-tests it.
3. **Pin** (owner, admin identity): render the steady-state policies locally from the Terraform outputs and
   replace the bootstrap policies with them ([below](#after-the-first-deployment-pin-the-policies)). The
   publisher policy needs no pinning. From then on publishing and infrastructure updates are CI only.

Re-bootstrapping is needed only if a pinned resource is replaced (new IDs), for example after a decommission
and re-create.

## Templates

| Template | Rendered as | Purpose |
|---|---|---|
| `trust-policy.json.tmpl` | `trust-plan.json`, `trust-deploy.json`, `trust-publish.json` | OIDC trust for one repository and one environment (`production-plan`, `production` or `production-publish`) |
| `bootstrap-plan-policy.json.tmpl` | `bootstrap-plan-policy.json` | One-time, until pinned: read-only plan job before the resources exist (state read + lock file, reads on CloudFront/ACM by type) |
| `bootstrap-deploy-policy.json.tmpl` | `bootstrap-deploy-policy.json` | One-time, until pinned: first deployment. Create this stack's resources (tag- and name-conditioned), never update or delete existing ones, never write website content |
| `plan-policy.json.tmpl` | `plan-policy.json` | Read-only role for the workflow's plan job: state read + lock file, read this stack's resources |
| `deploy-policy.json.tmpl` | `deploy-policy.json` | Infrastructure role for the apply job: write state, update (never create/delete) this stack's resources. No website content, invalidations, lifecycle or bucket policy changes |
| `publish-policy.json.tmpl` | `publish-policy.json` | Publisher role for the publish job: website objects in the site bucket and invalidation of the project distribution. No Terraform state, DNS, ACM or configuration changes. Needs no resource IDs: the same policy before and after the first deployment |
| `stats-policy.json.tmpl` | `stats-policy.json` (with `trust-stats.json`, environment `site-stats`) | **Proposed, not applied.** Read-only role for the website statistics workflow: `cloudwatch:GetMetricData` in us-east-1. CloudWatch cannot limit reads to one distribution: see [website-statistics.md](../docs/website-statistics.md#8-iam-requirements-and-limitations) |
| `state-bucket-policy.json.tmpl` | `state-bucket-policy.json` | State bucket resource policy: TLS only, and nobody may delete the bucket or state history |
| `render.py` | | Substitutes placeholders, checks values, optional Access Analyzer validation (read-only). `--bootstrap` renders the trust, bootstrap, publisher and state bucket policies; without it, the trust, pinned, publisher and state bucket policies |
| `simulate.py` | | Allow/deny cases via `aws iam simulate-custom-policy` (read-only, no account data): 81 pinned, 73 with `--bootstrap` (both include the 19 publisher cases). The recorded runs below predate `ltfa.bermanoc.net`: run both again when re-rendering |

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
| `REDIRECT_HOSTNAME` | `ltfa.bermanoc.net` | `scripts/wtfa_common.py` |
| `GITHUB_SUB_PREFIX` | `repo:OWNER@OWNER_ID/REPO@REPO_ID` (immutable form only) | `--github-sub-prefix` |
| `ENVIRONMENT` | `production-plan`, `production` or `production-publish` | Fixed per trust output file |

With `--bootstrap` the five resource IDs (`DISTRIBUTION_ID` to `CERTIFICATE_ARN`) are not used and not
required: the resources do not exist yet. `ACCOUNT_ID` and `ZONE_ID` then come from `--account` and
`--zone-id` (there are no Terraform outputs before the first deployment). The publisher policy uses only
`ACCOUNT_ID` and `SITE_BUCKET`, so it renders identically in both modes.

## Role design

| Role | Trusted for | Policy (bootstrap, then pinned) | Max session | Workflow requests |
|---|---|---|---|---|
| `wtfa-site-github-plan` | environment `production-plan` | `wtfa-site-plan-bootstrap`, then `wtfa-site-plan` | 3600 s | 1800 s, session `wtfa-plan-<run_id>-<attempt>` |
| `wtfa-site-github-deploy` (infrastructure) | environment `production` | `wtfa-site-deploy-bootstrap`, then `wtfa-site-deploy` | 3600 s | 3600 s, session `wtfa-deploy-<run_id>-<attempt>` |
| `wtfa-site-github-publish` | environment `production-publish` | `wtfa-site-publish` (same in both phases) | 3600 s | 1800 s, session `wtfa-publish-<run_id>-<attempt>` |
| `wtfa-site-github-stats` (proposed, only if approved) | environment `site-stats` | `wtfa-site-stats` | 3600 s | 900 s, session `wtfa-stats-<run_id>-<attempt>` |

The workflow runs Terraform through Terragrunt (`root.hcl`, `infra/terragrunt.hcl`). Terragrunt only passes
the backend settings and inputs to Terraform, which makes the same AWS calls as before, so no role needs an extra
permission for it. It has no `remote_state` block and never creates or changes the state bucket.

Each role carries exactly one inline policy at a time (for plan and infrastructure, the bootstrap one until
pinning, then the pinned one) and no managed policies. The workflow reads the role ARNs from the variables
`AWS_PLAN_ROLE_ARN`, `AWS_ROLE_ARN` and `AWS_PUBLISH_ROLE_ARN`.

**Why three roles.** The plan job runs before any human approval, so it gets a role that cannot change
anything except the state lock file: it can read state and this stack's configuration, and nothing else (it
cannot even read website objects). Infrastructure changes exist only in the apply job, which runs only for
operation `apply`, after a required reviewer approves, and only if the re-plan matches the reviewed digest.
Website content is written only by the publish job.

**Why publishing is separate from the infrastructure role.** Publishing is the routine operation; changing
infrastructure is rare. With one role, every routine publish held credentials that could write Terraform
state, change DNS records, update the distribution and certificate, and (before this change) rewrite the
bucket's lifecycle and policy. The publisher can do only what a publish needs: read the site bucket's
configuration for verification, read and write website objects (including reading old versions to restore
them), and invalidate the project distribution. It has no access to Terraform state, Route 53 or ACM, and it
does not read Terraform outputs: `scripts/publish.py` derives the bucket name (`wtfa-site-<account>-<region>`)
and finds the distribution by its alias (or `SITE_DISTRIBUTION_ID`), then verifies both before uploading. In
the other direction the infrastructure role now explicitly denies website object writes and invalidations
(`NoWebsiteContentWrites`), so neither job can do the other's work.

**Why the publisher is name- and tag-scoped and needs no IDs.** Objects are limited to the one site bucket,
whose name is derived from account and region and therefore known before the first deployment. The
distribution ID is not, so invalidation and `GetDistribution` are conditioned on the resource tag
`Project=wtfa-site`, which the publisher itself cannot set or remove (`TagResource`/`UntagResource` are
denied); the pinned infrastructure role can tag only the pinned distribution. `cloudfront:ListDistributions` supports only `*` and is needed to
find the distribution by alias. As a result the same policy works for the first deployment and afterwards:
nothing to swap when pinning, and nothing to re-render when a resource ID changes.

**Why lifecycle and bucket policy are admin-only.** The site bucket keeps previous object versions (30 days
noncurrent retention, by design) so a bad revision can be rolled back. `DeleteObjectVersion` is denied to every
CI role, but a lifecycle rule can expire versions just as well, and a bucket policy can change who may read or
write the bucket. So after the first deployment no CI role may change them: the infrastructure role denies
`s3:PutLifecycleConfiguration`, `s3:PutBucketPolicy` and `s3:DeleteBucketPolicy` (with versioning, public access
block, ownership and ACLs) in `NeverDestroyOrEscalate`, the publisher denies them too, and
`scripts/plan_guard.py` rejects any CI plan that *updates* the bucket policy, lifecycle, versioning, public
access block or ownership controls (creating them in the first deployment is allowed). Changing them is an
intentional local administrative operation (`plan_guard.py --admin`, admin identity). The trust boundary is
therefore: only the owner's admin identity can change rollback-history retention or the site bucket policy.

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

All three environments must allow only the `master` branch (`production` does today; `production-plan` and
`production-publish` are created that way in docs/operations.md), so the environment claim implies `master`.

## Why the first deployment uses a bootstrap policy

Every steady-state permission of the plan and infrastructure roles is pinned to an exact ARN (distribution,
OAC, cache policy, response headers policy, certificate, hosted zone, buckets), so those pinned policies can
only be rendered after the resources exist, and they allow updates only, never creation. The create calls
cannot be pinned: in the AWS Service Authorization Reference, `cloudfront:CreateDistribution`,
`cloudfront:CreateOriginAccessControl`, `cloudfront:CreateCachePolicy`, `cloudfront:CreateResponseHeadersPolicy`
and `acm:RequestCertificate` have no resource type, which means they need `Resource: "*"`.

So that the first deployment can still run in CI (reviewed plan, digest binding, approval, smoke test) rather
than from an admin's machine, the plan and infrastructure roles get a one-time bootstrap policy that can
create this stack and nothing else, as narrowly as the create APIs allow (tag, name, validation method and key
algorithm conditions, and explicit denies on every update and delete). It is replaced by the pinned policies
right after the first deployment, which ends the bootstrap window. The owner chose this "bootstrap, then pin"
model over a permanently tag-scoped policy (2026-12-09): the steady state stays pinned to exact IDs. The
publisher is the exception (tag- and name-scoped, see above): its permissions are limited to content and
invalidation, so it needs no bootstrap variant.

Other scoping notes (both phases):

- `route53:GetChange` is scoped to `arn:aws:route53:::change/*` (change IDs are not known in advance).
- `route53:ListHostedZones` only supports `*`, and is not needed: Terraform looks the zone up by its explicit ID
  (`GetHostedZone` on the pinned zone).
- `sts:GetCallerIdentity` needs no IAM permission; the guards use it to verify the account.

## Bootstrap deploy policy, statement by statement

| Sid | What and why |
|---|---|
| `StateBucketPreflightRead`, `StateObjectReadWrite`, `StateLockFile` | As in the pinned deploy policy: state preflight reads, Get/Put on the one state key, the lock file |
| `SiteBucketCreateAndConfigure` | `CreateBucket`, `Get*`/`List*` and the public access block, ownership, versioning, policy, encryption, lifecycle and tag writes, on the site bucket ARN only (the first deployment creates them) |
| `CloudFrontCreateTaggedDistribution` | `CreateDistribution` (`*`) only with request tag `Project=wtfa-site` |
| `CloudFrontTagNewDistribution` | `TagResource` on `distribution/*` only with request tag `Project=wtfa-site` and only the stack's tag keys. Needed because create-with-tags also authorizes `TagResource`, and the new distribution's ID is unknown |
| `CloudFrontCreateUntaggablePolicies` | `CreateOriginAccessControl`, `CreateCachePolicy`, `CreateResponseHeadersPolicy` on `*`: AWS has no resource type or condition keys for these creates |
| `CloudFrontRead` | Get/`ListTagsForResource` on any distribution, OAC, cache policy and response headers policy in the account (IDs unknown) |
| `CloudFrontRedirectFunctionRead` | Describe, get and list tags of the one redirect function. There is no `CreateFunction`: it has no resource type, so re-creating the stack from scratch creates the function with an admin identity ([operations](../docs/operations.md#the-second-name-ltfabermanocnet)) |
| `CertificateRequestForSiteOnly` | `RequestCertificate` only for `wtfa.bermanoc.net` and `ltfa.bermanoc.net` (no other names, no wildcard; the domain context must be present), DNS validation, `RSA_2048`, request tag `Project=wtfa-site` |
| `CertificateTagNew` | `AddTagsToCertificate` on us-east-1 certificates only with request tag `Project=wtfa-site` and the stack's tag keys |
| `CertificateRead` | Describe/list tags of us-east-1 certificates in the account |
| `HostedZoneRead`, `DnsChangeStatus`, `DnsSiteAliasRecordsOnly`, `DnsCertificateValidationRecordOnly` | Identical to the pinned deploy policy: the same record-scoped Route 53 conditions |
| `BucketGuardrailsOnlyOnSiteBucket` | Deny with `NotResource` = the site bucket: `CreateBucket`, public access block, ownership and versioning changes on any other bucket |
| `NeverModifyDestroyOrEscalate` | Explicit deny on `*`: every CloudFront `Update*`/`Delete*` and `UntagResource`; ACM delete, export, remove tags, `UpdateCertificateOptions`; S3 `DeleteBucket`, `DeleteBucketPolicy`, `DeleteObjectVersion`, ACLs; `iam:*`, `organizations:*`, `sts:AssumeRole` |

There is no website object or invalidation permission: the first publish runs in the publish job with the
publisher role. Because updates are denied, the bootstrap phase supports creation only: a later infrastructure
change fails on the explicit deny until the policies are pinned.

**Bootstrap plan policy.** State preflight reads, `GetObject` on the state key (no write), Get/Put/Delete on
the lock file, Get/List on the site bucket (bucket level), the same CloudFront and certificate reads as above
(by type, because the IDs are unknown) and the pinned zone. No create, write, DNS change or object access.

**Residual risk during the bootstrap window** (documented and accepted by the owner; the window ends when the
policies are pinned):

- `cloudfront:TagResource` must be allowed on `distribution/*` with request tag `Project=wtfa-site`, so a
  compromised, approved apply job could tag an unrelated distribution in the account, which the publisher
  role (a separate job and environment) could then invalidate (`CreateInvalidation` is allowed on
  `Project`-tagged distributions). Impact: cache flush and invalidation cost only. Neither role can update,
  untag or delete that distribution.
- `CreateOriginAccessControl`/`CreateCachePolicy`/`CreateResponseHeadersPolicy` on `*` could create extra
  (free, unattached) policies.
- `SiteBucketCreateAndConfigure` must allow the bucket policy and lifecycle writes to create them, so the
  bootstrap role could technically also change them. `plan_guard.py` rejects CI plans that update them, and
  the pinned infrastructure policy denies them.
- Both bootstrap roles can read the configuration of every distribution and CloudFront policy, and every
  us-east-1 certificate, in the account.

The pinned steady-state policies are unchanged by the bootstrap model.

## Deploy (infrastructure) policy, statement by statement

| Sid | What and why |
|---|---|
| `StateBucketPreflightRead` | Bucket-level reads that `scripts/state_preflight.py` and the S3 backend need on the state bucket |
| `StateObjectReadWrite` | Get/Put on the one state key `wtfa-site/production.tfstate` only. No `DeleteObject` on state |
| `StateLockFile` | Get/Put/Delete on `production.tfstate.tflock` only (native S3 locking) |
| `SiteBucketConfigurationRead` | `s3:Get*`/`s3:List*` on the site bucket ARN (bucket-level only; Terraform refresh) |
| `SiteBucketConfigurationWrite` | Encryption and tags only, so Terraform can update those resources. Bucket policy and lifecycle are admin-only (denied below) |
| `CloudFrontDistribution` | Read, update and tag this distribution only. No invalidation (publisher's job) |
| `CloudFrontPolicies` | Read and update this OAC, cache policy and response headers policy only |
| `CloudFrontRedirectFunction` | Read, update, publish and tag the one function `wtfa-site-<ACCOUNT_ID>`. Not create (AWS only accepts `Resource: "*"` for `CreateFunction`) or delete: an administrator does those |
| `Certificate` | Describe and tag this certificate only |
| `HostedZoneRead` | Read the pinned zone and its records |
| `DnsChangeStatus` | `GetChange` on `change/*` so Terraform can wait for DNS changes |
| `DnsSiteAliasRecordsOnly` | `ChangeResourceRecordSets` on the zone if every change is a `CREATE`/`UPSERT` of an `A`/`AAAA` record named exactly one of the two hostnames |
| `DnsCertificateValidationRecordOnly` | Same, for `CNAME` records matching `_*.wtfa.bermanoc.net` or `_*.ltfa.bermanoc.net` (the ACM validation records) |
| `NeverDestroyOrEscalate` | Explicit deny on `*` (see below) |
| `NoWebsiteContentWrites` | Explicit deny of `s3:PutObject`/`s3:DeleteObject` on the site bucket's objects and `cloudfront:CreateInvalidation` on any distribution: website content belongs to the publisher role only |

**DNS conditions.** The statements use the Route 53 condition keys
`route53:ChangeResourceRecordSetsNormalizedRecordNames`, `...RecordTypes` and `...Actions` with
`ForAllValues`, so every change in a batch must match; one record outside the set denies the whole batch.
`ForAllValues` also evaluates to true when the key is absent from the request, so each statement pairs it
with a `Null: false` check on all three keys: a request without them is never allowed. `DELETE` is never in
the allowed actions, so the role cannot remove any record, including its own. Wildcard records cannot slip
through the `_*` pattern: in normalized names a `*` label appears as the octal escape `\052`, which starts with
`\`, not `_`, so `\052.wtfa.bermanoc.net` never matches (the simulation covers this case).

**`NeverDestroyOrEscalate`.** An explicit deny wins over any allow, including allows added by mistake later.
It denies: deleting the site bucket; putting or deleting its bucket policy; putting a lifecycle configuration
(which also governs removing it); deleting object versions; changing versioning, the public access block,
ownership controls or ACLs; deleting the distribution, OAC, cache policy or response headers policy; deleting
or exporting certificates; all of `iam:*` and `organizations:*`; and `sts:AssumeRole` (no pivoting into other
roles). The lifecycle and bucket policy denies close the gap where a lifecycle expiration rule could remove
rollback history despite the `DeleteObjectVersion` deny (see "Why lifecycle and bucket policy are admin-only").

## Publish policy, statement by statement

| Sid | What and why |
|---|---|
| `SiteBucketVerify` | `ListBucket` and reads of the public access block, ownership controls, encryption, versioning, tags and bucket policy on the site bucket ARN: `publish.py` verifies the bucket is this project's, private and versioned before uploading |
| `SiteObjectsPublishAndRestore` | `GetObject`, `GetObjectVersion`, `PutObject`, `DeleteObject` on the site bucket's objects only. `GetObjectVersion` lets a failed publish copy the previous versions back; deletes only add delete markers (versioning keeps the content) |
| `FindDistributionByAlias` | `cloudfront:ListDistributions` on `*` (the only resource it supports), to find the one distribution whose aliases include the hostname |
| `ProjectDistributionReadAndInvalidate` | `GetDistribution`, `CreateInvalidation`, `GetInvalidation` only on distributions tagged `Project=wtfa-site` |
| `NeverRewriteHistoryOrConfiguration` | Explicit deny on `*`: `DeleteObjectVersion`, lifecycle, bucket policy (put and delete), versioning, public access block, ownership, ACLs, `DeleteBucket`; CloudFront update, delete, tag and untag of distributions; `iam:*`, `organizations:*`, `sts:AssumeRole` |

No Terraform state (not even read), no Route 53, no ACM. If the publish smoke test fails, `publish.py` restores
the object versions that were current before the upload, removes keys only the failed revision added (delete
markers; versions are kept), invalidates and re-verifies the previous revision, then fails the job.

Accepted residual risk: `ListDistributions` returns a summary of every distribution in the account (IDs,
aliases, origins). These are identifiers, not credentials; the publisher can act only on `Project`-tagged
distributions.

## Plan policy

Same state preflight reads, `GetObject` on the state key (no write), Get/Put/Delete on the lock file, and
Get/Describe/List on the pinned site bucket (bucket level), distribution, CloudFront policies, certificate and
zone. No object reads or writes, no updates, no DNS changes.

## State bucket policy

`DenyInsecureTransport` (all `s3:*` without TLS) and `DenyStateDeletion`: `s3:DeleteBucket`,
`s3:DeleteObjectVersion`, `s3:PutBucketVersioning` and `s3:PutLifecycleConfiguration` denied to `Principal: *`,
admins included, so state history cannot be destroyed by any role or by accident. `scripts/state_preflight.py`
fails closed unless the policy has these denies with the right scope: the bucket-level actions on the bucket
ARN and `DeleteObjectVersion` on `bucket/*` (matching wildcard actions such as `s3:Delete*` count), each in an
unconditional `Deny` with `Principal: "*"`. It also rejects `NotPrincipal`/`NotAction`/`NotResource`
statements and any `Allow` to a principal outside the account (other accounts, services, federated, `*`).
Decommissioning replaces this policy deliberately first.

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

This writes `trust-plan.json`, `trust-deploy.json`, `trust-publish.json`, `bootstrap-plan-policy.json`,
`bootstrap-deploy-policy.json`, `publish-policy.json` and `state-bucket-policy.json`. `render.py --validate`
exits non-zero on any Access Analyzer `ERROR` or `SECURITY_WARNING`; `simulate.py` exits non-zero on any
unexpected decision.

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
# Infrastructure role (exists; replace trust, add the bootstrap inline policy)
aws iam update-assume-role-policy --role-name wtfa-site-github-deploy --policy-document file://$R/trust-deploy.json
aws iam update-role --role-name wtfa-site-github-deploy --max-session-duration 3600
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy-bootstrap \
  --policy-document file://$R/bootstrap-deploy-policy.json
# Publisher role (new; its policy is final, no bootstrap variant)
aws iam create-role --role-name wtfa-site-github-publish --assume-role-policy-document file://$R/trust-publish.json \
  --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
aws iam put-role-policy --role-name wtfa-site-github-publish --policy-name wtfa-site-publish \
  --policy-document file://$R/publish-policy.json
# Confirm each role has exactly its one inline policy and no managed policies
for r in wtfa-site-github-plan wtfa-site-github-deploy wtfa-site-github-publish; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

Then configure GitHub (docs/operations.md): environment `production-plan` restricted to `master` with
`AWS_PLAN_ROLE_ARN`; `AWS_ROLE_ARN` and a required reviewer on `production`; environment
`production-publish` restricted to `master` with `AWS_PUBLISH_ROLE_ARN` (a required reviewer is the owner's
choice); and the repository-level variables. Role names must stay `wtfa-site-*`:
`scripts/check_deploy_settings.py` rejects others. Then run the first deployment from CI (Actions ->
"Manage production website" -> operation `apply`).

Recorded results (bootstrap and publisher policies rendered with the real IDs, 2026-12-10):

- Access Analyzer: no findings for the permission policies `bootstrap-plan-policy.json`,
  `bootstrap-deploy-policy.json` and `publish-policy.json`, or for `state-bucket-policy.json`. Trust policies:
  same reviewed findings as below.
- Simulation: 68 cases (42 bootstrap deploy, 7 bootstrap plan, 19 publisher), 0 unexpected decisions. Covered:
  tagged distribution create allowed, untagged or other-project create and tag denied; OAC/cache/response
  headers policy create allowed; every CloudFront update, untag and delete denied, including on a
  project-tagged distribution; invalidation and website object writes denied to the bootstrap role (publisher's
  job); certificate request allowed only for the exact hostname with DNS validation and the project tag (other
  names, extra SAN, wildcard, missing domain context, email validation, untagged denied); certificate delete and
  untag denied; site bucket create and public access block allowed, other buckets denied (create, public access
  block, versioning); bucket and version deletion denied; state write allowed, state delete denied; site A
  record and validation CNAME allowed, record delete, apex MX and missing record context denied; IAM and role
  chaining denied; bootstrap plan role reads only (no state write, create, certificate request, bucket create or
  DNS change). Publisher cases: see the pinned results below (identical in both modes).

## After the first deployment: pin the policies

Do this as soon as the first CI deployment has succeeded: it ends the bootstrap window. CI does not print the
pinned policies; render them locally from the Terraform outputs so they can be validated and simulated. The
publisher role keeps its policy unchanged.

Credentials: the owner's admin identity. Either read the outputs from state through Terragrunt (v1.2.4, the
pinned version; verify the download against the release's `SHA256SUMS`). Terragrunt takes the backend settings
and inputs from the environment variables below, which have no defaults, and never creates or changes the state
bucket (see docs/operations.md):

```bash
export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2 ROUTE53_ZONE_ID=<ZONE_ID> TF_STATE_REGION=us-west-2
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-$TF_STATE_REGION
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true
terragrunt --working-dir infra init   # committed provider lock only (root.hcl adds -lockfile=readonly)
terragrunt --working-dir infra output -json > ../wtfa-outputs.json
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered
```

or pass the IDs explicitly (for example as read from `terragrunt --working-dir infra output` or the AWS console):

```bash
python3 iam/render.py --out ../wtfa-iam-rendered --account <ACCOUNT_ID> --zone-id <ZONE_ID> --region us-west-2 \
  --distribution-id <DISTRIBUTION_ID> --oac-id <OAC_ID> --cache-policy-id <CACHE_POLICY_ID> \
  --response-headers-policy-id <RESPONSE_HEADERS_POLICY_ID> --certificate-arn <CERTIFICATE_ARN> \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered
```

Keep `../wtfa-outputs.json` outside the repository with the other rendered files. Both forms must produce
the same `deploy-policy.json` and `plan-policy.json`; `publish-policy.json` is identical to the bootstrap
render. Then swap each role's policy: delete its bootstrap policy, then put the pinned one (putting first
fails on the infrastructure role because of IAM's inline-policy size limit):

```bash
R=../wtfa-iam-rendered
# Swap one role at a time: delete the bootstrap policy, then put the pinned one. IAM limits a role's inline
# policies to 10,240 characters in total, and bootstrap + pinned deploy policies together exceed it, so
# "put first" fails for the infrastructure role. The role has no permissions for a few seconds; do this while
# no deployment is running. Each line runs only if the previous one succeeded.
aws iam delete-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan-bootstrap &&
aws iam put-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan \
  --policy-document file://$R/plan-policy.json &&
aws iam delete-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy-bootstrap &&
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy \
  --policy-document file://$R/deploy-policy.json
# Confirm each role now has exactly its one inline policy and no managed policies
for r in wtfa-site-github-plan wtfa-site-github-deploy wtfa-site-github-publish; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

The trust policies, session durations, publisher policy and state bucket policy from the bootstrap step stay
as they are. From then on everything (publish, infrastructure updates) is CI.

Recorded results (rendered with the real IDs, 2026-12-10):

- Access Analyzer: no findings for the permission policies `plan-policy.json`, `deploy-policy.json` and
  `publish-policy.json`, or for `state-bucket-policy.json`. Access Analyzer also caught an invalid action
  (`s3:DeleteBucketLifecycle`, which is not an IAM action) in a draft deny list; it was removed, because
  `s3:PutLifecycleConfiguration` also governs deleting the lifecycle configuration.
- Trust policies: `WARNING SPECIFIC_GITHUB_REPO_AND_BRANCH_RECOMMENDED` and
  `SUGGESTION CONFIRM_AUDIENCE_CLAIM_TYPE`. Reviewed as a false positive: the checker does not parse GitHub's
  immutable subject format. The condition is an exact `StringEquals` on repository and environment, and all
  three environments are restricted to `master`.
- Simulation: 70 cases (43 infrastructure, 8 plan, 19 publisher), 0 unexpected decisions. Covered: site
  A/AAAA and validation CNAME allowed; deletes, apex/MX/NS/SOA, other subdomains, wildcards, mixed batches,
  missing context and other zones denied; other distributions, create/delete of distributions and
  certificates, other buckets, bucket and version deletion, public access block, versioning, lifecycle and
  bucket policy changes, website object writes and deletes, invalidation, state deletion, other state keys, IAM
  and role chaining denied for the infrastructure role (encryption settings allowed); plan role cannot write
  state, update the distribution, change DNS or read/write website objects. Publisher: object upload, delete
  (version kept), old-version read, versioning read, distribution lookup and invalidation of the project
  distribution allowed; invalidation of an untagged distribution, version deletion, lifecycle, bucket policy
  and versioning changes, other buckets, Terraform state read and write, distribution update and tagging, DNS
  changes, certificate requests and IAM denied.

**Fallback: stack created locally by an admin.** If the first deployment was done with the local admin
procedure in docs/operations.md instead of CI, skip the bootstrap policies: create the plan and publisher
roles and update the infrastructure role's trust and session duration as in the one-time grant above, apply
the state bucket policy, and put `wtfa-site-plan`, `wtfa-site-deploy` and `wtfa-site-publish` directly
(nothing to delete).

## Changes later

Re-render, re-simulate and re-apply the pinned policies after any change to these templates or to a pinned
resource ID (for example a certificate or distribution replaced by a local admin apply, which the CI roles
cannot do). If the pinned resources are gone and must be created again (after a decommission and re-create),
repeat the bootstrap: put the bootstrap policies back, deploy from CI, and pin again. The publisher policy
does not depend on resource IDs and needs re-applying only when its template changes.

**Activating the publisher role on an existing deployment** (owner only, admin identity; nothing here is done
by CI, and the order matters):

1. Create the GitHub environment `production-publish`, restricted to `master`. A required reviewer is the
   owner's choice: recommended for parity with `production`, or none if one approval per `apply` is
   preferred (content comes only from protected `master`).
2. Render and simulate (pinned mode, as in
   [pinning](#after-the-first-deployment-pin-the-policies)), then create the role and set its variable:

   ```bash
   R=../wtfa-iam-rendered
   aws iam create-role --role-name wtfa-site-github-publish --assume-role-policy-document file://$R/trust-publish.json \
     --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
   aws iam put-role-policy --role-name wtfa-site-github-publish --policy-name wtfa-site-publish \
     --policy-document file://$R/publish-policy.json
   gh variable set AWS_PUBLISH_ROLE_ARN --repo Berman510/wintelefluxana-infra --env production-publish \
     --body "arn:aws:iam::<ACCOUNT_ID>:role/wtfa-site-github-publish"
   ```

3. Merge the change that adds the publish job. Without steps 1 and 2 the publish job fails closed (no
   environment variable, or no role to assume).
4. Replace the infrastructure role's pinned policy with the new `deploy-policy.json` (same policy name, so it
   is replaced in place and stays within the inline size limit). Do this after the merge: before it, the old
   workflow still publishes with the infrastructure role, which the new policy denies.

   ```bash
   aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy \
     --policy-document file://$R/deploy-policy.json
   ```

5. Run operation `publish` from CI to verify the publisher end to end, then operation `plan` to confirm there
   is no drift.

The GitHub OIDC provider (`token.actions.githubusercontent.com`) is account-wide and may be shared with other
projects; check with `scripts/inventory-aws.sh` before ever removing it.
