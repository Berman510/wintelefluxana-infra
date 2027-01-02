# Operations runbook

Production: `https://wtfa.bermanoc.net`. Private S3 bucket `wtfa-site-<ACCOUNT_ID>-us-west-2` (versioned,
noncurrent versions kept 30 days) -> CloudFront with Origin Access Control -> ACM certificate in us-east-1 ->
Route 53 A/AAAA aliases and one ACM validation CNAME in the existing public `bermanoc.net` zone, and the same
for [`ltfa.bermanoc.net`](#the-second-name-ltfabermanocnet), which redirects to the site. Terraform
state: `s3://wtfa-tfstate-<ACCOUNT_ID>-us-west-2/wtfa-site/production.tfstate` with a native S3 lock file
(`.tflock`).

All commands are bash (Git Bash works on Windows; use `python` if `python3` is not on your PATH). Run them
from the repository root unless noted. Placeholders: `<ACCOUNT_ID>`, `<ZONE_ID>`, `<DISTRIBUTION_ID>`,
`<SITE_BUCKET>`, `<STATE_BUCKET>`, `<VERSION_ID>`, `<EMAIL>`. Keep plans, state copies, Terraform outputs and
rendered IAM policies in `../wtfa-work`, `../wtfa-iam-bootstrap` or `../wtfa-iam-rendered` (outside the
repository) and never commit them.

Related: [iam/README.md](../iam/README.md) (roles and policies), [decommission.md](decommission.md)
(removing everything), [security-review.md](security-review.md) (findings and accepted risks).

## Status: what is implemented and what the owner must do

| Implemented and verified in this repository | Requires owner configuration (not done by code) |
|---|---|
| Credential-free CI (`validate`): secret scan, site checks and published-content scan, pinned-component inventory, unit tests, shellcheck, actionlint, `terraform fmt/validate/test`, tflint, Trivy; CodeQL; weekly Security workflow ([security-scanning.md](security-scanning.md)) | Remove the over-broad inline policy on the existing deploy role (checklist step 1): **done 2026-12-09** |
| Manual `plan` / `publish` / `apply` workflow: read-only `plan` job, `apply` job (infrastructure only, reviewed-digest check, no destroy), `publish` job (content only, separate publisher role) | Apply the state bucket deletion-deny policy (step 2) |
| Plan guard (rejects CI updates to bucket guardrails: policy, lifecycle, versioning, public access block, ownership), state preflight, publish verification and smoke test (all fail closed) | One-time IAM grant: plan role, publisher role and bootstrap policies (step 3) |
| Automatic restore of the previous content revision when the post-publish smoke test fails | GitHub variables, `production-plan` / `production` / `production-publish` environments, required reviewer (step 4) |
| One-time bootstrap IAM templates (simulation: 73 cases including 19 publisher cases) so CI can do the first deployment | Run the first deployment from CI and approve it (step 5) |
| Pinned steady-state IAM templates, renderer and policy simulation (81 cases including 19 publisher cases); rendered locally only, never printed in the workflow | Pin the policies and remove the bootstrap policies (step 6) |
| Publisher policy without resource IDs (identical before and after the first deployment, no Terraform state, DNS or ACM access) | Repository hardening settings (step 7), AWS Budget (step 8) |
| `prevent_destroy` on the site bucket, distribution and validation record; read-only AWS inventory (`scripts/inventory-aws.sh`) | Activate the publisher on the live stack (step 9) |

**Status (2026-12-10): deployed.** Steps 1-7 are done: the first deployment ran from CI (`apply`), the roles
carry only their pinned policies (`wtfa-site-plan`, `wtfa-site-deploy`), and a `publish` run on the pinned
policies succeeded. Step 8 (AWS Budget) is still open. Step 9 (separate publisher role, after the
post-deployment review) is **not done** and needs the owner's approval. Do steps 9a and 9b before merging the
workflow with the separate `publish` job: without the role and `AWS_PUBLISH_ROLE_ARN`, publishing fails closed.

**Lifecycle.** The first deployment is done by CI, not locally. Only a few steps need the owner's admin
identity, because nothing can grant itself permissions: the one-time IAM grant before it (step 3, including
the publisher role), pinning after it (step 6), and changes to the website bucket's guardrails (bucket policy,
lifecycle, versioning, public access block, ownership), which CI may create once but never update (see
[Infrastructure changes](#infrastructure-changes)). From then on publishing and infrastructure updates run only
in CI. Re-bootstrapping (steps 3, 5, 6 again) is only needed if a pinned resource is re-created with new IDs,
for example after a decommission; the publisher role and its policy do not change.

## Threat model and trust boundaries

The site is public, static, read-only content with no forms, backend or secrets. What needs protecting:

- **DNS integrity of `bermanoc.net`**: a shared zone. Automation may only create/upsert the A/AAAA records for
  `wtfa.bermanoc.net` and `ltfa.bermanoc.net` and their `_*` validation CNAMEs; it can never delete records.
- **Site content integrity**: only reviewed commits on `master` are published; every file is hash-checked live.
  If the live check fails, the publish job restores the previous revision's recorded S3 versions and verifies
  them live again.
- **Rollback history**: noncurrent object versions are kept 30 days (lifecycle rule, by design). No CI role
  can delete object versions or change the lifecycle rule, bucket policy, versioning, public access block or
  ownership of the site bucket after creation: the pinned infrastructure policy and the publisher policy deny
  those writes, and the plan guard rejects CI plans that update them. Only the owner's admin identity can
  shorten retention or change the bucket policy (locally, `plan_guard.py --admin`). The bootstrap deploy
  policy may still create these settings, once, during the first deployment.
- **AWS account blast radius**: the account also holds unrelated CloudFront distributions, certificates and
  buckets. In steady state the plan and infrastructure roles are pinned to this stack's ARNs; they cannot
  create or delete CloudFront/ACM resources or buckets, delete DNS records or object versions, or touch IAM.
  The publisher role is scoped by name and tag instead of IDs: objects in the site bucket
  `wtfa-site-<ACCOUNT_ID>-us-west-2` only, and `GetDistribution`/`CreateInvalidation`/`GetInvalidation` only on
  distributions tagged `Project=wtfa-site`. It can list (metadata only) all distributions to find this one by
  its alias. It has no Terraform state, DNS, ACM or IAM access.
- **Bootstrap window** (from the one-time IAM grant, step 3, until pinning, step 6): the plan and
  infrastructure roles carry the bootstrap policies instead (the publisher policy is the same in both phases).
  The deploy role may create a distribution only with the request tag
  `Project=wtfa-site`; create an OAC, cache policy and response headers policy (`Resource: "*"`: AWS offers no
  resource type or condition keys for these creates); request a certificate only for exactly
  `wtfa.bermanoc.net` with DNS validation, `RSA_2048` and tag `Project=wtfa-site`; create and configure only
  the site bucket; and make the same record-scoped Route 53 changes as in steady state. It cannot write website
  objects or invalidate. It is explicitly denied
  every CloudFront `Update*`/`Delete*`/`UntagResource`, ACM delete/export/remove-tags/`UpdateCertificateOptions`,
  S3 `DeleteBucket`/`DeleteObjectVersion`/ACLs, `iam:*`, `organizations:*` and `sts:AssumeRole`. Residual
  risk, accepted by the owner: `cloudfront:TagResource` is allowed on `distribution/*` with the request tag
  `Project=wtfa-site` (create-with-tags needs it and the new ID is unknown), so a compromised, approved deploy
  job could tag an unrelated distribution, which the publisher role could then invalidate (cost and cache flush
  only; neither role can update or delete it). It could also create extra unattached, free CloudFront policies, and both bootstrap
  roles can read (Get/List/Describe) all distributions, CloudFront policies and us-east-1 certificates in the
  account. Keep the window short: pin right after the first deployment succeeds.
- **Terraform state**: versioned, private, TLS-only; a bucket policy denies deletion of the bucket and of state
  versions to every principal. The publisher role cannot read or write it.
- **Deployment credentials**: none stored. GitHub OIDC issues short-lived sessions (30 min plan, 60 min
  infrastructure apply, 30 min publish).
- **Public workflow logs**: the plan output shows the account ID, bucket names, zone ID, distribution ID and
  resource ARNs. These are identifiers, not credentials, and hiding them is not an access-control boundary;
  the workflow no longer renders IAM policies into the job summary (render them locally, checklist step 6).

Trust boundaries, least to most trusted:

1. **Pull request CI**: untrusted code (forks included). No AWS access, no secrets beyond the read-only
   `GITHUB_TOKEN` (`contents: read`), no `id-token`.
2. **`master` + environment approval**: only `master` can use the `production-plan`, `production` and
   `production-publish` environments; the `apply` job waits for a required reviewer in `production`
   (`production-publish` has one too if the owner configured it, step 9a).
3. **OIDC roles**, three identities, each trusted for exactly one repository and environment and used by one
   job: `wtfa-site-github-plan` (`production-plan`; read-only plus state lock, in both phases),
   `wtfa-site-github-deploy` (`production`; infrastructure updates only, no website content writes or
   invalidations; during the bootstrap window, the tag- and name-scoped creates above) and
   `wtfa-site-github-publish` (`production-publish`; website objects and invalidation only, no state, DNS or
   certificates).
4. **Admin identity (owner only, local)**: IAM (the one-time grant, the publisher role and pinning), deletions,
   replacements, bucket guardrail changes (lifecycle, bucket policy, versioning, public access block,
   ownership), recovery, and the local first-deployment fallback. Never used in GitHub Actions.

## Prerequisites and owner configuration checklist

Tools: AWS CLI v2, Terraform 1.15.5 and Terragrunt 1.2.4 (as pinned in the workflows), Python 3.11+, Git,
`gh`. Do steps 1-6 in order; steps 7 and 8 are independent of them. Step 9 applies only to the stack that was
deployed before the publisher role existed; a fresh setup gets the publisher role in steps 3 and 4.

### Local administrative credentials

Owner steps that use the AWS CLI (rendering and validating IAM policies, `iam/simulate.py`, the state bucket
bootstrap, the read-only inventory, the IAM grants below) must run with **temporary credentials of a non-root
administrative identity**. Never with the account root user, and never with long-lived access keys.
`iam/render.py --validate`, `iam/simulate.py`, `scripts/inventory_aws.py` and `scripts/bootstrap-state.sh`
refuse to run when the caller is the root user.

**Migration away from root access keys** (the owner does this by hand; nothing in this repository reads, prints,
rotates or deletes credentials):

1. Sign in to the console as the root user with MFA. If root has no MFA device, add one first
   (IAM -> Security credentials).
2. Create a non-root administrative identity with no long-lived keys. Either option is free and adds no
   billable service:
   - **IAM Identity Center** (recommended): enable it, create your user with MFA, and assign it to this account
     with a permission set (`AdministratorAccess`, or narrower once the work is known). Locally:
     `aws configure sso --profile wtfa-admin`, then `aws sso login --profile wtfa-admin` whenever the session
     has expired.
   - **Console-only IAM user**: an IAM user with a console password, MFA and administrator permissions, but
     **no access keys**. Locally: `aws login --profile wtfa-admin` (AWS CLI v2.32 or later) opens the browser
     and returns temporary credentials.
3. Use it for every owner command: `export AWS_PROFILE=wtfa-admin`. Check it before anything else:
   ```bash
   aws sts get-caller-identity --query Arn --output text
   # expected: arn:aws:sts::<ACCOUNT_ID>:assumed-role/AWSReservedSSO_.../<you>  or  arn:aws:iam::<ACCOUNT_ID>:user/<you>
   # never:    arn:aws:iam::<ACCOUNT_ID>:root
   ```
4. In the console, as root: IAM -> Security credentials -> Access keys -> **Deactivate** the root access key.
   Work normally for a few days with the new profile; anything that still used the root key will fail and
   show what to move. Then **Delete** the key.
5. Remove the root key from the local AWS CLI configuration (`~/.aws/credentials`, usually the `[default]`
   profile) and from any other machine or tool it was copied to.
6. Optional: review CloudTrail event history for `userIdentity.type = Root` with the new profile to see what the
   key was used for.

Install Terragrunt v1.2.4 from its GitHub release and check the binary against the release's `SHA256SUMS`
before use (CI pins the same version and hash in `scripts/ci/install-tools.sh`). Every operational Terraform
command against the production state (`init`, `plan`, `apply`, `show`, `output`, `state`, `force-unlock`,
`import`, `destroy`) runs through Terragrunt: `root.hcl` and `infra/terragrunt.hcl` supply the backend bucket
and region (`-backend-config`), `-lockfile=readonly` and `-input=false` on `init`, `-lock-timeout=5m` on
`plan`/`apply`, and the module inputs. The state key stays `wtfa-site/production.tfstate` and Terragrunt never
creates or changes the state bucket (no `remote_state` block). Inputs come only from these environment
variables, with no defaults: a missing one stops Terragrunt before Terraform runs (`TF_VAR_*` are not used):

```bash
export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2 ROUTE53_ZONE_ID=<ZONE_ID>
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-us-west-2 TF_STATE_REGION=us-west-2
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true   # raw Terraform output, no auto-init
```

Run from `infra/` (`cd infra && terragrunt plan`) or from the repository root with
`terragrunt --working-dir infra <command>`. `terraform fmt`, `validate` and `test` (no backend, no AWS) stay
plain Terraform.

### 1. Interim: remove the over-broad deploy policy

The existing `wtfa-site-github-deploy` role carried an inline policy `wtfa-site-deploy` that allowed CloudFront
update/delete/invalidation and `acm:DeleteCertificate` on `*`, which reached the account's unrelated
distributions and certificates. The bootstrap policy (step 3) and then the pinned policy (step 6, same name
`wtfa-site-deploy`) replace it.

**Done 2026-12-09**: the policy was deleted (the role later received the bootstrap and then the pinned policy). The commands are kept for
reference and to confirm the state before step 3 (both list commands should print empty lists):

```bash
aws iam list-role-policies --role-name wtfa-site-github-deploy
aws iam list-attached-role-policies --role-name wtfa-site-github-deploy
aws iam delete-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy   # done
```

Detach any managed policy the second command lists as well. The deploy workflow cannot run until step 3.

### 2. Deletion-deny policy on the existing state bucket

The state bucket was bootstrapped before `DenyStateDeletion` existed, so `scripts/state_preflight.py` (run by
the plan and apply jobs) fails until the policy is applied. `put-bucket-policy` replaces the whole policy: check the
current one first (it should contain only the TLS deny).

```bash
export AWS_ACCOUNT_ID=<ACCOUNT_ID> TF_STATE_REGION=us-west-2
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-$TF_STATE_REGION
mkdir -p ../wtfa-work
aws s3api get-bucket-policy --bucket "$TF_STATE_BUCKET" --expected-bucket-owner "$AWS_ACCOUNT_ID" --query Policy --output text
python3 -c 'import string,sys; print(string.Template(open("iam/state-bucket-policy.json.tmpl").read()).substitute(STATE_BUCKET=sys.argv[1]))' \
  "$TF_STATE_BUCKET" > ../wtfa-work/state-bucket-policy.json
aws accessanalyzer validate-policy --policy-type RESOURCE_POLICY \
  --validate-policy-resource-type AWS::S3::Bucket --policy-document file://../wtfa-work/state-bucket-policy.json
aws s3api put-bucket-policy --bucket "$TF_STATE_BUCKET" --expected-bucket-owner "$AWS_ACCOUNT_ID" \
  --policy file://../wtfa-work/state-bucket-policy.json
python3 scripts/state_preflight.py   # must print "State bucket ... verified"
```

From now on nobody, including admins, can delete the bucket or state versions, suspend versioning or add a
lifecycle rule without first replacing this policy (see [decommission.md](decommission.md)). The bootstrap
render in step 3 also writes the same policy as `../wtfa-iam-bootstrap/state-bucket-policy.json`; either file
can be applied.

### 3. One-time IAM grant: plan role, publisher role and bootstrap policies

This is the only unavoidable manual IAM step before the first deployment: nothing can grant itself
permissions. The steady-state policies are pinned to resource IDs that do not exist yet, so the roles first get
one-time **bootstrap** policies that let CI create exactly this stack (scope and residual risk: [Threat
model](#threat-model-and-trust-boundaries), statement-by-statement reasoning: [iam/README.md](../iam/README.md)).
The new publisher role gets its final policy right away: it contains no resource IDs.
Run with the owner's temporary, non-root admin identity
([Local administrative credentials](#local-administrative-credentials)); `render.py` and `simulate.py` only
read (Access Analyzer, policy simulator), the `aws iam` commands at the end change the roles.

```bash
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your non-root admin identity (not :root)
SUB=$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)
python3 iam/render.py --bootstrap --out ../wtfa-iam-bootstrap --account "<ACCOUNT_ID>" --zone-id "<ZONE_ID>" \
  --region us-west-2 --github-sub-prefix "$SUB" --validate
python3 iam/simulate.py --rendered ../wtfa-iam-bootstrap --bootstrap   # 73 cases; expect "0 unexpected decision(s)."

B=../wtfa-iam-bootstrap
# Plan role (new): read-only bootstrap policy
aws iam create-role --role-name wtfa-site-github-plan --assume-role-policy-document file://$B/trust-plan.json \
  --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
aws iam put-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan-bootstrap \
  --policy-document file://$B/bootstrap-plan-policy.json
# Deploy role (exists, no policies since step 1): trust, session length, bootstrap policy
aws iam update-assume-role-policy --role-name wtfa-site-github-deploy --policy-document file://$B/trust-deploy.json
aws iam update-role --role-name wtfa-site-github-deploy --max-session-duration 3600
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy-bootstrap \
  --policy-document file://$B/bootstrap-deploy-policy.json
# Publisher role (new): its final policy, which needs no resource IDs and is not replaced in step 6
aws iam create-role --role-name wtfa-site-github-publish --assume-role-policy-document file://$B/trust-publish.json \
  --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
aws iam put-role-policy --role-name wtfa-site-github-publish --policy-name wtfa-site-publish \
  --policy-document file://$B/publish-policy.json
# Each role must list exactly its one policy and no managed policies
for r in wtfa-site-github-plan wtfa-site-github-deploy wtfa-site-github-publish; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

`--bootstrap` needs no Terraform outputs or resource IDs, only the account, zone, region and subject prefix. The
`sub_claim_prefix` must be the immutable form `repo:OWNER@OWNER_ID/REPO@REPO_ID`; `render.py` refuses anything
else. The publisher role must exist before the first `apply`: the bootstrap deploy policy can no longer write
website objects or invalidate, so the first deployment's content is uploaded by the `publish` job with the
publisher role. Recorded results (2026-12-09, real account): Access Analyzer reported no findings on the
bootstrap permission policies, and the simulation gave 0 unexpected decisions. After the post-deployment
review, the bootstrap render including the publisher policy was re-checked the same way (no findings, 68 cases,
0 unexpected decisions). The bootstrap window lasts until step 6.

### 4. GitHub variables and environments

All three jobs need the identity settings, so they are repository variables; each role ARN lives in its
environment (`AWS_PLAN_ROLE_ARN` in `production-plan`, `AWS_ROLE_ARN` in `production`, `AWS_PUBLISH_ROLE_ARN`
in `production-publish`). Do not create environment copies of the repository variables in any of them.

```bash
REPO=Berman510/wintelefluxana-infra
gh variable set AWS_ACCOUNT_ID   --repo $REPO --body "<ACCOUNT_ID>"
gh variable set AWS_REGION       --repo $REPO --body us-west-2
gh variable set TF_STATE_BUCKET  --repo $REPO --body "wtfa-tfstate-<ACCOUNT_ID>-us-west-2"
gh variable set TF_STATE_REGION  --repo $REPO --body us-west-2
gh variable set ROUTE53_ZONE_ID  --repo $REPO --body "<ZONE_ID>"
for v in AWS_ACCOUNT_ID AWS_REGION TF_STATE_BUCKET TF_STATE_REGION ROUTE53_ZONE_ID; do
  gh variable delete "$v" --repo $REPO --env production     # environment copies would shadow the repo values
done
gh variable list --repo $REPO --env production               # only AWS_ROLE_ARN remains

# production-plan: master only, holds the plan role ARN
gh api -X PUT repos/$REPO/environments/production-plan \
  -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST repos/$REPO/environments/production-plan/deployment-branch-policies -f name=master -f type=branch
gh variable set AWS_PLAN_ROLE_ARN --repo $REPO --env production-plan \
  --body "arn:aws:iam::<ACCOUNT_ID>:role/wtfa-site-github-plan"

# production-publish: master only, holds the publisher role ARN (reviewer: see step 9a)
gh api -X PUT repos/$REPO/environments/production-publish \
  -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST repos/$REPO/environments/production-publish/deployment-branch-policies -f name=master -f type=branch
gh variable set AWS_PUBLISH_ROLE_ARN --repo $REPO --env production-publish \
  --body "arn:aws:iam::<ACCOUNT_ID>:role/wtfa-site-github-publish"

# production: required reviewer (you), admins cannot bypass; keep the master-only branch policy
ME=$(gh api user --jq .id)
gh api -X PUT repos/$REPO/environments/production --input - <<JSON
{"wait_timer": 0, "prevent_self_review": false, "can_admins_bypass": false,
 "reviewers": [{"type": "User", "id": $ME}],
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api repos/$REPO/environments/production --jq '{rules: .protection_rules, admins: .can_admins_bypass, branches: .deployment_branch_policy}'
gh api repos/$REPO/environments/production/deployment-branch-policies --jq '.branch_policies[].name'   # master
```

`prevent_self_review` is false because the owner is the only maintainer and approves their own runs; the
approval is still an explicit, logged step after reading the plan. `scripts/check_deploy_settings.py` rejects
malformed settings and any role ARN that is not `arn:aws:iam::<ACCOUNT_ID>:role/wtfa-site-*`.
`production` must hold `AWS_ROLE_ARN` = `arn:aws:iam::<ACCOUNT_ID>:role/wtfa-site-github-deploy` (set it with
`gh variable set AWS_ROLE_ARN --repo $REPO --env production --body ...` if the list above does not show it).
Steps 7 (repository hardening) and 8 (budget) do not depend on the deployment; doing them before step 5 is
recommended.

### 5. First deployment from CI (operation `apply`)

No local Terraform and no admin identity: the workflow creates the stack with the bootstrap policies from step 3.

1. Optional read-only check that the hostname is unused (`allow_overwrite = false` makes Terraform fail rather
   than replace a record):
   `aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> --query "ResourceRecordSets[?contains(Name, 'wtfa.bermanoc.net')]"`
   should print `[]`.
   The CI roles may not create the CloudFront function (`cloudfront:CreateFunction` only takes `Resource: "*"`),
   so re-creating the stack from scratch needs the [local fallback](#fallback-first-deployment-locally-with-an-admin-identity).
2. Actions -> **Manage production website** -> Run workflow on `master`, operation `apply`
   (or `gh workflow run deploy.yml --repo Berman510/wintelefluxana-infra --ref master -f operation=apply`).
3. **plan** job (read-only bootstrap plan policy). Review in its log and summary:
   - Terraform's plan: `Plan: 20 to add, 0 to change, 0 to destroy.`
   - "Plan guard passed." followed by 20 `create: <address>` lines and the change-set digest (the same list is in
     the job summary under "Terraform plan guard").
   - Names: only `wtfa-site-*` resources, the bucket `wtfa-site-<ACCOUNT_ID>-us-west-2`, the certificate for
     `wtfa.bermanoc.net`, and in DNS only the `wtfa.bermanoc.net` A/AAAA aliases and one `_*.wtfa.bermanoc.net`
     validation CNAME in zone `<ZONE_ID>`.
4. Approve the **apply** job in environment `production` only if all of that matches.
5. **apply** job (bootstrap deploy policy): re-plans and requires the reviewed digest and applies the saved
   plan. It does not publish and cannot write website objects.
6. **publish** job (environment `production-publish`, publisher role from step 3; approve it if you configured
   a reviewer): publishes `site/` and smoke-tests the live site (as in
   [Normal website publishing](#normal-website-publishing)). It is the first publish, so a failed smoke test
   cannot restore anything: fix the content and run `publish` again.

The workflow does not render or print IAM policies; render the pinned policies locally in step 6.

ACM DNS validation and CloudFront deployment can take tens of minutes; the apply job has 60 minutes (and a
60-minute session). If it fails or times out part-way, run `apply` again and review the new plan: Terraform
resumes from state and the plan shows only the remaining creates. The bootstrap policy cannot update or delete
CloudFront/ACM resources, so if a resumed plan shows an update or replacement of one of them, finish with the
local fallback below. A resource that exists in AWS but not in state: see [State recovery](#state-recovery).

#### Fallback: first deployment locally with an admin identity

Only if CI is unavailable (for example GitHub Actions is down) or a partial bootstrap needs changes the
bootstrap policy denies. Same checks, run by the owner from a clean checkout of reviewed `master`:

```bash
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your non-root admin identity (not :root)
git switch master && git pull --ff-only && git status --short   # clean checkout of reviewed master

export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-us-west-2 TF_STATE_REGION=us-west-2
export ROUTE53_ZONE_ID=<ZONE_ID>
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true

# The hostname must be unused (allow_overwrite = false makes Terraform fail rather than replace a record).
aws route53 list-resource-record-sets --hosted-zone-id "$ROUTE53_ZONE_ID" \
  --query "ResourceRecordSets[?contains(Name, 'wtfa.bermanoc.net')]"

python3 scripts/state_preflight.py
terragrunt --working-dir infra init     # committed lock file only (-lockfile=readonly from root.hcl)
mkdir -p ../wtfa-work
# Terraform runs in infra/, so -out is relative to it: ../../wtfa-work is the same directory as ../wtfa-work below.
terragrunt --working-dir infra plan -out=../../wtfa-work/first.tfplan
terragrunt --working-dir infra show -json ../../wtfa-work/first.tfplan > ../wtfa-work/first.json
python3 scripts/plan_guard.py ../wtfa-work/first.json --mode apply \
  --account "$AWS_ACCOUNT_ID" --region "$AWS_REGION" --zone-id "$ROUTE53_ZONE_ID"
# Review: 20 resources to add, 0 to change, 0 to destroy; only wtfa-site-* names and the DNS names of both hosts.
terragrunt --working-dir infra apply ../../wtfa-work/first.tfplan
python3 scripts/publish.py --dry-run
python3 scripts/publish.py
```

`publish.py` requires a clean `site/` and the checked-out commit becomes the published revision. Then continue
with step 6 exactly as after a CI deployment.

### 6. Pin the policies (end of the bootstrap window)

Right after the first deployment succeeds, replace the bootstrap policies with the steady-state policies
pinned to the created resources. Details and recorded results:
[iam/README.md, after the first deployment](../iam/README.md#after-the-first-deployment-pin-the-policies).
Admin identity; render locally from the Terraform outputs:

```bash
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your non-root admin identity (not :root)
export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2 ROUTE53_ZONE_ID=<ZONE_ID>
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-us-west-2 TF_STATE_REGION=us-west-2
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true
terragrunt --working-dir infra init
terragrunt --working-dir infra output -json > ../wtfa-outputs.json
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered     # 81 cases; expect "0 unexpected decision(s)."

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
for r in wtfa-site-github-plan wtfa-site-github-deploy; do   # only wtfa-site-plan / wtfa-site-deploy remain
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

The workflow no longer prints the pinned policies in a job summary (they would publish account-specific ARNs
for no benefit); always render them locally as above, outside the repository. The trust policies and the
publisher role (`wtfa-site-publish`, no resource IDs) do not change. Finally run
the workflow with operation `plan`: it must pass with "No infrastructure changes." under the pinned plan role.
From here on everything, publishing and infrastructure updates, is CI. Re-render and re-apply the pinned
policies whenever a pinned resource ID changes (for example after a locally applied replacement); if the stack
is re-created from scratch (new IDs, for example after a decommission), repeat steps 3, 5 and 6.

### 7. Recommended repository settings

```bash
REPO=Berman510/wintelefluxana-infra
gh api -X PUT repos/$REPO/private-vulnerability-reporting
gh api -X PUT repos/$REPO/vulnerability-alerts
gh api -X PUT repos/$REPO/automated-security-fixes                     # Dependabot security updates
gh api -X PUT repos/$REPO/actions/permissions -F enabled=true -f allowed_actions=selected -F sha_pinning_required=true
gh api -X PUT repos/$REPO/actions/permissions/selected-actions --input - <<'JSON'
{"github_owned_allowed": true, "verified_allowed": false,
 "patterns_allowed": ["hashicorp/setup-terraform@*", "aws-actions/configure-aws-credentials@*"]}
JSON
gh api -X PUT repos/$REPO/actions/permissions/fork-pr-contributor-approval -f approval_policy=all_external_contributors
```

`github_owned_allowed` covers `actions/*`. In Settings -> Rules -> Rulesets -> `master`, enable "Require
branches to be up to date before merging" (`strict_required_status_checks_policy: true`) so `validate` always
ran against the code being merged.

### 8. AWS Budget

Budgets alert; they do **not** cap spending. CloudFront has no hard spending cap.

```bash
cat > ../wtfa-work/budget.json <<'JSON'
{"BudgetName": "wtfa-site-monthly", "BudgetLimit": {"Amount": "5", "Unit": "USD"},
 "TimeUnit": "MONTHLY", "BudgetType": "COST"}
JSON
cat > ../wtfa-work/budget-notifications.json <<'JSON'
[{"Notification": {"NotificationType": "ACTUAL", "ComparisonOperator": "GREATER_THAN", "Threshold": 80, "ThresholdType": "PERCENTAGE"},
  "Subscribers": [{"SubscriptionType": "EMAIL", "Address": "<EMAIL>"}]},
 {"Notification": {"NotificationType": "FORECASTED", "ComparisonOperator": "GREATER_THAN", "Threshold": 100, "ThresholdType": "PERCENTAGE"},
  "Subscribers": [{"SubscriptionType": "EMAIL", "Address": "<EMAIL>"}]}]
JSON
aws budgets create-budget --account-id <ACCOUNT_ID> --budget file://../wtfa-work/budget.json \
  --notifications-with-subscribers file://../wtfa-work/budget-notifications.json
```

The budget covers the whole account, not just this site. CloudFront flat-rate pricing plans (a $0 Free plan
with 1M requests / 100 GB, and paid tiers) put a ceiling on cost and are an optional alternative to evaluate;
they are not modelled in this repository, so check how a plan interacts with the Terraform-managed
distribution before subscribing.

### 9. Activate the separate publisher on the live stack (owner only, needs approval)

The stack was deployed while the infrastructure role still published content. The post-deployment review
moved publishing to a third identity, `wtfa-site-github-publish` (environment `production-publish`, inline
policy `wtfa-site-publish`): website objects in the site bucket and invalidation of `Project=wtfa-site`
distributions only, no Terraform state, DNS, ACM or IAM. Its policy contains no resource IDs, so it is the same
before and after a deployment. **Not done yet.** The order matters: the new workflow's `publish` job needs the
environment and role (a, b) before the merge (c), and the old workflow still publishes with the infrastructure
role, so its policy is replaced (d) only after the merge.

**a. Environment `production-publish`** (master only). Whether it has a required reviewer is the owner's
decision. Recommended: a required reviewer, for parity with `production` (an `apply` then needs two approvals,
one per job). Without a reviewer, a `publish` run starts as soon as the read-only plan job passes; content
still comes only from protected `master`.

```bash
REPO=Berman510/wintelefluxana-infra
# Option 1 (recommended): required reviewer (you), admins cannot bypass, master only
ME=$(gh api user --jq .id)
gh api -X PUT repos/$REPO/environments/production-publish --input - <<JSON
{"wait_timer": 0, "prevent_self_review": false, "can_admins_bypass": false,
 "reviewers": [{"type": "User", "id": $ME}],
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
# Option 2: no reviewer, master only (use instead of option 1)
# gh api -X PUT repos/$REPO/environments/production-publish \
#   -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'

gh api -X POST repos/$REPO/environments/production-publish/deployment-branch-policies -f name=master -f type=branch
gh api repos/$REPO/environments/production-publish --jq '{rules: .protection_rules, admins: .can_admins_bypass, branches: .deployment_branch_policy}'
gh api repos/$REPO/environments/production-publish/deployment-branch-policies --jq '.branch_policies[].name'   # master
```

**b. Render, simulate, create the role, set the variable** (admin identity; from a clean local checkout of the
reviewed PR branch, because `master` does not have the publisher templates yet). Rendering and simulation only
read; the `aws iam` commands and `gh variable set` change things.

```bash
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your non-root admin identity (not :root)
git status --short                   # clean checkout of the reviewed PR branch
REPO=Berman510/wintelefluxana-infra
export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2 ROUTE53_ZONE_ID=<ZONE_ID>
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-us-west-2 TF_STATE_REGION=us-west-2
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true
terragrunt --working-dir infra init
terragrunt --working-dir infra output -json > ../wtfa-outputs.json
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate                                                # expect no Access Analyzer findings
python3 iam/simulate.py --rendered ../wtfa-iam-rendered     # 81 cases (19 publisher); expect "0 unexpected decision(s)."

R=../wtfa-iam-rendered
aws iam create-role --role-name wtfa-site-github-publish --assume-role-policy-document file://$R/trust-publish.json \
  --max-session-duration 3600 --tags Key=Project,Value=wtfa-site
aws iam put-role-policy --role-name wtfa-site-github-publish --policy-name wtfa-site-publish \
  --policy-document file://$R/publish-policy.json
aws iam list-role-policies --role-name wtfa-site-github-publish            # only wtfa-site-publish
aws iam list-attached-role-policies --role-name wtfa-site-github-publish   # empty
gh variable set AWS_PUBLISH_ROLE_ARN --repo $REPO --env production-publish \
  --body "arn:aws:iam::<ACCOUNT_ID>:role/wtfa-site-github-publish"
gh variable list --repo $REPO --env production-publish                     # only AWS_PUBLISH_ROLE_ARN
```

`trust-publish.json` trusts only this repository's environment `production-publish`. The workflow asks for
1800-second sessions named `wtfa-publish-<run_id>-<attempt>`.

**c. Merge the PR** after `validate` passes (`gh pr checks <PR_NUMBER> --repo $REPO`). From now on `publish`
and `apply` upload content with the publisher role; the infrastructure role still has its old object-write and
invalidation permissions until d, so do d promptly.

**d. Replace the infrastructure role's pinned policy** (admin identity, from `master` after the merge). Same
policy name, so `put-role-policy` replaces it in place (no delete, no gap; the deploy policy stays within the
inline size limit). The new version removes object writes and invalidation, explicitly denies them
(`NoWebsiteContentWrites`), and denies `PutBucketPolicy` and `PutLifecycleConfiguration`.

```bash
git switch master && git pull --ff-only && git status --short
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered     # 81 cases; expect "0 unexpected decision(s)."
aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy \
  --policy-document file://../wtfa-iam-rendered/deploy-policy.json
for r in wtfa-site-github-plan wtfa-site-github-deploy wtfa-site-github-publish; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done   # wtfa-site-plan / wtfa-site-deploy / wtfa-site-publish, no managed policies
rm ../wtfa-outputs.json
```

The plan role's policy and all trust policies of the existing roles do not change.

**e. Verify from CI.**

```bash
REPO=Berman510/wintelefluxana-infra
gh workflow run deploy.yml --repo $REPO --ref master -f operation=publish
gh run watch --repo $REPO      # plan job passes, publish job (production-publish) verifies the live revision
gh workflow run deploy.yml --repo $REPO --ref master -f operation=plan    # expect "No infrastructure changes."
```

The publish log must show "Verified target bucket ... and distribution ..." and a passing smoke test. If the
publish job fails with `AccessDenied` or a missing `AWS_PUBLISH_ROLE_ARN`, recheck a and b; nothing was
uploaded before the target was verified. Record the date in the status above. Removing the role and the
environment again is covered in [decommission.md](decommission.md).

## Normal website publishing

1. Change `site/` in a PR; CI `validate` must pass; merge to `master`.
2. Actions -> **Manage production website** -> Run workflow on `master`, operation `publish`
   (or `gh workflow run deploy.yml --repo Berman510/wintelefluxana-infra --ref master -f operation=publish`).
3. **plan** job (read-only role): settings check, state preflight, `terragrunt init` (committed lock file only), plan
   printed to the log, `plan_guard.py --mode publish`, which fails if any infrastructure change is pending (use
   `apply` then). The plan is never uploaded as an artifact. There is no `apply` job for `publish`.
4. **publish** job, environment `production-publish`: if a reviewer is configured, read the plan job log, then
   approve (Review deployments -> Approve).
5. publish job (publisher role `wtfa-site-github-publish`, session `wtfa-publish-<run_id>-<attempt>`, 30
   minutes; no Terraform, no state access), `publish.py`: builds and validates the `site/` manifest before any
   AWS call; verifies the account, the dedicated site bucket `wtfa-site-<ACCOUNT_ID>-us-west-2` (derived from
   account and region, never the state bucket: owner, public access block, ownership, encryption, versioning,
   `Project` tag, bucket policy with one Allow scoped to the distribution) and the distribution, found as the
   only one whose aliases include `wtfa.bermanoc.net` (or `SITE_DISTRIBUTION_ID` if set: ARN, enabled, alias,
   single OAC origin on the site bucket, no OAI, HTTPS redirect, GET/HEAD, ACM certificate, TLSv1.2_2021);
   records the current S3 version of every object it will overwrite (the restore point); uploads assets then
   HTML (`index.html` last) with SHA-256 checksums, then `deploy-manifest.json` (revision = commit SHA);
   invalidates `/*` and waits; smoke-tests up to 10 times 15 s apart (every file's SHA-256 and Content-Type,
   the 7 security headers on every file, `deploy-manifest.json` and the 404 response, the live revision, the
   custom 404, HTTP -> HTTPS); only then deletes objects used by neither this nor the previous revision
   (versions are retained).
6. **Automatic restore** if the smoke test still fails after 10 attempts: the job copies the recorded versions
   of the previous revision back (`copy-object ?versionId=`, SHA-256 checksum), deletes keys that only the failed
   revision added (delete markers; their versions stay), invalidates, smoke-tests the previous manifest, and
   then **fails** with `Publish failed: Smoke test failed for revision <SHA>: <reason>. Restored and verified
   previous revision <PREVIOUS_SHA>. Nothing was pruned.` If the restore itself fails, the message says
   `Automatic restore failed (...); roll back manually` instead: see [Content rollback](#content-rollback). On
   the very first publish there is no previous revision to restore.

Content-hashed asset names were evaluated and not adopted: there is no build step, the site is seven small files,
assets are cached 300 s and HTML 60 s, and assets are uploaded before HTML, so a new page never
references a missing asset. The remaining mixed-version window (an old cached asset with a new page) lasts at
most a few minutes; accepted.

`gh run watch --repo Berman510/wintelefluxana-infra` follows a run. To check a target without writing, run
`python3 scripts/publish.py --dry-run` locally (requires `AWS_ACCOUNT_ID` and `AWS_REGION`, and credentials
that can read the bucket and distribution; no Terraform).

## Infrastructure changes

1. PR changing `infra/` -> CI -> merge.
2. Run the workflow with operation `apply`. Review the plan in the plan job log and the plan guard summary
   (list of changed addresses and the change-set digest).
3. Approve the **apply** job (environment `production`, infrastructure role). It re-plans and **refuses** to
   continue if the change set differs from the reviewed one (state or AWS changed in between: just run again),
   then applies the saved plan. It does not publish and cannot write website objects or invalidate.
4. The **publish** job (environment `production-publish`, publisher role) follows a successful apply and
   publishes `site/` exactly as in [Normal website publishing](#normal-website-publishing), including the
   automatic restore. Approve it too if that environment has a reviewer.

The change-set digest is SHA-256 over every changed resource's address, actions, prior values (`before`,
`before_sensitive`) and proposed values (`after`, `after_unknown`, `after_sensitive`): the apply job proves it
applies the same changes from the same starting point that were reviewed. It is not a byte-identical plan
(unchanged resources and plan metadata are not included).

What the CI roles cannot do with the pinned steady-state policies, by design (the IAM policies deny it; the
plan guard independently rejects deletes, replacements, forgets, imports, moves, resources outside its
allowlist, DNS/bucket/alias values outside the production invariants, and updates to the bucket guardrails
below). During the bootstrap window the deploy role can additionally create this stack's resources, within
the limits in the [threat model](#threat-model-and-trust-boundaries):

- create new resources of any CloudFront/ACM type, or any resource not already in the allowlist;
- delete or replace anything (including a certificate replacement), forget, import or move resources;
- change the site bucket's policy, lifecycle rule (rollback history retention), versioning, public access block
  or ownership controls (plan guard `ADMIN_ONLY_UPDATES`), or delete object versions;
- delete DNS records, or touch any record other than the hostname A/AAAA and `_*.wtfa.bermanoc.net` CNAME;
- anything in IAM or Organizations.

For those, use the local admin procedure: the commands from the
[local fallback in checklist step 5](#fallback-first-deployment-locally-with-an-admin-identity) with a reviewed
plan and `plan_guard.py --mode apply`. For an intended change to a bucket guardrail (for example a different
`noncurrent_version_retention_days`), merge the change in a PR, then run the guard locally with `--admin`:

```bash
python3 scripts/plan_guard.py ../wtfa-work/change.json --mode apply --admin \
  --account "$AWS_ACCOUNT_ID" --region "$AWS_REGION" --zone-id "$ROUTE53_ZONE_ID"
```

`--admin` is never used in CI, and the `apply` job would be denied by IAM anyway. For an intended
delete/replace the guard will reject the plan even with `--admin`: review the plan yourself instead, and change
the guard in a PR only if the change is permanent. Content is not published by the local apply; run `publish`
from CI afterwards. New resources also need the plan guard allowlist, [decommission.md](decommission.md) and
the IAM templates updated in the same PR. If any pinned ID changed, re-render and re-apply the pinned policies
(checklist step 6).

## The second name: ltfa.bermanoc.net

`ltfa.bermanoc.net` is a second name on the same certificate and distribution, with its own A/AAAA aliases and
ACM validation record. A CloudFront function (`infra/redirect.js.tftpl`, viewer request) redirects every
request for it to the website and passes every other request through; `http://` is redirected to `https://`
first, as for the main name. The target is set by `linux_page_published` in `infra/main.tf`:

| `linux_page_published` | Redirect |
|---|---|
| `false` | 302 (temporary) to `https://wtfa.bermanoc.net/` |
| `true` | 301 (permanent) to `https://wtfa.bermanoc.net/linux.html` |

Keep it `false` until `linux.html` is live: browsers remember a permanent redirect.

**Cost:** alias queries to CloudFront and ACM public certificates are free. CloudFront Functions: 2 million
invocations a month are free, then $0.10 per million. The function runs on **every** request to the
distribution, the main name included.

### Adding it to the deployed stack (once, owner, local admin identity)

CI cannot do this. Adding a name to a certificate replaces the certificate, which the plan guard rejects and
the infrastructure role may not do; the role may not create a CloudFront function either. Between the merge
and the local apply, `publish` runs fail ("changes are pending"), so do both in one sitting.

1. Check the name is unused. Both must print nothing or `[]`:

   ```bash
   aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> \
     --query "ResourceRecordSets[?contains(Name, 'ltfa.bermanoc.net')]"
   aws cloudfront list-distributions \
     --query "DistributionList.Items[?Aliases.Items && contains(Aliases.Items, 'ltfa.bermanoc.net')].Id" --output text
   ```

2. Merge the change. On a clean checkout of `master`, set the environment and run `terragrunt --working-dir infra
   init` as in the [local fallback](#fallback-first-deployment-locally-with-an-admin-identity).
3. Create the function on its own (nothing uses it yet) and test it in CloudFront:

   ```bash
   mkdir -p ../wtfa-work
   terragrunt --working-dir infra plan -target=aws_cloudfront_function.redirect -out=../../wtfa-work/function.tfplan
   # expect: 1 to add, 0 to change, 0 to destroy
   terragrunt --working-dir infra apply ../../wtfa-work/function.tfplan
   F=wtfa-site-<ACCOUNT_ID>
   for h in ltfa.bermanoc.net wtfa.bermanoc.net; do
     printf '{"version":"1.0","context":{"eventType":"viewer-request"},"viewer":{"ip":"203.0.113.10"},"request":{"method":"GET","uri":"/download.html","headers":{"host":{"value":"%s"}},"querystring":{},"cookies":{}}}' \
       "$h" > ../wtfa-work/event.json
     aws cloudfront test-function --name $F --stage LIVE --event-object fileb://../wtfa-work/event.json \
       --if-match "$(aws cloudfront describe-function --name $F --stage LIVE --query ETag --output text | tr -d '\r')" \
       --query 'TestResult.[FunctionErrorMessage,FunctionOutput]' --output text
   done
   ```

   No error message; the first output is a response with `statusCode` 302 and the `location` header, the
   second is the request, unchanged. Stop if not.
4. Plan everything else and review it:

   ```bash
   terragrunt --working-dir infra plan -out=../../wtfa-work/ltfa.tfplan
   ```

   Expected: **5 to add, 1 to change, 2 to destroy**, plus new outputs for the redirect.

   | Plan line | Resource |
   |---|---|
   | `+/-` replaced, new before old | `aws_acm_certificate.site` (now with `ltfa.bermanoc.net`) |
   | `-/+` replaced | `aws_acm_certificate_validation.site` (no AWS object) |
   | `~` updated in place | `aws_cloudfront_distribution.site`: `aliases`, certificate, `function_association` |
   | `+` created | `aws_route53_record.certificate_redirect`, `aws_route53_record.redirect["A"]` and `["AAAA"]` |

   **Stop** if `aws_route53_record.certificate`, `aws_route53_record.site[...]`, the bucket or anything else
   appears. `plan_guard.py` rejects this plan (the replacement), so this review is the check.
5. `terragrunt --working-dir infra apply ../../wtfa-work/ltfa.tfplan`. Several minutes: ACM validates the
   certificate, then CloudFront deploys.

   No step takes the site offline. The new certificate is issued and validated before the distribution
   changes, the distribution is updated in place, and the old certificate is deleted last. If validation
   fails, the distribution is not touched. If deleting the old certificate fails with
   `ResourceInUseException` (ACM can lag behind CloudFront), wait and run plan and apply again, locally.
6. Check:

   ```bash
   python3 scripts/smoke_test.py --live
   curl -sI https://ltfa.bermanoc.net/any/path | grep -iE '^(HTTP|location)'    # 302, https://wtfa.bermanoc.net/
   curl -sI http://ltfa.bermanoc.net/          | grep -iE '^(HTTP|location)'    # 301, https://ltfa.bermanoc.net/
   ```

7. **Before any CI run**, replace the pinned plan and infrastructure policies: the certificate ARN in them has
   changed, the plan role must be able to read the function, and the infrastructure role gets the new names.

   ```bash
   terragrunt --working-dir infra output -json > ../wtfa-outputs.json
   python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
     --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
     --validate
   python3 iam/simulate.py --rendered ../wtfa-iam-rendered     # 81 cases; expect "0 unexpected decision(s)."
   # put-role-policy replaces the policy of the same name
   aws iam put-role-policy --role-name wtfa-site-github-plan --policy-name wtfa-site-plan \
     --policy-document file://../wtfa-iam-rendered/plan-policy.json &&
   aws iam put-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy \
     --policy-document file://../wtfa-iam-rendered/deploy-policy.json
   ```

   Then run the workflow with operation `plan`: it must say "No infrastructure changes."

If the main site fails after step 5, detach the function (CloudFront console, the distribution's default
behaviour, function associations, viewer request: none), then fix the cause in a PR.

### Pointing it at the Linux page (later, through CI)

After `linux.html` is published: set `linux_page_published = true` in a PR, merge, run `apply`. The plan shows
one update, `aws_cloudfront_function.redirect`. `curl -sI https://ltfa.bermanoc.net/` then answers 301 to
`https://wtfa.bermanoc.net/linux.html`.

## Content rollback

**Automatic (failed publish):** if the post-publish smoke test fails, the publish job has already restored
and verified the previous revision (see [Normal website publishing](#normal-website-publishing), step 6).
The job still fails; the log line `Restored and verified previous revision <PREVIOUS_SHA>` confirms the live
site is back. Fix the cause on `master` and publish again. Use the options below when the job reports
`Automatic restore failed`, when bad content passed the smoke test (it checks integrity and headers, not
whether the content is what you wanted), or for the first publish (nothing to restore).

**Preferred (normal path):** revert in git and republish. The smoke test proves the reverted revision is live.

```bash
git switch -c revert-site master && git revert <BAD_SHA> && git push -u origin revert-site
gh pr create --repo Berman510/wintelefluxana-infra --fill    # merge after validate passes
gh workflow run deploy.yml --repo Berman510/wintelefluxana-infra --ref master -f operation=publish
```

**Emergency (admin identity, no CI):** restore previous object versions from S3. Noncurrent versions are kept
30 days. Of the CI roles only the publisher can read old versions (for the automatic restore); the plan and
infrastructure roles cannot, and no role can delete versions.

```bash
B=<SITE_BUCKET> A=<ACCOUNT_ID>
# 1. Find the known-good manifest version and note its LastModified time.
aws s3api list-object-versions --bucket $B --prefix deploy-manifest.json --expected-bucket-owner $A \
  --query 'Versions[].[VersionId,LastModified,IsLatest]' --output table
aws s3api get-object --bucket $B --key deploy-manifest.json --version-id <VERSION_ID> \
  --expected-bucket-owner $A ../wtfa-work/good-manifest.json        # check "revision" and "files"
# 2. For each key in its "files", restore the newest version at or before that time.
aws s3api list-object-versions --bucket $B --prefix index.html --expected-bucket-owner $A \
  --query 'Versions[].[VersionId,LastModified,IsLatest]' --output table
aws s3api copy-object --bucket $B --key index.html --copy-source "$B/index.html?versionId=<VERSION_ID>" \
  --expected-bucket-owner $A --expected-source-bucket-owner $A
# 3. Restore deploy-manifest.json the same way (last), invalidate, verify.
aws cloudfront create-invalidation --distribution-id <DISTRIBUTION_ID> --paths '/*'
python3 scripts/smoke_test.py ../wtfa-work/good-manifest.json
```

`copy-object` keeps the original Content-Type and Cache-Control. Afterwards, make `master` match (revert PR),
otherwise the next publish puts the bad content back.

## State recovery

Use the admin identity. Never edit state by hand and never commit a state copy.

**Restore a previous state version** (state versions are never expired):

```bash
S=<STATE_BUCKET> A=<ACCOUNT_ID> K=wtfa-site/production.tfstate
aws s3api list-object-versions --bucket $S --prefix $K --expected-bucket-owner $A \
  --query 'Versions[?Key==`wtfa-site/production.tfstate`].[VersionId,LastModified,IsLatest]' --output table
aws s3api get-object --bucket $S --key $K --version-id <VERSION_ID> --expected-bucket-owner $A ../wtfa-work/state-restore.json
# Inspect: serial, lineage, resources. Make sure no workflow is running (see stale lock), then:
aws s3api put-object --bucket $S --key $K --body ../wtfa-work/state-restore.json --expected-bucket-owner $A
# With the environment from Prerequisites (five settings + TG_* variables):
terragrunt --working-dir infra init && terragrunt --working-dir infra plan   # reconcile; expect only drift you can explain
rm ../wtfa-work/state-restore.json
```

`put-object` makes the old content the current version; the bad version stays in history.

**Stale lock** (`Error acquiring the state lock`):

```bash
gh run list --repo Berman510/wintelefluxana-infra --workflow deploy.yml --status in_progress
# Also make sure no local terraform/terragrunt process is running. Read who holds the lock:
aws s3 cp s3://<STATE_BUCKET>/wtfa-site/production.tfstate.tflock -
# With the environment from Prerequisites; keep Terraform's confirmation prompt (interactive):
TG_NON_INTERACTIVE=false terragrunt --working-dir infra force-unlock <LOCK_ID>
# or: aws s3api delete-object --bucket <STATE_BUCKET> --key wtfa-site/production.tfstate.tflock --expected-bucket-owner <ACCOUNT_ID>
```

**Interrupted apply** (timeout, cancelled run): Terraform writes state as resources complete, so run `apply`
again and review the plan; it resumes. If a resource exists in AWS but not in state (for example
`CNAMEAlreadyExists` on the distribution), find it with `scripts/inventory-aws.sh` and import it locally with
the admin identity after review (`terragrunt --working-dir infra import <ADDRESS> <ID>`, then review a plan; the
plan guard rejects imports in automation). Never use `terragrunt state rm` (or `terraform state rm`) or disable a
guard to make a plan pass.

## State bucket bootstrap

`scripts/bootstrap-state.sh` creates the dedicated state bucket once, locally, with an admin identity. It is
never run in GitHub Actions.

```bash
AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2 ./scripts/bootstrap-state.sh
```

It requires `AWS_ACCOUNT_ID` and refuses us-east-1 (where CreateBucket on a bucket you already own can
succeed silently), verifies the caller account, asks you to type the bucket name
`wtfa-tfstate-<ACCOUNT_ID>-<REGION>`, and refuses any bucket that already exists (yours or anyone's). It then
creates the bucket with `BucketOwnerEnforced`, and sets in order: public access block (all four flags),
versioning, SSE-S3 default encryption with bucket keys, tags (`Project=wtfa-site`,
`Purpose=terraform-state`, `ManagedBy=bootstrap-state.sh`), and the bucket policy (TLS-only plus
`DenyStateDeletion`, the same as `iam/state-bucket-policy.json.tmpl`). Finally it runs
`scripts/state_preflight.py` and prints the values for the GitHub variables.

**Partial bootstrap.** On failure it prints the step that failed. Do not use the bucket until preflight passes.
Either delete it if it is empty (possible because the policy is the last step) or finish the remaining steps:

```bash
B=wtfa-tfstate-<ACCOUNT_ID>-us-west-2 A=<ACCOUNT_ID>
aws s3api put-bucket-ownership-controls --bucket $B --expected-bucket-owner $A \
  --ownership-controls 'Rules=[{ObjectOwnership=BucketOwnerEnforced}]'
aws s3api put-public-access-block --bucket $B --expected-bucket-owner $A \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket $B --expected-bucket-owner $A --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket $B --expected-bucket-owner $A \
  --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'
aws s3api put-bucket-tagging --bucket $B --expected-bucket-owner $A \
  --tagging 'TagSet=[{Key=Project,Value=wtfa-site},{Key=Purpose,Value=terraform-state},{Key=ManagedBy,Value=bootstrap-state.sh}]'
# Bucket policy: as in checklist step 2 (render iam/state-bucket-policy.json.tmpl, put-bucket-policy).
AWS_ACCOUNT_ID=$A TF_STATE_BUCKET=$B TF_STATE_REGION=us-west-2 python3 scripts/state_preflight.py
```

The preflight is read-only and checks: caller account, bucket name, owner, region, versioning, encryption, all
four public access block flags, `BucketOwnerEnforced`, the TLS deny, and the deletion deny checked per resource:
an unconditional Deny to `"*"` of `DeleteBucket`, `PutBucketVersioning` and `PutLifecycleConfiguration` on the
bucket ARN and of `DeleteObjectVersion` on `bucket/*` (wildcards such as `s3:Delete*` count). It rejects
`NotPrincipal`/`NotAction`/`NotResource` statements and any Allow to a principal outside the account (other
accounts, services, federated principals or `"*"`).

## Incident response

Use the admin identity for all AWS changes below. CloudTrail event history keeps 90 days of management events;
global services (CloudFront, Route 53, IAM) log in us-east-1, S3 bucket-level events in us-west-2. Cost spikes:
[Unexpected charges](#unexpected-charges).

### Compromised deployment credentials

OIDC sessions expire after at most 60 minutes (publisher and plan: 30) and no long-lived keys exist. To cut off
active sessions now:

```bash
gh workflow disable deploy.yml --repo Berman510/wintelefluxana-infra
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
for role in wtfa-site-github-deploy wtfa-site-github-plan wtfa-site-github-publish; do
  aws iam put-role-policy --role-name $role --policy-name revoke-older-sessions --policy-document \
    "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Deny\",\"Action\":\"*\",\"Resource\":\"*\",\"Condition\":{\"DateLessThan\":{\"aws:TokenIssueTime\":\"$NOW\"}}}]}"
done
# Stronger: remove the permissions entirely until the cause is understood.
aws iam delete-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy
aws iam delete-role-policy --role-name wtfa-site-github-publish --policy-name wtfa-site-publish
# During the bootstrap window the deploy policy is named wtfa-site-deploy-bootstrap instead.
```

A compromised publisher session can overwrite or delete current website objects and invalidate the cache, but
cannot delete object versions, change the lifecycle rule or bucket policy, or touch state, DNS or
certificates: restore content from the retained versions ([Content rollback](#content-rollback)). A
compromised infrastructure session cannot write website content.

Also check for tag and invalidation activity on distributions other than this site's (CloudTrail event names
`TagResource` and `CreateInvalidation`, us-east-1): during the bootstrap window the deploy role can tag a
distribution `Project=wtfa-site`, which makes it invalidatable by the publisher role (the accepted residual
risk described in the [threat model](#threat-model-and-trust-boundaries)). Remove any `Project` tag added to an
unrelated distribution with the admin identity.

Investigate with CloudTrail: sessions are named `wtfa-deploy-<run_id>-<attempt>`,
`wtfa-plan-<run_id>-<attempt>` and `wtfa-publish-<run_id>-<attempt>`; match them to `gh run list` and look for
sessions without a matching run (or a publish session without a run that used `production-publish`).

```bash
aws cloudtrail lookup-events --region us-east-1 --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity --max-results 50
aws cloudtrail lookup-events --region us-east-1 --lookup-attributes AttributeKey=Username,AttributeValue=wtfa-deploy-<RUN_ID>-<ATTEMPT>
aws cloudtrail lookup-events --region us-east-1 --lookup-attributes AttributeKey=Username,AttributeValue=wtfa-publish-<RUN_ID>-<ATTEMPT>
```

Then check GitHub: audit log, environment approvals, recent workflow changes. Republish known-good content,
re-apply the policies (checklist step 6 for the plan and deploy roles and step 9b for `wtfa-site-publish`, or
step 3 if the stack was never deployed) and re-enable the workflow.

### Unauthorized website modification

```bash
curl -s https://wtfa.bermanoc.net/deploy-manifest.json | python3 -m json.tool | head   # live revision
git log -1 --format=%H origin/master
# Verify the live site byte-for-byte against a git revision (clean checkout of that revision):
python3 -c 'import json,subprocess,sys; sys.path.insert(0,"scripts"); import site_manifest as m; print(json.dumps(m.manifest_document(m.build(), subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip())))' \
  > ../wtfa-work/expected-manifest.json
python3 scripts/smoke_test.py ../wtfa-work/expected-manifest.json
# Objects in the bucket that the manifest does not list (admin identity):
aws s3api list-objects-v2 --bucket <SITE_BUCKET> --expected-bucket-owner <ACCOUNT_ID> --query 'Contents[].[Key,LastModified]' --output text
```

Republish known-good content (`publish` from `master`, or the emergency rollback above), then treat it as a
credential compromise. S3 object-level (data) events are **not** in CloudTrail by default, so who wrote an
object may be unknowable; only the publisher role (`wtfa-publish-*` sessions) and the admin identity can
write website objects, so check those sessions' activity above and enable S3 data events if
you need that record going forward (billed).

### DNS changes

```bash
aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> \
  --query "ResourceRecordSets[?contains(Name, 'wtfa.bermanoc.net')]"
aws cloudtrail lookup-events --region us-east-1 \
  --lookup-attributes AttributeKey=EventName,AttributeValue=ChangeResourceRecordSets --max-results 50
```

Expected: A and AAAA alias records for `wtfa.bermanoc.net` to the distribution, and one CNAME
`_<token>.wtfa.bermanoc.net`; the same three records for `ltfa.bermanoc.net` (query that name too). A run of `plan` shows drift on these records. A deleted record is recreated by
`apply`; the deploy role may only CREATE/UPSERT, so if restoring an altered record is denied (for example the
provider submits it as a delete plus create), run the apply locally with the admin identity. Changes to other records in the zone were not made by this project's roles (they cannot) and belong to
whoever manages the rest of `bermanoc.net`.

### Failed certificate renewal

ACM renews automatically only while the certificate is in use and the validation CNAME still resolves. Never
delete that CNAME (`prevent_destroy` protects it in Terraform).

```bash
aws acm describe-certificate --region us-east-1 --certificate-arn <CERTIFICATE_ARN> \
  --query 'Certificate.{Status:Status,NotAfter:NotAfter,Renewal:RenewalEligibility,Summary:RenewalSummary,InUseBy:InUseBy}'
aws acm describe-certificate --region us-east-1 --certificate-arn <CERTIFICATE_ARN> \
  --query 'Certificate.DomainValidationOptions[].ResourceRecord'
```

If the record is missing, `plan` shows it as a create and `apply` restores it. ACM sends expiry notices to the
account contacts well before `NotAfter`.

### Failed deployment

Read the failing step's log (`gh run view <RUN_ID> --log-failed --repo Berman510/wintelefluxana-infra`). Guard
messages state what was expected. Common cases: digest mismatch (state or AWS changed after review: run again),
pending infrastructure changes in `publish` (run `apply`), state preflight failure (fix the state bucket, do
not bypass), stale lock (see above), `AccessDenied` on a CloudFront/ACM update while the roles still carry the
bootstrap policies (they only create: pin first, checklist step 6, or use the local fallback), a plan guard
rejection of a bucket guardrail update (an administrative change: see
[Infrastructure changes](#infrastructure-changes)), and `AccessDenied` or a missing `AWS_PUBLISH_ROLE_ARN` in
the publish job (publisher role or `production-publish` environment not set up: checklist step 9). A failed
publish never prunes anything: it restores and verifies the previous revision automatically and says so in the
error, or names the revision to roll back to manually if the restore failed (see
[Content rollback](#content-rollback)). Re-run after fixing the cause.

### Terraform state corruption

Stop all runs (`gh workflow disable deploy.yml`), restore the last good version (see State recovery), run
`terragrunt plan` locally (environment from Prerequisites), re-enable the workflow.

### Emergency credential revocation summary

| Credential | Revoke |
|---|---|
| GitHub OIDC sessions (plan, deploy, publish roles) | `revoke-older-sessions` inline deny on all three roles (above), or delete the role policies |
| Future OIDC sessions | `gh workflow disable deploy.yml`; or remove the trust policies / delete the roles |
| Admin identity | Your normal IAM / Identity Center procedure; it is never stored in GitHub |
| GitHub account | Rotate the password and 2FA, review sessions, PATs, SSH keys and the audit log |

## Unexpected charges

Incident procedure for cost spikes (see also Cost monitoring below).

1. Find the service: Billing -> Cost Explorer, group by Service, daily granularity, or
   `aws ce get-cost-and-usage --time-period Start=<YYYY-MM-01>,End=<YYYY-MM-DD> --granularity DAILY --metrics UnblendedCost --group-by Type=DIMENSION,Key=SERVICE`.
2. CloudFront: console -> CloudFront -> Reports & analytics (usage, popular objects, top referrers, viewers)
   for this distribution. These need no logging and are also the site's routine aggregate statistics
   ([website-statistics.md](website-statistics.md)). Standard logging is off by design (no visitor IPs
   stored); enable it temporarily if you need request-level detail, and turn it off afterwards.
3. Stop the bleeding if traffic is abusive: disable the distribution (the site goes offline; DNS stays).

   ```bash
   D=<DISTRIBUTION_ID>
   aws cloudfront get-distribution-config --id $D > ../wtfa-work/dist.json
   ETAG=$(python3 -c 'import json;print(json.load(open("../wtfa-work/dist.json"))["ETag"])')
   python3 -c 'import json;d=json.load(open("../wtfa-work/dist.json"))["DistributionConfig"];d["Enabled"]=False;json.dump(d,open("../wtfa-work/dist-off.json","w"))'
   aws cloudfront update-distribution --id $D --if-match "$ETAG" --distribution-config file://../wtfa-work/dist-off.json
   ```

   While disabled, `publish.py` refuses to run and an `apply` plan shows `enabled` changing back to true.
   Re-enable by running `apply` (or the same commands with `True`) once the cause is handled.
4. Longer term: AWS WAF rate limiting (not used; see `.trivyignore.yaml`) or a CloudFront flat-rate plan.
   Remember: CloudFront has no hard cap and budgets only alert.

## Cost monitoring

Pricing from the official pages on 2026-12-09. CloudFront always-free tier: 1 TB transfer out and 10M HTTP(S)
requests per month. Beyond it: HTTPS requests $0.0100 per 10k (US) / $0.0120 per 10k (EU); transfer $0.085/GB
(PriceClass_100, first tier); invalidations: first 1,000 paths/month free, then $0.005/path; S3 -> CloudFront
transfer free. S3 Standard prices below are **unverified** typical list values (~$0.023/GB-month, ~$0.005 per
1k PUT, ~$0.0004 per 1k GET). Route 53 alias queries to CloudFront and ACM public certificates are free; the
hosted zone ($0.50/month) already exists and is shared, so it is not incremental. Budgets are free.

Upper-bound assumption: 4 requests and 40 KB per visit (the site is 7 files, about 26 KB uncompressed).

| Month | Requests | Transfer | Estimated incremental cost |
|---|---|---|---|
| ~1k visits | 4k | 40 MB | $0 |
| ~100k visits | 400k | 4 GB | $0 |
| ~1M visits | 4M | 40 GB | $0 |
| ~5M visits | 20M | 200 GB | ~$10 (US) / ~$12 (EU) for 10M requests over the free tier |
| Abusive: 100M requests | 100M | ~1 TB at ~10 KB/request | ~$90 (US) / ~$108 (EU) requests; ~$85 per extra TB; if every request is a cache miss (unique paths), add ~$40 in S3 GETs (unverified) |

Fixed or per-publish items (all well under $0.01/month): site storage under 1 MB plus 30 days of noncurrent
versions; state storage (a few KB per version); about 8 PUTs per publish (7 files plus the manifest) and a few
GET/LIST calls; one invalidation path (`/*`) per publish, inside the free 1,000; logging is off; no KMS key.

CloudFront Functions (the `ltfa.bermanoc.net` redirect, which runs on every request): 2 million invocations a
month free, then $0.10 per million (page checked 2027-01-01). Four requests per visit reach that at about
500k visits a month.

Conclusion: below the CloudFront free tier the incremental cost is about **$0/month**. Only sustained or
abusive traffic costs money, which is what the budget alerts and the Unexpected charges procedure are for.

## Testing locally

No AWS credentials needed:

```bash
python -m unittest discover -s tests
python scripts/check-site.py
terraform -chdir=infra init -backend=false -lockfile=readonly && terraform -chdir=infra test   # plain Terraform, no backend
python tools/site-pages/preview.py      # http://127.0.0.1:8000 with the production headers
```
