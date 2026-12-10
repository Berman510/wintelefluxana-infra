# Operations runbook

Production: `https://wtfa.bermanoc.net`. Private S3 bucket `wtfa-site-<ACCOUNT_ID>-us-west-2` (versioned,
noncurrent versions kept 30 days) -> CloudFront with Origin Access Control -> ACM certificate in us-east-1 ->
Route 53 A/AAAA aliases and one ACM validation CNAME in the existing public `bermanoc.net` zone. Terraform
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
| Credential-free CI (`validate`): secret scan, site checks, unit tests, shellcheck, actionlint, `terraform fmt/validate/test`, tflint, Trivy | Remove the over-broad inline policy on the existing deploy role (checklist step 1): **done 2026-12-09** |
| Manual `plan` / `publish` / `apply` workflow with read-only plan job, reviewed-digest check and no destroy | Apply the state bucket deletion-deny policy (step 2) |
| Plan guard, state preflight, publish verification and smoke test (all fail closed) | One-time IAM grant: plan role and bootstrap policies (step 3) |
| One-time bootstrap IAM templates (simulation: 49/49 expected decisions) so CI can do the first deployment | GitHub variables, `production-plan` environment, required reviewer (step 4) |
| Pinned steady-state IAM templates, renderer and policy simulation (47/47 expected decisions); the `apply` job summary prints the pinned policies | Run the first deployment from CI and approve it (step 5) |
| `prevent_destroy` on the site bucket, distribution and validation record | Pin the policies and remove the bootstrap policies (step 6) |
| Read-only AWS inventory (`scripts/inventory-aws.sh`) | Repository hardening settings (step 7), AWS Budget (step 8) |

**Status (2026-12-10): deployed.** Steps 1-7 are done: the first deployment ran from CI (`apply`), the roles
carry only their pinned policies (`wtfa-site-plan`, `wtfa-site-deploy`), and a `publish` run on the pinned
policies succeeded. Step 8 (AWS Budget) is still open.

**Lifecycle.** The first deployment is done by CI, not locally. Only two steps need the owner's admin identity,
because nothing can grant itself permissions: the one-time IAM grant before it (step 3) and pinning after it
(step 6). From then on publishing and infrastructure updates run only in CI. Re-bootstrapping (steps 3, 5, 6
again) is only needed if a pinned resource is re-created with new IDs, for example after a decommission.

## Threat model and trust boundaries

The site is public, static, read-only content with no forms, backend or secrets. What needs protecting:

- **DNS integrity of `bermanoc.net`**: a shared zone. Automation may only create/upsert the A/AAAA records for
  the hostname and the `_*.wtfa.bermanoc.net` validation CNAME; it can never delete records.
- **Site content integrity**: only reviewed commits on `master` are published; every file is hash-checked live.
- **AWS account blast radius**: the account also holds unrelated CloudFront distributions, certificates and
  buckets. In steady state the CI roles are pinned to this stack's ARNs; they cannot create or delete
  CloudFront/ACM resources or buckets, delete DNS records or object versions, or touch IAM.
- **Bootstrap window** (from the one-time IAM grant, step 3, until pinning, step 6): the roles carry the
  bootstrap policies instead. The deploy role may create a distribution only with the request tag
  `Project=wtfa-site`; create an OAC, cache policy and response headers policy (`Resource: "*"`: AWS offers no
  resource type or condition keys for these creates); request a certificate only for exactly
  `wtfa.bermanoc.net` with DNS validation, `RSA_2048` and tag `Project=wtfa-site`; create and configure only
  the site bucket; and make the same record-scoped Route 53 changes as in steady state. It is explicitly denied
  every CloudFront `Update*`/`Delete*`/`UntagResource`, ACM delete/export/remove-tags/`UpdateCertificateOptions`,
  S3 `DeleteBucket`/`DeleteObjectVersion`/ACLs, `iam:*`, `organizations:*` and `sts:AssumeRole`. Residual
  risk, accepted by the owner: `cloudfront:TagResource` is allowed on `distribution/*` with the request tag
  `Project=wtfa-site` (create-with-tags needs it and the new ID is unknown), so a compromised, approved deploy
  job could tag an unrelated distribution and then invalidate its cache (cost and cache flush only; it cannot
  update or delete it). It could also create extra unattached, free CloudFront policies, and both bootstrap
  roles can read (Get/List/Describe) all distributions, CloudFront policies and us-east-1 certificates in the
  account. Keep the window short: pin right after the first deployment succeeds.
- **Terraform state**: versioned, private, TLS-only; a bucket policy denies deletion of the bucket and of state
  versions to every principal.
- **Deployment credentials**: none stored. GitHub OIDC issues short-lived sessions (30 min plan, 60 min deploy).

Trust boundaries, least to most trusted:

1. **Pull request CI**: untrusted code (forks included). No AWS access, no secrets beyond the read-only
   `GITHUB_TOKEN` (`contents: read`), no `id-token`.
2. **`master` + environment approval**: only `master` can use the `production-plan` and `production`
   environments; the deploy job waits for a required reviewer.
3. **OIDC roles**: `wtfa-site-github-plan` (read-only plus state lock) and `wtfa-site-github-deploy` (update
   and publish only; during the bootstrap window, the tag- and name-scoped creates above), each trusted for
   exactly one repository and environment. The plan role is read-only in both phases.
4. **Admin identity (owner only, local)**: IAM (the one-time grant and pinning), deletions, replacements,
   recovery, and the local first-deployment fallback. Never used in GitHub Actions.

## Prerequisites and owner configuration checklist

Tools: AWS CLI v2, Terraform 1.15.5 (as pinned in the workflows), Python 3.11+, Git, `gh`. Do steps 1-6 in
order; steps 7 and 8 are independent of them.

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
both workflow jobs) fails until the policy is applied. `put-bucket-policy` replaces the whole policy: check the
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

### 3. One-time IAM grant: plan role and bootstrap policies

This is the only unavoidable manual IAM step before the first deployment: nothing can grant itself
permissions. The steady-state policies are pinned to resource IDs that do not exist yet, so the roles first get
one-time **bootstrap** policies that let CI create exactly this stack (scope and residual risk: [Threat
model](#threat-model-and-trust-boundaries), statement-by-statement reasoning: [iam/README.md](../iam/README.md)).
Run with the owner's admin identity; `render.py` and `simulate.py` only read (Access Analyzer, policy
simulator), the `aws iam` commands at the end change the roles.

```bash
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your admin identity
SUB=$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)
python3 iam/render.py --bootstrap --out ../wtfa-iam-bootstrap --account "<ACCOUNT_ID>" --zone-id "<ZONE_ID>" \
  --region us-west-2 --github-sub-prefix "$SUB" --validate
python3 iam/simulate.py --rendered ../wtfa-iam-bootstrap --bootstrap   # 49 cases; expect "0 unexpected decision(s)."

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
# Each role must list exactly its one bootstrap policy and no managed policies
for r in wtfa-site-github-plan wtfa-site-github-deploy; do
  aws iam list-role-policies --role-name $r; aws iam list-attached-role-policies --role-name $r
done
```

`--bootstrap` needs no Terraform outputs or resource IDs, only the account, zone, region and subject prefix. The
`sub_claim_prefix` must be the immutable form `repo:OWNER@OWNER_ID/REPO@REPO_ID`; `render.py` refuses anything
else. Recorded results (2026-12-09, real account): Access Analyzer reported no findings on the bootstrap
permission policies, and the simulation gave 0 unexpected decisions. The bootstrap window lasts until step 6.

### 4. GitHub variables and environments

Both jobs need the identity settings, so they are repository variables; each role ARN lives in its environment.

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
2. Actions -> **Manage production website** -> Run workflow on `master`, operation `apply`
   (or `gh workflow run deploy.yml --repo Berman510/wintelefluxana-infra --ref master -f operation=apply`).
3. **plan** job (read-only bootstrap plan policy). Review in its log and summary:
   - Terraform's plan: `Plan: 16 to add, 0 to change, 0 to destroy.`
   - "Plan guard passed." followed by 16 `create: <address>` lines and the change-set digest (the same list is in
     the job summary under "Terraform plan guard").
   - Names: only `wtfa-site-*` resources, the bucket `wtfa-site-<ACCOUNT_ID>-us-west-2`, the certificate for
     `wtfa.bermanoc.net`, and in DNS only the `wtfa.bermanoc.net` A/AAAA aliases and one `_*.wtfa.bermanoc.net`
     validation CNAME in zone `<ZONE_ID>`.
4. Approve the **deploy** job in environment `production` only if all of that matches.
5. **deploy** job (bootstrap deploy policy): re-plans and requires the reviewed digest, applies the saved plan,
   publishes `site/` and smoke-tests the live site (as in [Normal website publishing](#normal-website-publishing)),
   then the step "Show steady-state IAM policies pinned to these resources" renders `deploy-policy.json` and
   `plan-policy.json` from the new Terraform outputs into the **job summary** under "Steady-state IAM
   policies". It only renders: nothing is applied, and the CI roles have no IAM permissions.

ACM DNS validation and CloudFront deployment can take tens of minutes; the deploy job has 60 minutes (and a
60-minute session). If it fails or times out part-way, run `apply` again and review the new plan: Terraform
resumes from state and the plan shows only the remaining creates. The bootstrap policy cannot update or delete
CloudFront/ACM resources, so if a resumed plan shows an update or replacement of one of them, finish with the
local fallback below. A resource that exists in AWS but not in state: see [State recovery](#state-recovery).

#### Fallback: first deployment locally with an admin identity

Only if CI is unavailable (for example GitHub Actions is down) or a partial bootstrap needs changes the
bootstrap policy denies. Same checks, run by the owner from a clean checkout of reviewed `master`:

```bash
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your admin identity
git switch master && git pull --ff-only && git status --short   # clean checkout of reviewed master

export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2
export TF_STATE_BUCKET=wtfa-tfstate-$AWS_ACCOUNT_ID-us-west-2 TF_STATE_REGION=us-west-2
export ROUTE53_ZONE_ID=<ZONE_ID>
export TF_VAR_aws_account_id=$AWS_ACCOUNT_ID TF_VAR_aws_region=$AWS_REGION TF_VAR_hosted_zone_id=$ROUTE53_ZONE_ID

# The hostname must be unused (allow_overwrite = false makes Terraform fail rather than replace a record).
aws route53 list-resource-record-sets --hosted-zone-id "$ROUTE53_ZONE_ID" \
  --query "ResourceRecordSets[?contains(Name, 'wtfa.bermanoc.net')]"

python3 scripts/state_preflight.py
terraform -chdir=infra init -lockfile=readonly \
  -backend-config="bucket=$TF_STATE_BUCKET" -backend-config="region=$TF_STATE_REGION"
mkdir -p ../wtfa-work
# -chdir makes -out relative to infra/: ../../wtfa-work is the same directory as ../wtfa-work below.
terraform -chdir=infra plan -lock-timeout=5m -out=../../wtfa-work/first.tfplan
terraform -chdir=infra show -json ../../wtfa-work/first.tfplan > ../wtfa-work/first.json
python3 scripts/plan_guard.py ../wtfa-work/first.json --mode apply \
  --account "$AWS_ACCOUNT_ID" --region "$AWS_REGION" --zone-id "$ROUTE53_ZONE_ID"
# Review: 16 resources to add, 0 to change, 0 to destroy; only wtfa-site-* names and the two DNS names.
terraform -chdir=infra apply -lock-timeout=5m ../../wtfa-work/first.tfplan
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
aws sts get-caller-identity          # must be <ACCOUNT_ID>, your admin identity
terraform -chdir=infra init -lockfile=readonly \
  -backend-config="bucket=wtfa-tfstate-<ACCOUNT_ID>-us-west-2" -backend-config="region=us-west-2"
terraform -chdir=infra output -json > ../wtfa-outputs.json
python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-rendered     # 47 cases; expect "0 unexpected decision(s)."
# Optional: compare with the deploy job summary ("Steady-state IAM policies"); they must be identical.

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

Instead of Terraform locally, you can save the two JSON blocks from the deploy job summary as
`../wtfa-iam-rendered/plan-policy.json` and `../wtfa-iam-rendered/deploy-policy.json` (outside the repository)
and run the same `simulate.py` command on them before applying. The trust policies do not change. Finally run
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

## Normal website publishing

1. Change `site/` in a PR; CI `validate` must pass; merge to `master`.
2. Actions -> **Manage production website** -> Run workflow on `master`, operation `publish`
   (or `gh workflow run deploy.yml --repo Berman510/wintelefluxana-infra --ref master -f operation=publish`).
3. **plan** job (read-only role): settings check, state preflight, `terraform init -lockfile=readonly`, plan
   printed to the log, `plan_guard.py --mode publish`, which fails if any infrastructure change is pending (use
   `apply` then). The plan is never uploaded as an artifact.
4. **deploy** job waits for approval in environment `production`. Read the plan job log and summary, then
   approve (Review deployments -> Approve).
5. deploy job (deploy role): re-plans and requires the same change-set digest as the reviewed plan, then
   `publish.py`: builds and validates the `site/` manifest before any AWS call; verifies the account, Terraform
   outputs, the site bucket (owner, public access block, ownership, encryption, versioning, `Project` tag,
   bucket policy with one Allow scoped to the distribution) and the distribution (ARN, enabled, alias, single
   OAC origin on the site bucket, no OAI, HTTPS redirect, GET/HEAD, ACM certificate, TLSv1.2_2021); uploads
   assets then HTML (`index.html` last) with SHA-256 checksums, then `deploy-manifest.json` (revision = commit
   SHA); invalidates `/*` and waits; smoke-tests (every file's SHA-256, live revision, 7 security headers,
   custom 404, HTTP -> HTTPS) up to 10 times 15 s apart; only then deletes objects used by neither this nor the
   previous revision.

`gh run watch --repo Berman510/wintelefluxana-infra` follows a run. To check a target without writing, run
`python3 scripts/publish.py --dry-run` locally (requires `AWS_ACCOUNT_ID`, `AWS_REGION`, `TF_STATE_BUCKET`
and an initialised `infra/`).

## Infrastructure changes

1. PR changing `infra/` -> CI -> merge.
2. Run the workflow with operation `apply`. Review the plan in the plan job log and the plan guard summary
   (list of changed addresses and the change-set digest).
3. Approve the deploy job. It re-plans and **refuses** to continue if the plan differs from the reviewed one
   (state or AWS changed in between: just run again), applies the saved plan, then publishes `site/`.

What the CI roles cannot do with the pinned steady-state policies, by design (the IAM policies deny it; the
plan guard independently rejects deletes, replacements, forgets, imports, moves, resources outside its
allowlist and DNS/bucket/alias values outside the production invariants). During the bootstrap window the
deploy role can additionally create this stack's resources, within the limits in the
[threat model](#threat-model-and-trust-boundaries):

- create new resources of any CloudFront/ACM type, or any resource not already in the allowlist;
- delete or replace anything (including a certificate replacement), forget, import or move resources;
- change the site bucket's public access block, ownership or versioning, or delete object versions;
- delete DNS records, or touch any record other than the hostname A/AAAA and `_*.wtfa.bermanoc.net` CNAME;
- anything in IAM or Organizations.

For those, use the local admin procedure: the commands from the
[local fallback in checklist step 5](#fallback-first-deployment-locally-with-an-admin-identity) with a reviewed
plan and `plan_guard.py --mode apply` (for an intended delete/replace the guard will reject the plan: review
the plan yourself instead, and change the guard in a PR only if the change is permanent). New resources also
need the plan guard allowlist, [decommission.md](decommission.md) and the IAM templates updated in the same PR.
If any pinned ID changed, re-render and re-apply the pinned policies (checklist step 6).

## Content rollback

**Preferred (normal path):** revert in git and republish. The smoke test proves the reverted revision is live.

```bash
git switch -c revert-site master && git revert <BAD_SHA> && git push -u origin revert-site
gh pr create --repo Berman510/wintelefluxana-infra --fill    # merge after validate passes
gh workflow run deploy.yml --repo Berman510/wintelefluxana-infra --ref master -f operation=publish
```

**Emergency (admin identity, no CI):** restore previous object versions from S3. Noncurrent versions are kept
30 days. The deploy role cannot do this (no `s3:GetObjectVersion`).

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
terraform -chdir=infra plan -lock-timeout=5m     # reconcile; expect only drift you can explain
rm ../wtfa-work/state-restore.json
```

`put-object` makes the old content the current version; the bad version stays in history.

**Stale lock** (`Error acquiring the state lock`):

```bash
gh run list --repo Berman510/wintelefluxana-infra --workflow deploy.yml --status in_progress
# Also make sure no local terraform process is running. Read who holds the lock:
aws s3 cp s3://<STATE_BUCKET>/wtfa-site/production.tfstate.tflock -
terraform -chdir=infra force-unlock <LOCK_ID>
# or: aws s3api delete-object --bucket <STATE_BUCKET> --key wtfa-site/production.tfstate.tflock --expected-bucket-owner <ACCOUNT_ID>
```

**Interrupted apply** (timeout, cancelled run): Terraform writes state as resources complete, so run `apply`
again and review the plan; it resumes. If a resource exists in AWS but not in state (for example
`CNAMEAlreadyExists` on the distribution), find it with `scripts/inventory-aws.sh` and import it locally with
the admin identity after review (the plan guard rejects imports in automation). Never use `terraform state rm`
or disable a guard to make a plan pass.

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
four public access block flags, `BucketOwnerEnforced`, no public Allow, the TLS deny and the deletion deny.

## Incident response

Use the admin identity for all AWS changes below. CloudTrail event history keeps 90 days of management events;
global services (CloudFront, Route 53, IAM) log in us-east-1, S3 bucket-level events in us-west-2. Cost spikes:
[Unexpected charges](#unexpected-charges).

### Compromised deployment credentials

OIDC sessions expire after at most 60 minutes and no long-lived keys exist. To cut off active sessions now:

```bash
gh workflow disable deploy.yml --repo Berman510/wintelefluxana-infra
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
for role in wtfa-site-github-deploy wtfa-site-github-plan; do
  aws iam put-role-policy --role-name $role --policy-name revoke-older-sessions --policy-document \
    "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Deny\",\"Action\":\"*\",\"Resource\":\"*\",\"Condition\":{\"DateLessThan\":{\"aws:TokenIssueTime\":\"$NOW\"}}}]}"
done
# Stronger: remove the permissions entirely until the cause is understood.
aws iam delete-role-policy --role-name wtfa-site-github-deploy --policy-name wtfa-site-deploy
# During the bootstrap window the policy is named wtfa-site-deploy-bootstrap instead.
```

During the bootstrap window, also check for tag and invalidation activity on distributions other than this
site's (CloudTrail event names `TagResource` and `CreateInvalidation`, us-east-1): that is the accepted
residual risk described in the [threat model](#threat-model-and-trust-boundaries). Remove any `Project` tag the
role added to an unrelated distribution with the admin identity.

Investigate with CloudTrail: sessions are named `wtfa-deploy-<run_id>-<attempt>` and
`wtfa-plan-<run_id>-<attempt>`; match them to `gh run list` and look for sessions without a matching run.

```bash
aws cloudtrail lookup-events --region us-east-1 --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity --max-results 50
aws cloudtrail lookup-events --region us-east-1 --lookup-attributes AttributeKey=Username,AttributeValue=wtfa-deploy-<RUN_ID>-<ATTEMPT>
```

Then check GitHub: audit log, environment approvals, recent workflow changes. Republish known-good content,
re-apply the policies (checklist step 6, or step 3 if the stack was never deployed) and re-enable the workflow.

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
object may be unknowable; check `PutObject` access via the role sessions above and enable S3 data events if
you need that record going forward (billed).

### DNS changes

```bash
aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> \
  --query "ResourceRecordSets[?contains(Name, 'wtfa.bermanoc.net')]"
aws cloudtrail lookup-events --region us-east-1 \
  --lookup-attributes AttributeKey=EventName,AttributeValue=ChangeResourceRecordSets --max-results 50
```

Expected: A and AAAA alias records for `wtfa.bermanoc.net` to the distribution, and one CNAME
`_<token>.wtfa.bermanoc.net`. A run of `plan` shows drift on these records. A deleted record is recreated by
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
bootstrap policies (they only create: pin first, checklist step 6, or use the local fallback). A failed publish never deletes anything: the previous revision's files stay
in the bucket and the error names the revision to roll back to. Re-run after fixing the cause.

### Terraform state corruption

Stop all runs (`gh workflow disable deploy.yml`), restore the last good version (see State recovery), run
`plan` locally, re-enable the workflow.

### Emergency credential revocation summary

| Credential | Revoke |
|---|---|
| GitHub OIDC sessions | `revoke-older-sessions` inline deny (above), or delete the role policies |
| Future OIDC sessions | `gh workflow disable deploy.yml`; or remove the trust policy / delete the roles |
| Admin identity | Your normal IAM / Identity Center procedure; it is never stored in GitHub |
| GitHub account | Rotate the password and 2FA, review sessions, PATs, SSH keys and the audit log |

## Unexpected charges

Incident procedure for cost spikes (see also Cost monitoring below).

1. Find the service: Billing -> Cost Explorer, group by Service, daily granularity, or
   `aws ce get-cost-and-usage --time-period Start=<YYYY-MM-01>,End=<YYYY-MM-DD> --granularity DAILY --metrics UnblendedCost --group-by Type=DIMENSION,Key=SERVICE`.
2. CloudFront: console -> CloudFront -> Reports & analytics (usage, popular objects, top referrers, viewers)
   for this distribution. Standard logging is off by design (no visitor IPs stored); enable it temporarily if
   you need request-level detail, and turn it off afterwards.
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

Conclusion: below the CloudFront free tier the incremental cost is about **$0/month**. Only sustained or
abusive traffic costs money, which is what the budget alerts and the Unexpected charges procedure are for.

## Testing locally

No AWS credentials needed:

```bash
python -m unittest discover -s tests
python scripts/check-site.py
terraform -chdir=infra init -backend=false -lockfile=readonly && terraform -chdir=infra test
python -m http.server 8000 --directory site      # preview at http://localhost:8000
```
