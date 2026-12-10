# Security review: production readiness of wtfa.bermanoc.net

| | |
|---|---|
| Reviewed commit | `d3b4a88b710d0f36a5344974db8e2cb1377af5bb3286bcae1ef369ab01a28dad` (`master` at review start; this repository uses SHA-256 object IDs) |
| Review date | 2026-12-09 |
| Remediation | branch `security/production-hardening` (this PR) |
| Scope | this repository and the AWS/GitHub resources it manages or depends on |

Real account, zone, distribution and certificate IDs are replaced with placeholders (`<ACCOUNT_ID>`, `<ZONE_ID>`, ...).
"Before" evidence cites `file:line` in the reviewed commit. To see it:

```bash
C=d3b4a88b710d0f36a5344974db8e2cb1377af5bb3286bcae1ef369ab01a28dad
git show "$C:.github/workflows/deploy.yml" | cat -n
```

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
  bootstrap policies with `--bootstrap`).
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
| Pipeline identity | OIDC only (no access keys); separate plan role (read-only) and deploy role; settings fail closed before credentials | `deploy.yml`, `scripts/check_deploy_settings.py` |
| Reviewed change set | Plan job computes a digest; deploy job re-plans and refuses any different or empty digest | `scripts/plan_guard.py`, `deploy.yml` |
| Plan allowlist | Only the 16 known resources; rejects delete/replace/forget/import/moved, modules, errored plans, wrong account/zone/hostname/bucket/alias | `scripts/plan_guard.py` |
| State | Preflight fails closed unless owner, region, versioning, SSE, all PAB flags, `BucketOwnerEnforced`, TLS-only and `DenyStateDeletion` statements, and no public Allow | `scripts/state_preflight.py` |
| State bootstrap | Expected-account guard; only 404 means "free"; partial-failure handler; adds `DenyStateDeletion` | `scripts/bootstrap-state.sh` |
| Publishing | Manifest built before AWS calls; target verification; SHA-256 checksummed uploads, `index.html` last; smoke test of every file, revision, headers, 404, redirect; prune only after success | `scripts/publish.py`, `scripts/smoke_test.py`, `scripts/site_manifest.py` |
| Supply chain | Actions pinned by SHA; tools pinned and checksum-verified; `-lockfile=readonly`; Dependabot for Actions and Terraform | `scripts/ci/install-tools.sh`, workflows, `.github/dependabot.yml` |
| CI | Credential-free; gitleaks full history; unit tests; shellcheck; actionlint; terraform fmt/validate/test; tflint; trivy | `.github/workflows/ci.yml` |
| IAM templates | Plan/deploy policies pinned to exact ARNs; deploy policy explicitly denies destroy/escalation actions (`NeverDestroyOrEscalate`); Route 53 record-scoped conditions | `iam/*.tmpl`, verified by `iam/simulate.py` (47/47) |
| IAM lifecycle: bootstrap, then pin | First deployment runs in CI under one-time bootstrap policies that need no resource IDs: read-only plan policy; deploy policy may create only a distribution tagged `Project=wtfa-site`, an ACM certificate for exactly `wtfa.bermanoc.net` (DNS, RSA_2048, tagged), the site bucket (Deny with `NotResource` for bucket create/guardrail changes elsewhere), and the site's records; explicit Deny of every CloudFront `Update*`/`Delete*`/`UntagResource`, ACM delete/export/untag/`UpdateCertificateOptions`, bucket/version deletion, ACLs, `iam:*`, `organizations:*`, `sts:AssumeRole` (`NeverModifyDestroyOrEscalate`). After `apply` the deploy job renders the pinned policies into the job summary (applies nothing); the owner then replaces the bootstrap policies with them | `iam/bootstrap-*-policy.json.tmpl`, `iam/render.py --bootstrap`, `deploy.yml` ("Show steady-state IAM policies pinned to these resources"), verified by `iam/simulate.py --bootstrap` (49/49) and Access Analyzer (no findings on the bootstrap permission policies) |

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
     digest binding; after publishing it renders the pinned policies into the job summary (applies nothing).
  3. Pin: the owner puts `wtfa-site-plan` / `wtfa-site-deploy` (rendered from Terraform outputs) on the roles and
     deletes the two bootstrap policies. The bootstrap window, and its residual risk (section 5), ends here.
- **Regression tests:** `iam/simulate.py`, 47 cases, 0 unexpected decisions (run against rendered policies);
  `iam/simulate.py --bootstrap`, 49 cases, 0 unexpected decisions (run against the real account);
  `tests/test_repository.py`: `test_no_wildcard_allows`, `test_deploy_policy_denies_destruction_and_escalation`,
  `test_plan_policy_is_read_only_except_the_lock`, `test_trust_policy_is_exact_repository_environment`,
  `test_bootstrap_wildcards_are_create_only_and_conditioned`, `test_bootstrap_never_modifies_existing_cloudfront_or_acm`,
  `test_bootstrap_certificate_request_is_limited_to_the_site`, `test_bootstrap_plan_policy_is_read_only`.
- **Status:** Fixed in PR, owner must apply. **Live exposure removed:** the broad inline policy `wtfa-site-deploy`
  was deleted from `wtfa-site-github-deploy` on 2026-12-09; the role currently has no permissions. Remaining
  owner steps: the one-time bootstrap grant, then pinning after the first CI deployment (section 6).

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
  before every credentialed `terraform init`; `bootstrap-state.sh` now adds `DenyStateDeletion`;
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
- **Status:** Fixed in PR.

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
| L-2 | `terraform init` without `-lockfile=readonly` (`ci.yml:32`, `deploy.yml:88`): providers outside the committed lock could be selected | `-lockfile=readonly` in CI and both deploy jobs | `test_repository.py`: `test_terraform_init_uses_readonly_lockfile` | Fixed in PR |
| L-3 | CI (`ci.yml:17-33`) had no secret scanning, IaC/workflow/shell linting or negative-path tests | gitleaks (full history), tflint, trivy, actionlint, shellcheck, `terraform test`, unit tests; tools pinned and checksum-verified | CI job `validate`; `test_repository.py`: `test_ci_is_credential_free`, `test_ci_tools_are_checksum_pinned`, `test_actions_are_pinned_to_full_commit_shas`, `test_trivy_exceptions_are_justified_and_expire` | Fixed in PR |
| L-4 | Elevated `irm ... \| iex` shown as the main install path; verified install less prominent (`site/index.html:27`) | Install section now leads with "Recommended": download the release ZIP, check its SHA-256 and build provenance (buttons: ZIP, checksum, provenance guide); the one-liner is labelled "Quick install", with a warning that it runs PowerShell as administrator and checks the ZIP's SHA-256 but not the bootstrapper's own provenance | n/a (content; `check-site.py` still validates the page) | Fixed in PR |
| L-5 | `bootstrap-state.sh`: no expected-account guard (`:5`); any `head-bucket` failure incl. 403 treated as absent (`:12-15`); partial failure left a half-protected bucket silently (`:22-27`) | Requires `AWS_ACCOUNT_ID` and compares the caller; only 404 proceeds; `trap ... ERR` reports the failed step and recovery; runs `state_preflight.py` at the end | `test_bootstrap.py`: `test_requires_expected_account`, `test_refuses_wrong_account`, `test_refuses_existing_bucket`, `test_refuses_bucket_owned_elsewhere`, `test_refuses_us_east_1`; shellcheck | Fixed in PR |
| L-6 | Live repository settings: ruleset not strict; `production` without reviewers, admins can bypass; private vulnerability reporting disabled; Actions allow all actions without SHA-pinning enforcement; fork approval only for first-time contributors; Dependabot security updates disabled | `SECURITY.md`; steps in `docs/operations.md` | n/a | Owner action |

### Informational

| ID | Observation | Disposition |
|---|---|---|
| I-1 | The default `*.cloudfront.net` hostname also serves the site | Accepted: same content and headers; `<link rel="canonical">` points to `https://wtfa.bermanoc.net/`; blocking it would need a CloudFront Function (cost, complexity) |
| I-2 | Account ID and resource names appear in workflow logs and plan output (public repository) | Accepted: identifiers, not secrets; plans are never uploaded as artifacts; sensitive values are not printed by the plan guard |
| I-3 | Trivy AWS-0010: no CloudFront access logging | Accepted until 2027-12-31 (`.trivyignore.yaml`): no-analytics promise, visitor IPs, cost; enable temporarily during incidents |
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
| Python unit and negative-path tests | `python -m unittest discover -s tests` | 119 tests, OK (Python 3.13, Git Bash on Windows); final result in the PR's CI |
| Terraform guard tests (mock providers) | `terraform -chdir=infra test` | 7 runs |
| IAM simulation, steady state (rendered policies, read-only API) | `python3 iam/simulate.py --rendered <DIR>` | 47 cases, 0 unexpected decisions |
| IAM simulation, bootstrap (rendered policies, read-only API) | `python3 iam/simulate.py --rendered <BOOTSTRAP_DIR> --bootstrap` | 49 cases, 0 unexpected decisions |
| Static checks | CI job `validate` | see the PR's CI results |

## 5. Remaining risks and limitations

- **Bootstrap window** (from the one-time grant until the policies are pinned; accepted by the owner, 2026-12-09):
  - `cloudfront:TagResource` is allowed on `distribution/*` with request tag `Project=wtfa-site` (CloudFront's
    create-with-tags needs it and the new distribution's ID is unknown), and `CreateInvalidation` is allowed on
    distributions tagged `Project=wtfa-site`. A compromised, approved deploy job could therefore tag an unrelated
    distribution and invalidate its cache: cache flush and invalidation cost only. It cannot update, untag or
    delete any distribution (explicit Deny).
  - `CreateOriginAccessControl`, `CreateCachePolicy` and `CreateResponseHeadersPolicy` are allowed on `"*"` (AWS
    offers no resource type or condition keys for them), so extra free, unattached policies could be created.
  - Read (Get/List/Describe) on all distributions, CloudFront policies and us-east-1 certificates in the account.
  - The window ends when the owner pins the policies (section 6, step 5); the pinned policies are unchanged by
    this design. Re-bootstrapping is needed only if a pinned resource is replaced (new IDs), e.g. after a
    decommission and re-create.
- In steady state, CloudFront and ACM create APIs (which cannot be scoped to resource ARNs) are not granted to CI;
  replacing the distribution or certificate needs a new bootstrap grant (or, as a documented fallback, a local
  administrator apply).
- The plan digest covers the planned change set; if computed attributes change between the plan and deploy jobs the
  digest differs and the deploy fails closed. Re-run the workflow.
- No WAF and no access logging (I-3 .. I-5); S3 data events are not logged by CloudTrail.
- AWS Budgets alerts are notifications, not spending caps.
- The deploy role can still change the configuration of its own pinned distribution and policies (for example the
  origin or headers); review of the plan and the required reviewer are the controls for that.
- Publishing trusts whatever is on `master`; branch protection and review on `master` are the control.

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
   prints the pinned steady-state policies in the job summary.
5. Pin the policies: render them from Terraform outputs (`terraform -chdir=infra output -json` with admin
   credentials, or copy them from the job summary) with `iam/render.py --terraform-outputs ... --validate`, run
   `iam/simulate.py --rendered <DIR>` (47 cases), then `put-role-policy` `wtfa-site-deploy` and `wtfa-site-plan`
   and `delete-role-policy` `wtfa-site-deploy-bootstrap` and `wtfa-site-plan-bootstrap`. This ends the bootstrap
   window; from then on publishing and infrastructure updates run only in CI.
6. Recommended repository settings (L-6): strict required check, private vulnerability reporting, Actions
   SHA-pinning / allowed actions, approval for all outside contributors' fork runs, Dependabot security updates;
   remove any leftover AWS access-key secrets.
7. Create an AWS Budgets cost alert for the account (alerts only; not a spending cap).

## 7. Cost impact

No new recurring services. Site bucket versioning and lifecycle add only noncurrent copies of a ~45 KB site
(6 files) for 30 days: negligible. CloudFront's always-free tier (1 TB transfer, 10M HTTP(S) requests per month,
first 1,000 invalidation paths) covers expected traffic; beyond it, $0.0100/10k HTTPS requests (US) and
$0.085/GB (PriceClass_100). ACM certificates and Budgets notifications are free; the Route 53 zone ($0.50/month)
already exists and is shared; alias queries to CloudFront are free. S3 Standard prices (~$0.023/GB-month,
~$0.005/1k PUT, ~$0.0004/1k GET) are typical list values, not verified for this review.

## 8. Production readiness verdict

**Ready for a CI first deployment after section 6, steps 1-3.** No Critical findings remain open, every
code-level finding is fixed in this PR, and the live H-1 exposure was removed on 2026-12-09 (the deploy role has
no permissions). Until steps 1-3 are done the workflows deliberately fail closed.

No local administrative deployment is needed: once the owner has applied the state bucket policy, made the
one-time bootstrap IAM grant and configured the GitHub environments (including a required reviewer on
`production`), the first deployment runs from CI (step 4). The owner then pins the policies (step 5), which ends
the bootstrap window described in section 5; steps 6-7 are recommended hardening.
