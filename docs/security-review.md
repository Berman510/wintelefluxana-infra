# Security review: production readiness of wtfa.bermanoc.net

| | |
|---|---|
| Reviewed commit | `d3b4a88b710d0f36a5344974db8e2cb1377af5bb3286bcae1ef369ab01a28dad` (`master` at review start; this repository uses SHA-256 object IDs) |
| Review date | 2026-12-09 |
| Remediation | branch `security/production-hardening` (merged; production since 2026-12-10) |
| Post-deployment review | independent review of commit `45a2b76`; remediation on branch `security/post-deploy-review` (this PR) |
| Terragrunt adoption | 2026-12-10, branch `infra/terragrunt`; see [below](#terragrunt-adoption-2026-12-10) |
| Scope | this repository and the AWS/GitHub resources it manages or depends on |

Real account, zone, distribution and certificate IDs are replaced with placeholders (`<ACCOUNT_ID>`, `<ZONE_ID>`, ...).
"Before" evidence cites `file:line` in the reviewed commit. To see it:

```bash
C=d3b4a88b710d0f36a5344974db8e2cb1377af5bb3286bcae1ef369ab01a28dad
git show "$C:.github/workflows/deploy.yml" | cat -n
```

## Terragrunt adoption (2026-12-10)

The production stack now runs through Terragrunt v1.2.4 (`root.hcl`, `infra/terragrunt.hcl`). Security-relevant
properties:

- **The state bucket is never managed by Terragrunt.** There is no `remote_state` block, so Terragrunt never
  creates or "fixes" the bucket; it stays bootstrapped by `scripts/bootstrap-state.sh` and checked by
  `scripts/state_preflight.py` before every credentialed init. The partial `backend "s3"` block stays in
  `infra/versions.tf`; Terragrunt only adds the bucket and region. State did not move (same key
  `wtfa-site/production.tfstate`).
- **Same module, same lock file.** `infra/terragrunt.hcl` has no `source`, so the module runs in place with the
  committed `.terraform.lock.hcl`; init always gets `-lockfile=readonly` and `-input=false`, plan and apply get
  `-lock-timeout=5m`.
- **Fail closed on missing settings.** Inputs come from `AWS_ACCOUNT_ID`, `AWS_REGION`, `ROUTE53_ZONE_ID`,
  `TF_STATE_BUCKET` and `TF_STATE_REGION` with no defaults; a missing one stops Terragrunt before Terraform runs.
  `TF_VAR_*` are no longer used. CI checks this (`terragrunt render` must fail with a setting unset).
- **Pinned binary.** CI installs Terragrunt v1.2.4 from `scripts/ci/install-tools.sh`, checksum-verified against the
  release's `SHA256SUMS`; local use must install the same version and verify it the same way.
- **Unchanged:** `plan_guard.py` and the change-set digest (`terragrunt show -json` output parses as before), the
  three-job workflow, and IAM (Terragrunt needs no extra AWS permissions). `terraform fmt`, `validate` and `test`
  stay plain Terraform without a backend or AWS access.
- **Verified 2026-12-10:** a local read-only `terragrunt plan -lock=false` against the live backend showed no
  changes, and its `terragrunt show -json` output parses for `plan_guard.py`.

## Post-deployment review (2026-12-10)

An independent review of commit `45a2b76`, after the first production deployment, confirmed the CI results (119
Python tests, 7 Terraform tests, gitleaks, trivy, tflint, shellcheck, actionlint) and the production deployment logs
(state preflight, OIDC, file hashes, deployed revision, homepage headers, HTTPS redirect, custom 404). It raised
the items below. Sections 2-8 are updated to match. Nothing was changed in AWS or GitHub by this PR: no live
changes, credential changes, destructive operations or deployments.

| # | Item | Severity | Status | What changed | Tests |
|---|---|---|---|---|---|
| 1 | Routine publish used the infrastructure role and read Terraform state | Medium | Fixed in this PR - owner must activate | New publisher role `wtfa-site-github-publish` (trust: environment `production-publish`; inline policy `wtfa-site-publish`): site bucket reads for verification, Get/GetObjectVersion/Put/Delete on the site bucket's objects only, `cloudfront:ListDistributions`, Get/CreateInvalidation/GetInvalidation only on distributions tagged `Project=wtfa-site`; explicit Deny of version deletion, lifecycle, bucket policy, versioning, PAB, ownership, ACLs, bucket deletion, CloudFront update/delete/tag/untag, `iam:*`, `organizations:*`, `sts:AssumeRole`. No Terraform state, DNS or ACM. Needs no resource IDs. `publish.py` no longer reads Terraform outputs (bucket `wtfa-site-<ACCOUNT_ID>-<REGION>`; distribution = the only one whose aliases include the hostname, or `SITE_DISTRIBUTION_ID`; then full verification). `deploy.yml`: jobs `plan` / `apply` (apply only, environment `production`, infrastructure role, no publishing) / `publish` (environment `production-publish`, `vars.AWS_PUBLISH_ROLE_ARN`, 1800 s session). The infrastructure role lost object writes and invalidation and denies them (`NoWebsiteContentWrites`) | `iam/publish-policy.json.tmpl`, `iam/trust-policy.json.tmpl`, `iam/render.py`, `iam/deploy-policy.json.tmpl`, `iam/bootstrap-deploy-policy.json.tmpl`, `scripts/publish.py`, `scripts/wtfa_common.py`, `.github/workflows/deploy.yml` | `test_repository.py`: `test_publishing_uses_its_own_role_and_environment`, `test_publisher_is_limited_to_website_content`, `test_infrastructure_role_cannot_rewrite_content_or_history`; `test_publish.py`: `test_never_uses_terraform_state`, `test_distribution_found_by_alias`, `test_no_distribution_with_the_alias`, `test_ambiguous_distribution_alias`, `test_explicit_distribution_id_is_still_verified`, `test_malformed_explicit_distribution_id`; `iam/simulate.py`: 19 publisher cases in both modes |
| 2 | Infrastructure role could change lifecycle and bucket policy, so it could shorten rollback history | Medium | Fixed in this PR - owner must activate | `s3:PutLifecycleConfiguration` and `s3:PutBucketPolicy` moved from Allow to the `NeverDestroyOrEscalate` Deny; `plan_guard.py` rejects CI *updates* to bucket policy, lifecycle, versioning, public access block and ownership controls (`ADMIN_ONLY_UPDATES`; creates still allowed for a first deployment); a local administrator passes `--admin`. Trust boundary: only the owner's admin identity can change rollback-history retention or the bucket policy. The one-time bootstrap deploy policy can still create them (first deployment only). Noncurrent retention stays 30 days by design | `iam/deploy-policy.json.tmpl`, `scripts/plan_guard.py` | `test_plan_guard.py`: `test_bucket_guardrail_updates_are_admin_only`, `test_bucket_guardrails_may_be_created_by_ci`, `test_admin_only_set_is_the_bucket_guardrails`; `test_repository.py`: `test_infrastructure_role_cannot_rewrite_content_or_history`; simulate.py |
| 3 | `state_preflight.py` combined required Deny actions without checking each action's resource scope | Medium | Fixed in this PR | Bucket-level denies (`DeleteBucket`, `PutBucketVersioning`, `PutLifecycleConfiguration`) checked on the bucket ARN and `DeleteObjectVersion` on `bucket/*`, separately (wildcard actions such as `s3:Delete*` count); only unconditional Deny with `Principal "*"` counts; `NotPrincipal`/`NotAction`/`NotResource` rejected; any Allow to a principal outside the account (other account, service, federated, `"*"`) rejected | `scripts/state_preflight.py` | `test_state_preflight.py` (9 new): `test_object_deny_on_bucket_arn_only_is_not_protection`, `test_bucket_denies_on_object_arn_only_are_not_protection`, `test_split_statements_with_correct_scopes_pass`, `test_wildcard_action_denies_count`, `test_conditional_deletion_deny_is_not_protection`, `test_deny_for_a_single_principal_is_not_protection`, `test_not_principal_rejected`, `test_cross_account_and_service_allows_rejected`, `test_same_account_allow_is_accepted` |
| 4 | A failed smoke test left the new revision live | Medium | Fixed in this PR | Before uploading, `publish.py` records the current S3 version ID of every object it will overwrite (restore point). If the smoke test still fails after 10 attempts it copies those versions back (checksummed), deletes keys only the failed revision added (delete markers; versions retained), invalidates, re-runs the smoke test against the previous manifest and fails the job with "Restored and verified previous revision ..." or a restore failure that needs manual rollback. A first publish (no previous revision) cannot restore. Content-hashed asset names evaluated and not adopted (see accepted risks) | `scripts/publish.py` | `test_publish.py`: `test_restore_point_is_recorded_before_any_upload`, `test_failed_smoke_test_restores_and_verifies_previous_revision`, `test_restore_that_does_not_verify_is_reported`, `test_restore_copy_failure_is_reported`, `test_unversioned_object_cannot_be_a_restore_point`, `test_first_publish_smoke_failure_deletes_nothing` |
| 5 | Plan digest covered proposed values but not prior values | Low | Fixed in this PR | Digest covers address, actions, `before`, `before_sensitive`, `after`, `after_unknown`, `after_sensitive` of every changed resource; documented as a change-set digest (same changes from the same starting point), not a byte-identical plan | `scripts/plan_guard.py` | `test_plan_guard.py`: `test_digest_covers_prior_values` and the existing digest tests |
| 6 | Smoke test checked security headers and MIME types only on the homepage | Low | Fixed in this PR | Content-Type and all 7 security headers checked on every manifest file, `deploy-manifest.json` and the 404 response (CloudFront adds the headers to all of them, checked live on 2026-12-10) | `scripts/smoke_test.py` | `test_smoke.py`: `test_security_headers_checked_on_every_file`, `test_manifest_response_checked`, `test_wrong_mime_type_detected` |
| 7 | Public Actions logs show identifiers; rendered IAM policies were written to the job summary | Info | Fixed in this PR (partly); rest accepted residual risk | Step that rendered the pinned policies into the job summary removed; render them locally from `terragrunt output -json`. Account ID, bucket names, zone ID and distribution ID in plan output remain | `.github/workflows/deploy.yml` | `test_repository.py`: `test_rendered_policies_are_not_published_in_logs` |
| 8 | Keep the static architecture and the verified manual install recommendation | n/a | Unchanged (no action needed) | No WAF, compute, databases, trackers or paid services added (aggregate statistics: [website-statistics.md](website-statistics.md)) | n/a |
| 9 | Decommissioning runbook must cover new identities | n/a | Fixed in this PR | `docs/decommission.md` covers the publisher role, the `production-publish` environment and `AWS_PUBLISH_ROLE_ARN` | n/a (documentation) |

**Fixed in code:** items 1-6 and 9; item 7 partly. Items 1 and 2 protect production only after the owner
activates them (steps a-e below); until then production runs the pinned policies from the first deployment, and
the new `publish` job fails closed because `AWS_PUBLISH_ROLE_ARN` is not set.

**Accepted residual risks:**

- **Mixed-version window without content-hashed names.** No build step, 6 files, assets cached 300 s and HTML
  60 s, assets uploaded before HTML so a new page never references a missing asset. A visitor may briefly get new
  HTML with an old cached asset (or the reverse after a restore) for at most a few minutes.
- **Identifiers in public logs** (account ID, bucket names, zone ID, distribution ID, ARNs in plan output). They are
  identifiers, not credentials; hiding them is not an access-control boundary and none of the controls depend on it.
- **The publisher can overwrite and delete current website objects.** Bounded by bucket versioning and 30-day
  noncurrent retention: it cannot delete versions, change lifecycle, versioning or the bucket policy, so any
  overwritten revision can be restored by an administrator for 30 days.
- **`cloudfront:ListDistributions` on `"*"`** (no resource-level scoping exists): the publisher can list the
  account's distributions, read only.
- **Tag-scoped invalidation and distribution reads** rely on only administrator and infrastructure identities being
  able to tag distributions (the publisher denies `TagResource`/`UntagResource`). A distribution tagged
  `Project=wtfa-site` by mistake could have its cache invalidated: cost and cache flush only.

**Owner-only verification and activation** (not done; each step needs the owner's approval; order matters;
commands in `docs/operations.md` and `iam/README.md`):

- a. Create the GitHub environment `production-publish` (deployment branch `master` only). Reviewer optional, the
  owner's choice: a required reviewer gives parity with `production`; none means approving `apply` once, since
  content comes only from protected `master`.
- b. Render outside the repository (`python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs
  ../wtfa-outputs.json --region us-west-2 --github-sub-prefix "repo:OWNER@OWNER_ID/REPO@REPO_ID" --validate`),
  run `python3 iam/simulate.py --rendered ../wtfa-iam-rendered` (70 cases), then create role
  `wtfa-site-github-publish` with `trust-publish.json`, `--max-session-duration 3600` and tag `Project=wtfa-site`,
  put inline policy `wtfa-site-publish` from `publish-policy.json`, and set `AWS_PUBLISH_ROLE_ARN` on
  `production-publish`. Never commit rendered files.
- c. Merge this PR (the `publish` job needs a and b first; otherwise publishing fails closed).
- d. Replace the infrastructure role's pinned policy in place: `put-role-policy` `wtfa-site-deploy` on
  `wtfa-site-github-deploy` with the new rendered `deploy-policy.json` (same name; within the size limit).
- e. Verify: run `publish` from CI (publisher role, smoke test passes), then `plan` to confirm no drift.

## 1. Scope and method

What was inspected:

- **Code at the reviewed commit:** `infra/*.tf`, `.github/workflows/{ci,deploy}.yml`, `scripts/bootstrap-state.sh`,
  `scripts/publish.sh`, `scripts/check-site.py`, `site/`, `README.md` (setup and IAM guidance).
- **Live GitHub settings (read-only, `gh api`):** environment `production`, its variables and branch policy, the
  `master` ruleset, Actions permissions, fork PR approval, secret scanning, private vulnerability reporting, Dependabot.
- **Live AWS (read-only):** caller identity; state bucket configuration and policy; IAM roles, inline policies and the
  GitHub OIDC provider; counts of CloudFront distributions and us-east-1 ACM certificates; budgets. Nothing was
  changed. `scripts/inventory-aws.sh` (added in this PR) repeats this inventory with a read-only client.
- **IAM Access Analyzer** `validate-policy` on the rendered policies (via `iam/render.py --validate`), and
  `aws iam simulate-custom-policy` through `iam/simulate.py` (47 steady-state cases; 49 cases for the one-time
  bootstrap policies with `--bootstrap`; after the post-deployment review 70 and 68 cases, each including 19
  publisher cases).
- **Secrets:** `gitleaks git` over the full history of all 3 commits in the repository: no leaks.
- **Tools run locally and in CI:** `terraform fmt/validate/test`, `tflint` (+ AWS ruleset), `trivy config`,
  `actionlint`, `shellcheck`, Python unit tests.
- **Site claims** compared with the application repository `Berman510/wintelefluxana` (latest release v1.7.2).

Out of scope: the application repository itself, AWS services' own security, and load or penetration testing.

## 2. Controls

### Implemented and verified (in this PR, covered by tests or tool runs)

| Area | Control | Where |
|---|---|---|
| Account pinning | `allowed_account_ids` on both providers; precondition caller account == `aws_account_id` | `infra/versions.tf`, `infra/main.tf` |
| DNS | Zone looked up by required `hosted_zone_id`; postcondition: name `bermanoc.net` and public name servers; hostname-in-zone check; `allow_overwrite = false` | `infra/main.tf`, `infra/variables.tf` |
| Destroy protection | No destroy operation in workflows; `prevent_destroy` on site bucket, distribution, ACM validation record | `.github/workflows/deploy.yml`, `infra/main.tf` |
| Content rollback | Site bucket versioning; lifecycle: noncurrent 30 days, expired delete markers, abort multipart 7 days | `infra/main.tf` |
| Origin | Private bucket, all 4 public access block flags, `BucketOwnerEnforced`, SSE-S3, TLS-only policy, OAC SigV4 `always`, read scoped to the distribution ARN | `infra/main.tf` |
| Edge | `redirect-to-https`, GET/HEAD only, `TLSv1.2_2021`, CSP/HSTS/XFO/nosniff/Referrer/Permissions/Cross-Origin-Opener-Policy headers | `infra/main.tf` |
| Pipeline identity | OIDC only (no access keys); three roles, each limited to its own job and environment: plan (read-only, `production-plan`), infrastructure/deploy (`production`, required reviewer; no website content writes or invalidation, `NoWebsiteContentWrites`) and publisher (`production-publish`; website objects and tag-scoped invalidation only, no Terraform state, DNS or ACM); settings fail closed before credentials | `deploy.yml`, `iam/*.tmpl`, `scripts/check_deploy_settings.py` (publisher: owner must activate, see the post-deployment review) |
| Reviewed change set | Plan job computes a change-set digest (address, actions, prior and proposed values with unknown/sensitive markers of every changed resource); apply job re-plans and refuses any different or empty digest. Not a byte-identical plan guarantee | `scripts/plan_guard.py`, `deploy.yml` |
| Plan allowlist | Only the 20 known resources; rejects delete/replace/forget/import/moved, modules, errored plans, wrong account/zone/hostname/bucket/alias; in CI rejects updates to bucket policy, lifecycle, versioning, PAB and ownership (`--admin` locally) | `scripts/plan_guard.py` |
| State | Preflight fails closed unless owner, region, versioning, SSE, all PAB flags, `BucketOwnerEnforced`, TLS-only, and unconditional `Principal "*"` denies of bucket-level deletion/versioning/lifecycle on the bucket ARN and of `DeleteObjectVersion` on `bucket/*`; rejects `NotPrincipal`/`NotAction`/`NotResource` and any Allow to principals outside the account | `scripts/state_preflight.py` |
| Terragrunt wrapper | Terragrunt never manages the state bucket: no `remote_state` block (it can neither create nor modify the bucket), partial `backend "s3"` block kept in `infra/versions.tf`, state key unchanged; module runs in place (no `source`) with the committed lock file; every input and backend setting from the environment with no default (missing -> fails before Terraform); no extra AWS permissions | `root.hcl`, `infra/terragrunt.hcl`; `test_repository.py`: `test_terragrunt_never_manages_the_state_bucket`, `test_deploy_runs_terraform_only_through_terragrunt` |
| State bootstrap | Expected-account guard; only 404 means "free"; partial-failure handler; adds `DenyStateDeletion` | `scripts/bootstrap-state.sh` |
| Publishing | Publisher role, no Terraform state (bucket name derived from account and region, distribution found by alias); manifest built before AWS calls; target verification; restore point (current version IDs) recorded before uploads; SHA-256 checksummed uploads, `index.html` last; smoke test of every file, revision, Content-Type and security headers on every file, the manifest and the 404, redirect; on failure automatic restore of the previous revision and a second smoke test; prune only after success | `scripts/publish.py`, `scripts/smoke_test.py`, `scripts/site_manifest.py` |
| Supply chain | Actions pinned by SHA; tools pinned and checksum-verified, including Terragrunt v1.2.4 (`terragrunt_version_constraint` in `root.hcl`); `-lockfile=readonly` (from `root.hcl` in the deploy jobs); Dependabot for Actions and Terraform | `scripts/ci/install-tools.sh`, `root.hcl`, workflows, `.github/dependabot.yml` |
| CI | Credential-free; gitleaks full history; unit tests; shellcheck; actionlint; terraform fmt/validate/test (plain Terraform, no backend); `terragrunt hcl fmt --check` and a check that `root.hcl` fails with a setting missing; tflint; trivy | `.github/workflows/ci.yml` |
| IAM templates | Plan/deploy policies pinned to exact ARNs; deploy policy explicitly denies destroy/escalation actions and bucket policy/lifecycle changes (`NeverDestroyOrEscalate`) and website content writes (`NoWebsiteContentWrites`); publisher policy needs no resource IDs and denies version deletion, bucket configuration, CloudFront changes and escalation; Route 53 record-scoped conditions | `iam/*.tmpl`, verified by `iam/simulate.py` (70/70) |
| IAM lifecycle: bootstrap, then pin | First deployment runs in CI under one-time bootstrap policies that need no resource IDs: read-only plan policy; deploy policy may create only a distribution tagged `Project=wtfa-site`, an ACM certificate for exactly `wtfa.bermanoc.net` (DNS, RSA_2048, tagged), the site bucket (Deny with `NotResource` for bucket create/guardrail changes elsewhere), and the site's records; no website content writes or invalidation (the publisher's job); explicit Deny of every CloudFront `Update*`/`Delete*`/`UntagResource`, ACM delete/export/untag/`UpdateCertificateOptions`, bucket/version deletion, ACLs, `iam:*`, `organizations:*`, `sts:AssumeRole` (`NeverModifyDestroyOrEscalate`). After `apply` the owner renders the pinned policies locally from `terragrunt output -json` (no longer printed to the public job summary) and replaces the bootstrap policies with them | `iam/bootstrap-*-policy.json.tmpl`, `iam/render.py --bootstrap`, verified by `iam/simulate.py --bootstrap` (68/68) and Access Analyzer (no findings on plan, deploy, publish, bootstrap and state bucket policies) |

### Documented only (procedure, not enforced by code)

- Decommissioning: `docs/decommission.md` (deliberate local code change by an administrator).
- Incident handling, rollback, unexpected charges, temporary logging: `docs/operations.md`.

### Requires owner configuration (not effective until the owner applies it)

- Apply the state bucket policy (M-3).
- One-time IAM grant: create the plan role and put the bootstrap policies on both roles (H-1). Nothing can grant
  itself permissions, so this is the only unavoidable manual IAM step.
- GitHub: `production-plan` environment and `AWS_PLAN_ROLE_ARN`; required reviewer on `production` (M-1).
- After the first CI `apply`: pin the policies (replace the bootstrap policies with the ones rendered from
  Terraform outputs).
- Post-deployment review: environment `production-publish`, publisher role `wtfa-site-github-publish` with
  `AWS_PUBLISH_ROLE_ARN`, and the updated pinned `wtfa-site-deploy` policy (steps a-e in the post-deployment
  review section).
- Repository settings (L-6); AWS Budgets alert. See section 6.

## 3. Findings

Status values: **Fixed in PR**, **Fixed in PR, owner must apply**, **Accepted**, **Owner action**.

### Critical

None.

### High

#### H-1 Live deploy role can change or delete unrelated CloudFront distributions and certificates

- **Evidence (live):** role `wtfa-site-github-deploy` has an inline policy `wtfa-site-deploy`, applied out of band
  from the earlier setup guidance (reviewed commit `README.md:103-114` describes a permission table, "not a tested
  drop-in IAM policy", including create/delete on CloudFront and the bucket). It grants
  `cloudfront:UpdateDistribution`, `DeleteDistribution`, `CreateInvalidation` on `"*"` and `acm:DeleteCertificate`
  on `"*"`. The account also holds 2 unrelated CloudFront distributions and 3 us-east-1 certificates.
  `simulate-custom-policy` against the live policy returned `allowed` for UpdateDistribution, DeleteDistribution
  and CreateInvalidation on another distribution's ARN, DeleteCertificate on another certificate, and
  `s3:DeleteBucket` on the site bucket.
- **Impact and preconditions:** anyone who can run a job in the `production` environment (a `master` workflow run,
  or a compromised Action in it) can take down or repoint unrelated sites and delete their certificates. The role is
  assumable only from this repository's `production` environment, which limits but does not remove the exposure.
- **Remediation implemented:** `iam/deploy-policy.json.tmpl` and `iam/plan-policy.json.tmpl` pinned to the exact
  distribution, OAC, cache policy, response headers policy, certificate, zone and bucket ARNs, with an explicit
  `NeverDestroyOrEscalate` deny; `iam/trust-policy.json.tmpl` (immutable OIDC subject, one environment);
  `iam/render.py` (renders outside the repository, optional Access Analyzer validation); `iam/simulate.py`.
  Because the pinned policies need resource IDs that exist only after the first deployment, the role lifecycle is
  **bootstrap, then pin** (owner decision, 2026-12-09, chosen over a never-pinned tag-scoped model):
  1. One-time grant by the owner: `iam/render.py --bootstrap` (needs only `--account`, `--zone-id`, `--region`,
     `--github-sub-prefix`; no Terraform outputs) renders `bootstrap-plan-policy.json` (read-only plus the lock
     file) and `bootstrap-deploy-policy.json` (create-only, tag/name-conditioned, with the explicit
     `NeverModifyDestroyOrEscalate` deny described in section 2), applied as inline policies
     `wtfa-site-plan-bootstrap` and `wtfa-site-deploy-bootstrap`, both roles with a 3600 s maximum session.
  2. The first deployment runs in CI (`apply`): plan job with the read-only role, deploy job after approval with
     digest binding; after publishing it rendered the pinned policies into the job summary (applies nothing). Since
     the post-deployment review that step is removed: render locally from `terragrunt output -json`.
  3. Pin: the owner puts `wtfa-site-plan` / `wtfa-site-deploy` (rendered from Terraform outputs) on the roles and
     deletes the two bootstrap policies. The bootstrap window, and its residual risk (section 5), ends here.
- **Regression tests:** `iam/simulate.py`, 47 cases, 0 unexpected decisions (run against rendered policies);
  `iam/simulate.py --bootstrap`, 49 cases, 0 unexpected decisions (run against the real account); after the
  post-deployment review 70 and 68 cases (incl. 19 publisher cases each), 0 unexpected decisions;
  `tests/test_repository.py`: `test_no_wildcard_allows`, `test_deploy_policy_denies_destruction_and_escalation`,
  `test_plan_policy_is_read_only_except_the_lock`, `test_trust_policy_is_exact_repository_environment`,
  `test_bootstrap_wildcards_are_create_only_and_conditioned`, `test_bootstrap_never_modifies_existing_cloudfront_or_acm`,
  `test_bootstrap_certificate_request_is_limited_to_the_site`, `test_bootstrap_plan_policy_is_read_only`.
- **Status:** Fixed and applied. The broad inline policy was deleted on 2026-12-09; after the first CI deployment
  (2026-12-10) both roles carry only the pinned policies (rendered from Terraform outputs, Access Analyzer: no
  findings, simulation: 0 unexpected decisions), and a `publish` run on them succeeded.

#### H-2 Destroy in the everyday production workflow

- **Evidence:** `.github/workflows/deploy.yml:8` offers `destroy` next to `plan`/`deploy`, guarded only by typing the
  hostname (`:11-14`, `:51-53`). The destroy step empties the bucket with `aws s3 rm --recursive` (`:124`) **before**
  applying the destroy plan (`:126`), with the same identity used for every deploy (`:63-79`).
- **Impact:** a mistaken or malicious dispatch deletes the site; a failure after `:124` leaves the site serving
  errors with no content and no versions to restore (bucket unversioned, `infra/main.tf:9-12`). The everyday identity
  must hold delete permissions for this to work, which widens H-1.
- **Remediation implemented:** destroy removed from `deploy.yml` (operations are `plan | publish | apply`);
  `prevent_destroy` on `aws_s3_bucket.site`, `aws_cloudfront_distribution.site`, `aws_route53_record.certificate`;
  delete actions explicitly denied in `iam/deploy-policy.json.tmpl`; plan guard rejects delete/replace/forget;
  manual runbook `docs/decommission.md`.
- **Regression tests:** `tests/test_repository.py`: `test_deploy_has_no_destroy_and_no_static_keys`,
  `test_critical_resources_are_protected`, `test_deploy_policy_denies_destruction_and_escalation`;
  `tests/test_plan_guard.py`: `test_delete_rejected`, `test_replace_rejected`, `test_forget_rejected`;
  `infra/tests/guards.tftest.hcl`: `intended_public_zone_plans` (`force_destroy == false`); simulate.py
  "DENY delete own distribution", "DENY delete website bucket".
- **Status:** Fixed in PR.

### Medium

#### M-1 Plan review was advisory and not bound to what was applied

- **Evidence:** `deploy.yml:90-109` plans and applies in one job; a `plan` run only stops early, and a later
  `deploy` run re-plans without reference to any reviewed plan. Environment `production` (`:26-28`) has no required
  reviewer (live). Plans ran with the write-capable identity (`:63-79`).
- **Impact:** a change set that nobody reviewed can be applied, e.g. after a state or code change between runs.
- **Remediation implemented:** job `plan` (environment `production-plan`, read-only role `vars.AWS_PLAN_ROLE_ARN`,
  plan printed to the log, never uploaded) emits a change-set digest; job `deploy` (environment `production`)
  re-plans and runs `plan_guard.py --expect-digest`, failing closed on any difference or an empty digest.
  Owner adds a required reviewer to `production`.
- **Regression tests:** `test_plan_guard.py`: `test_digest_is_stable_and_order_independent`,
  `test_digest_changes_when_the_change_set_changes`, `test_cli_expect_digest_mismatch_fails_closed`;
  `test_repository.py`: `test_deploy_binds_apply_to_reviewed_plan`, `test_deploy_permissions_are_job_scoped`.
- **Status:** Fixed in PR, owner must apply (reviewer, `production-plan` environment, plan role).

#### M-2 Silent fallback to long-lived access keys

- **Evidence:** `deploy.yml:63-79`: if `vars.AWS_ROLE_ARN` is empty, static `secrets.AWS_ACCESS_KEY_ID` /
  `AWS_SECRET_ACCESS_KEY` are used; `README.md:97-99` documented this path.
- **Impact:** unsetting one variable silently switches to non-expiring credentials that live outside the
  environment's OIDC trust boundary.
- **Remediation implemented:** OIDC only in `deploy.yml`; `scripts/check_deploy_settings.py` fails closed before
  credentials unless the role ARN is a `wtfa-site-*` role in the configured account and all settings are valid.
- **Regression tests:** `test_deploy_settings.py`: `test_each_missing_setting_fails_closed`, `test_invalid_values`,
  `test_role_in_another_account_rejected`; `test_repository.py`: `test_deploy_has_no_destroy_and_no_static_keys`.
- **Status:** Fixed in PR. Delete any leftover `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` secrets if present.

#### M-3 State bucket protections incomplete

- **Evidence:** the workflow checked only owner and versioning (`deploy.yml:86-87`). The bootstrap policy was
  TLS-only (`bootstrap-state.sh:26-27`); nothing prevented deleting state versions, suspending versioning, adding
  expiry rules or deleting the bucket. Live: the existing state bucket has no `DenyStateDeletion` statement.
- **Impact:** loss of state history (and with it safe recovery) from one mistaken or compromised identity.
- **Remediation implemented:** `scripts/state_preflight.py` (read-only, fails closed: owner, region, versioning,
  SSE, all 4 PAB flags, `BucketOwnerEnforced`, TLS-only and `DenyStateDeletion` statements, no public Allow), run
  before every credentialed init (`terragrunt init` since 2026-12-10); `bootstrap-state.sh` now adds `DenyStateDeletion`;
  `iam/state-bucket-policy.json.tmpl` for the existing bucket; IAM templates grant only the state key and lock file.
- **Regression tests:** `test_state_preflight.py`: `test_missing_deletion_protection`,
  `test_partial_deletion_protection`, `test_versioning_suspended`, `test_public_access_block_partial`,
  `test_acls_enabled`, `test_public_allow_statement`, `test_bucket_owned_elsewhere_or_missing`, and others.
- **Status:** Fixed in PR, owner must apply the bucket policy (the workflow refuses to run until then).

#### M-4 DNS changes not confined to the intended zone and records

- **Evidence:** `variables.tf:23-27` made `hosted_zone_id` optional and `deploy.yml:38` defaulted it to `''`, so
  the zone was found by name (`main.tf:3-7`); an explicit ID was used unverified (`variables.tf:47-48`). Records
  (`main.tf:47-54`, `:204-215`) relied on the provider default for overwrites, which nothing asserted. The IAM
  guidance granted record changes on the whole zone.
- **Impact:** a wrong ID (e.g. the `deploy.bermanoc.net` zone) or overly broad permissions could alter
  shared records in `bermanoc.net`.
- **Remediation implemented:** required, validated `hosted_zone_id`; data source by ID with a postcondition
  (name `bermanoc.net` and public name servers); `check "hostname_inside_zone"`; `allow_overwrite = false`;
  plan guard pins record zone, names and types; deploy policy uses
  `route53:ChangeResourceRecordSets{NormalizedRecordNames,RecordTypes,Actions}` with `ForAllValues` + `Null`
  (A/AAAA for the hostname, CNAME only for `_*.hostname`, CREATE/UPSERT only).
- **Regression tests:** `guards.tftest.hcl`: `private_zone_with_same_name_is_rejected`,
  `zone_id_of_another_zone_is_rejected`, `hostname_outside_the_zone_is_flagged`, `malformed_zone_id_is_rejected`;
  `test_plan_guard.py`: `test_dns_record_in_other_zone_rejected`, `test_dns_record_other_name_rejected`,
  `test_dns_overwrite_rejected`, `test_validation_record_other_name_rejected`, `test_wrong_zone_variable_rejected`;
  `test_repository.py`: `test_route53_changes_are_record_scoped_with_null_checks`;
  simulate.py: 16 Route 53 cases (apex MX/NS/SOA/A, wildcards, DELETE, mixed batches, missing context, other zone).
- **Status:** Fixed in PR (IAM part: owner must apply).

#### M-5 Publishing could break the site and could not prove what was live

- **Evidence:** `publish.sh:16` ran `aws s3 sync --delete` (old assets deleted before anything was verified);
  `:21` checked only the phrase `Your PC.` and a 200 for `site.css`; `:7-13` verified the bucket name but never the
  distribution's identity, origin or alias; the bucket was unversioned (`main.tf:9-12`), so there was no rollback.
- **Impact:** a partial upload or wrong target leaves a broken or mixed site with no recovery path; a stale cache or
  wrong distribution can pass the smoke test.
- **Remediation implemented:** `scripts/publish.py` (manifest of `site/` built and validated before AWS calls;
  account, bucket and distribution verification; checksummed uploads, assets then HTML, `index.html` last;
  `deploy-manifest.json` with the git SHA; invalidate and wait; `smoke_test.py` with 10 x 15 s attempts; prune only
  keys unused by the current and previous manifests after success; on failure nothing is deleted and the previous
  revision is named); `site_manifest.py`; bucket versioning with 30-day noncurrent retention. Requires a clean
  `site/` and, when `GITHUB_SHA` is set, `GITHUB_SHA == HEAD`. `--dry-run` verifies without writing.
- **Regression tests:** `test_publish.py` (all 20, e.g. `test_failed_smoke_test_never_deletes_and_reports_rollback`,
  `test_prunes_only_keys_unused_by_current_and_previous_revision`, `test_incorrect_distribution`,
  `test_bucket_policy_not_scoped_to_distribution`, `test_symlink_rejected`); `test_smoke.py` (all 10).
- **Status:** Fixed in PR. Post-deployment review items 1, 4 and 6 move publishing to its own publisher role
  without Terraform state, add automatic restore of the previous revision and extend the smoke test; see the
  post-deployment review section.

#### M-6 Plan guard checked only for deletes

- **Evidence:** `deploy.yml:108`: one-line check for `"delete"` in actions; imports, `moved`, `removed`/forget,
  unknown resources and values were not checked.
- **Impact:** a code change could adopt (import), re-address or forget resources, or point records and aliases
  elsewhere, and still be applied.
- **Remediation implemented:** `scripts/plan_guard.py` allowlist (see section 2).
- **Regression tests:** `test_plan_guard.py` (26 tests), e.g. `test_import_rejected`, `test_moved_resource_rejected`,
  `test_unexpected_resource_rejected`, `test_module_resources_rejected`, `test_errored_and_incomplete_plans_rejected`,
  `test_publish_mode_requires_no_infrastructure_changes`, `test_sensitive_values_are_not_printed`;
  `test_repository.py`: `test_every_managed_resource_is_in_the_plan_guard_allowlist`.
- **Status:** Fixed in PR.

### Low

| ID | Finding and evidence | Remediation | Tests | Status |
|---|---|---|---|---|
| L-1 | Providers not pinned to the account; only runtime `sts` checks (`versions.tf:19-35`, `deploy.yml:85`, `publish.sh:10`) | `allowed_account_ids` on both providers; required `aws_account_id`; precondition on `aws_s3_bucket.site` | `guards.tftest.hcl`: `credentials_for_another_account_are_rejected`, `malformed_account_id_is_rejected`; `test_publish.py`: `test_wrong_account_credentials` | Fixed in PR |
| L-2 | `terraform init` without `-lockfile=readonly` (`ci.yml:32`, `deploy.yml:88`): providers outside the committed lock could be selected | `-lockfile=readonly` in CI and both deploy jobs (deploy jobs: added by `root.hcl` to every `terragrunt init` since 2026-12-10) | `test_repository.py`: `test_terraform_init_uses_readonly_lockfile` | Fixed in PR |
| L-3 | CI (`ci.yml:17-33`) had no secret scanning, IaC/workflow/shell linting or negative-path tests | gitleaks (full history), tflint, trivy, actionlint, shellcheck, `terraform test`, unit tests; tools pinned and checksum-verified | CI job `validate`; `test_repository.py`: `test_ci_is_credential_free`, `test_ci_tools_are_checksum_pinned`, `test_actions_are_pinned_to_full_commit_shas`, `test_trivy_exceptions_are_justified_and_expire` | Fixed in PR |
| L-4 | Elevated `irm ... \| iex` shown as the main install path; verified install less prominent (`site/index.html:27`) | Install section now leads with "Recommended": download the release ZIP, check its SHA-256 and build provenance (buttons: ZIP, checksum, provenance guide); the one-liner is labelled "Quick install", with a warning that it runs PowerShell as administrator and checks the ZIP's SHA-256 but not the bootstrapper's own provenance | n/a (content; `check-site.py` still validates the page) | Fixed in PR |
| L-5 | `bootstrap-state.sh`: no expected-account guard (`:5`); any `head-bucket` failure incl. 403 treated as absent (`:12-15`); partial failure left a half-protected bucket silently (`:22-27`) | Requires `AWS_ACCOUNT_ID` and compares the caller; only 404 proceeds; `trap ... ERR` reports the failed step and recovery; runs `state_preflight.py` at the end | `test_bootstrap.py`: `test_requires_expected_account`, `test_refuses_wrong_account`, `test_refuses_existing_bucket`, `test_refuses_bucket_owned_elsewhere`, `test_refuses_us_east_1`; shellcheck | Fixed in PR |
| L-6 | Live repository settings: ruleset not strict; `production` without reviewers, admins can bypass; private vulnerability reporting disabled; Actions allow all actions without SHA-pinning enforcement; fork approval only for first-time contributors; Dependabot security updates disabled | `SECURITY.md`; steps in `docs/operations.md` | n/a | Owner action |

### Informational

| ID | Observation | Disposition |
|---|---|---|
| I-1 | The default `*.cloudfront.net` hostname also serves the site | Accepted: same content and headers; `<link rel="canonical">` points to `https://wtfa.bermanoc.net/`; the CloudFront function added for `ltfa.bermanoc.net` could refuse it, but it only handles that name |
| I-2 | Account ID and resource names appear in workflow logs and plan output (public repository) | Accepted: identifiers, not secrets; plans are never uploaded as artifacts; sensitive values are not printed by the plan guard. Since the post-deployment review (item 7) rendered IAM policies are no longer written to the job summary. Hiding identifiers is not an access-control boundary |
| I-3 | Trivy AWS-0010: no CloudFront access logging | Accepted until 2027-12-31 (`.trivyignore.yaml`): no visitor tracking or retained visitor IPs ([privacy page](../site/privacy.html)); the built-in reports and free metrics cover the aggregate statistics ([website-statistics.md](website-statistics.md)); cost. Enable temporarily during incidents |
| I-4 | Trivy AWS-0089: no S3 server access logging | Accepted until 2027-12-31: only OAC and the deploy role reach the bucket; CloudTrail covers management events |
| I-5 | Trivy AWS-0011: no WAF | Accepted until 2027-12-31: static GET/HEAD site, no backend; WAF costs at least ~$5/month plus requests |
| I-6 | Trivy AWS-0132: SSE-S3 instead of a CMK | Accepted until 2027-12-31: content is public; a CMK adds cost and key-policy complexity |
| I-7 | Access Analyzer on trust policies: WARNING `SPECIFIC_GITHUB_REPO_AND_BRANCH_RECOMMENDED`, SUGGESTION `CONFIRM_AUDIENCE_CLAIM_TYPE` | Reviewed false positive: the checker does not parse GitHub's immutable subject (`repo:OWNER@OWNER_ID/REPO@REPO_ID:environment:ENV`); the condition is an exact `StringEquals` on repository and environment plus `aud`, and the environments are restricted to `master`. Permission policies: no findings |
| I-8 | Trivy supply-chain compromise of March 2026 (GHSA-69fq-xp46-6x23) | CI pins trivy 0.77.0 (released after the incident), verifies its checksum, and runs with `--skip-check-update` (embedded checks only) |
| I-9 | gitleaks over the full history (3 commits) | No leaks; scan now runs on every CI run |
| I-10 | Site claims checked against `Berman510/wintelefluxana` v1.7.2 | Consistent: HWiNFO free shared memory 12-hour limit and Pro for continuous monitoring; the optional open-source sensor backend (LibreHardwareMonitor in the application repository) described as planned, not released; MIT licence; feature list |
| I-11 | A Terraform test during this work showed `aws_route53_zone.private_zone` is a lookup input, not a returned fact | The postcondition uses the zone name plus a non-empty public name-server set instead; `private_zone_with_same_name_is_rejected` covers it |

## 4. Regression tests

| Suite | Command | Result |
|---|---|---|
| Python unit and negative-path tests | `python -m unittest discover -s tests` | 147 tests, OK (post-deployment review; 119 at commit `45a2b76`); final result in the PR's CI |
| Terraform guard tests (mock providers) | `terraform -chdir=infra test` | 7 runs |
| IAM simulation, steady state (rendered policies, read-only API) | `python3 iam/simulate.py --rendered <DIR>` | 70 cases (incl. 19 publisher cases), 0 unexpected decisions, run against the real account |
| IAM simulation, bootstrap (rendered policies, read-only API) | `python3 iam/simulate.py --rendered <BOOTSTRAP_DIR> --bootstrap` | 68 cases (incl. 19 publisher cases), 0 unexpected decisions, run against the real account |
| IAM Access Analyzer | `python3 iam/render.py ... --validate` | No findings on plan, deploy, publish, bootstrap and state bucket policies (it caught the invalid action `s3:DeleteBucketLifecycle`, removed; `s3:PutLifecycleConfiguration` also governs lifecycle deletion) |
| Static checks | CI job `validate` | see the PR's CI results |

## 5. Remaining risks and limitations

- **Bootstrap window** (from the one-time grant until the policies are pinned; accepted by the owner, 2026-12-09):
  - `cloudfront:TagResource` is allowed on `distribution/*` with request tag `Project=wtfa-site` (CloudFront's
    create-with-tags needs it and the new distribution's ID is unknown). A compromised, approved deploy job could
    therefore tag an unrelated distribution, which would then fall inside the publisher's tag-scoped invalidation
    (cache flush and invalidation cost only). It cannot update, untag or delete any distribution (explicit Deny).
    Since the post-deployment review the bootstrap deploy policy no longer grants `CreateInvalidation` or website
    content writes; at the first deployment (2026-12-10) it did.
  - `CreateOriginAccessControl`, `CreateCachePolicy` and `CreateResponseHeadersPolicy` are allowed on `"*"` (AWS
    offers no resource type or condition keys for them), so extra free, unattached policies could be created.
  - Read (Get/List/Describe) on all distributions, CloudFront policies and us-east-1 certificates in the account.
  - The window ends when the owner pins the policies (section 6, step 5); the pinned policies are unchanged by
    this design. Re-bootstrapping is needed only if a pinned resource is replaced (new IDs), e.g. after a
    decommission and re-create.
- In steady state, CloudFront and ACM create APIs (which cannot be scoped to resource ARNs) are not granted to CI;
  replacing the distribution or certificate needs a new bootstrap grant (or, as a documented fallback, a local
  administrator apply).
- The plan digest is a change-set digest (prior and proposed values of every changed resource), not a
  byte-identical plan; unchanged resources and plan metadata are not covered. If anything in the change set
  changes between the plan and apply jobs the digest differs and the apply fails closed. Re-run the workflow.
- Post-deployment review residual risks (accepted; details in that section): mixed-version window of a few
  minutes without content-hashed names; identifiers in public logs; the publisher can overwrite and delete current
  website objects (bounded by versioning and 30-day noncurrent retention; it cannot delete versions or change
  lifecycle); `cloudfront:ListDistributions` read on `"*"`; tag-scoped invalidation relies on only administrator
  and infrastructure identities being able to tag distributions.
- Rollback-history retention and the bucket policy can be changed only by the owner's administrator identity
  (deliberate local apply with `plan_guard.py --admin`); the one-time bootstrap deploy policy can create them for
  a first deployment.
- No WAF and no access logging (I-3 .. I-5); S3 data events are not logged by CloudTrail.
- AWS Budgets alerts are notifications, not spending caps.
- The deploy (infrastructure) role can still change the configuration of its own pinned distribution and policies
  (for example the origin or headers); review of the plan and the required reviewer are the controls for that.
- Publishing trusts whatever is on `master`; branch protection and review on `master` are the control.
- Automatic restore needs a previous revision: a first publish that fails verification is not restored (nothing is
  deleted; fix forward or roll back manually).

## 6. Owner-only configuration

In order (commands in `docs/operations.md`):

Already done: the state bucket (`scripts/bootstrap-state.sh`) and, on 2026-12-09, deletion of the broad inline
policy `wtfa-site-deploy` from `wtfa-site-github-deploy` (H-1 interim; the role now has no permissions).

Render the one-time policies first, outside the repository (never commit rendered files):

```bash
python3 iam/render.py --bootstrap --out ../wtfa-iam-bootstrap --account <ACCOUNT_ID> --zone-id <ZONE_ID> \
  --region us-west-2 \
  --github-sub-prefix "$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)" \
  --validate
python3 iam/simulate.py --rendered ../wtfa-iam-bootstrap --bootstrap
```

1. Apply the rendered `state-bucket-policy.json` to the state bucket; confirm with
   `AWS_ACCOUNT_ID=<ACCOUNT_ID> TF_STATE_BUCKET=<STATE_BUCKET> TF_STATE_REGION=us-west-2 python3 scripts/state_preflight.py`
   (M-3).
2. One-time IAM grant (H-1): create `wtfa-site-github-plan` with `trust-plan.json` and inline policy
   `wtfa-site-plan-bootstrap` (`bootstrap-plan-policy.json`); set the trust policy of `wtfa-site-github-deploy`
   from `trust-deploy.json` and put inline policy `wtfa-site-deploy-bootstrap` (`bootstrap-deploy-policy.json`);
   maximum session 3600 s on both roles.
3. GitHub: create environment `production-plan` (master only) with `AWS_PLAN_ROLE_ARN`; make the shared variables
   available to both environments (repository-level variables); on `production` add a required reviewer and
   disable administrator bypass (M-1).
4. Run the first deployment from CI: Actions, "Manage production website", operation `apply`. Review the plan
   (16 creations), approve the deploy job; it re-plans with digest binding, applies, publishes, smoke-tests and
   printed the pinned steady-state policies in the job summary (done 2026-12-10; that summary step has since been
   removed).
5. Pin the policies: render them from Terraform outputs (`terragrunt --working-dir infra output -json` with admin
   credentials and the Terragrunt environment from `iam/README.md`) with `iam/render.py --terraform-outputs ... --validate`, run
   `iam/simulate.py --rendered <DIR>` (47 cases at the time), then `put-role-policy` `wtfa-site-deploy` and `wtfa-site-plan`
   and `delete-role-policy` `wtfa-site-deploy-bootstrap` and `wtfa-site-plan-bootstrap`. This ends the bootstrap
   window; from then on publishing and infrastructure updates run only in CI.
6. Recommended repository settings (L-6): strict required check, private vulnerability reporting, Actions
   SHA-pinning / allowed actions, approval for all outside contributors' fork runs, Dependabot security updates;
   remove any leftover AWS access-key secrets.
7. Create an AWS Budgets cost alert for the account (alerts only; not a spending cap).
8. Post-deployment review activation (not done; needs approval): steps a-e in the post-deployment review section
   (`production-publish` environment, publisher role and `AWS_PUBLISH_ROLE_ARN`, merge, replace `wtfa-site-deploy`
   in place, verify with `publish` and `plan`).

## 7. Cost impact

No new recurring services. Site bucket versioning and lifecycle add only noncurrent copies of a ~45 KB site
(6 files) for 30 days: negligible. CloudFront's always-free tier (1 TB transfer, 10M HTTP(S) requests per month,
first 1,000 invalidation paths) covers expected traffic; beyond it, $0.0100/10k HTTPS requests (US) and
$0.085/GB (PriceClass_100). ACM certificates and Budgets notifications are free; the Route 53 zone ($0.50/month)
already exists and is shared; alias queries to CloudFront are free. S3 Standard prices (~$0.023/GB-month,
~$0.005/1k PUT, ~$0.0004/1k GET) are typical list values, not verified for this review.

## 8. Production readiness verdict

**In production (2026-12-10).** No Critical findings remain open and every finding is fixed. The first
deployment ran from CI. The bootstrap window is closed: both roles now carry only the pinned policies, and a
`publish` run on them succeeded. Section 6 steps 1-6 are done; the AWS Budget alert (step 7) is open.

The post-deployment review items are fixed in code in this PR (item 7 partly). Items 1 and 2 (separate publisher
role; no lifecycle, bucket policy or content writes for the infrastructure role) become effective only after the
owner activates them (section 6 step 8, steps a-e); until then production keeps running on the current pinned
policies. Section 5 and the post-deployment review list the accepted residual risks.

## 9. Scanning coverage review (2026-12-12)

Focused on continuous vulnerability detection for the deployment supply chain. Details, coverage matrix and
procedures: [security-scanning.md](security-scanning.md).

| ID | Finding | Resolution |
|---|---|---|
| S-1 | No vulnerability monitoring for the tools Dependabot cannot see (`install-tools.sh`, `terraform_version`, the TFLint ruleset), several of which run with AWS credentials. `trivy config` is a misconfiguration scan, not a CVE scan | Fixed: `security/components.json` inventory (kept exact by required CI) and the weekly `security.yml` check of every pinned version against OSV |
| S-2 | Off-the-shelf checks give wrong answers here: OSV does not match versions for GitHub Actions (the compromised `tj-actions/changed-files` 45.0.7 returns nothing); open-ended GHSA branch ranges flag every later version; binary module scans see Terraform and the provider as `(devel)` and Terragrunt as 0.0.0 | Fixed: ranges evaluated locally, advisory bounds honoured, components queried by their real pinned version; regression tests use the real records |
| S-3 | Deployments relied on branch protection alone to ensure the deployed commit had passed validation | Fixed: `require_ci_passed.py` in a separate `verify` job without OIDC permission or environment; `plan` needs it. Guarantees and limits: security-scanning.md |
| S-4 | `publish.py` did not scan the bytes it uploads; images were not checked at all; account IDs, ARNs, e-mail addresses and profile paths were not detected | Fixed: `content_scan.py` in CI and in `publish.py` before any AWS call; image metadata refused; every image recorded by hash with who reviewed it (`agent` or `owner`) |
| S-5 | No code scanning | Fixed: CodeQL for Python, JavaScript and Actions |
| S-6 | `.gitleaksignore` pointed at a commit no longer in the repository's history | Removed; the weekly job now fails on stale or expired scanner exceptions |
| S-7 | Dependabot ran monthly | Weekly, with a 7-day cooldown for version updates (security updates are not delayed) |
| S-8 | Terraform 1.15.5 is pinned; 1.17.3 is released | Open: update in its own PR, proven by a production `plan` run (it runs with AWS credentials) |
| S-9 | `hashicorp/setup-terraform` pins Terraform by version, not by a hash this repository records | Accepted residual risk; see security-scanning.md limitations |
| S-10 | Live IAM compared with the templates (read-only) | Verified: the three roles and the state bucket policy are identical to freshly rendered templates; Access Analyzer results as in I-7; 70 simulation cases pass; only these three roles trust the GitHub OIDC provider |
| S-11 | Scheduled drift detection with the plan role | Not added, by choice (justification in security-scanning.md); the weekly live check is credential-free |

Incremental review of this change (head d102470), resolved in the same pull request:

| ID | Finding | Resolution |
|---|---|---|
| R-1 | The validation gate ran inside the plan job, which could already request OIDC tokens | Moved to its own `verify` job (`contents` and `actions` read only, no environment); a test pins the job layout. The guarantee is stated precisely, including what it does not cover |
| R-2 | The OSV matcher ignored GIT ranges and `limit` events and treated what it could not evaluate as clean; embedded pseudo-versions were skipped | The matcher follows the OSV schema (including `limit`), unites its result with OSV's own matching, and reports anything it cannot evaluate as UNKNOWN, which fails; malformed or endless responses fail closed. Embedded modules are now checked by govulncheck, which handles pseudo-versions |
| R-3 | Inventory completeness: action SHAs not checked against their tags; SHA-pinned actions without a version comment, new providers and other downloads could go unnoticed | Weekly and on PRs, each action SHA must equal its upstream tag's commit. The inventory requires version comments, finds every provider and TFLint plugin, refuses unknown install-tools downloads, and requires review of any other command that downloads or runs code. A real bug found by the new tests: the `uses:` pattern skipped every second step, which was fixed and is now covered |
| R-4 | Embedded advisories were counts only | govulncheck binary mode: advisory IDs, GitHub severity, fixed version, evidence level (symbol vs module), with AWS-credentialed tools named; warnings, not failures. Results in security-scanning.md |
| R-5 | The live check compared the site with its own manifest | `--from-repository`: the live revision must be a commit on master and every file must match that commit's `site/` |
| R-6 | Image reviews did not say who reviewed | `reviewed_by` (`agent` or `owner`) is required; the 13 current images are agent reviews and the checks list them as not owner-approved |
| R-7 | The read-only IAM checks of S-10 used the account root user's access keys | No further AWS operation with root credentials. The local AWS tools refuse the root user. Migration to temporary non-root credentials and revocation of the root key: operations.md, done by the owner |
