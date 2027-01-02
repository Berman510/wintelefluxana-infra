# WTFA website infrastructure

Static landing page and infrastructure for **https://wtfa.bermanoc.net**, the website of
**WTFA / Windows Telemetry & Failure Analysis**, published from
[`Berman510/wintelefluxana`](https://github.com/Berman510/wintelefluxana). This repository hosts the public
website only: a private S3 bucket behind CloudFront, deployed with Terraform through Terragrunt from a manual
GitHub Actions workflow that uses three separate OIDC identities (plan, infrastructure, publisher). It does not install, host or receive telemetry from the monitoring application.

> **Status**
>
> Implemented and verified: CI checks below pass; `terraform test` guard tests (mock providers); IAM
> policies simulated with `iam/simulate.py` (47 steady-state and 49 bootstrap cases, 0 unexpected
> decisions) and checked with IAM Access Analyzer; a credentialed `terraform plan` succeeded before hardening.
>
> **Deployed 2026-12-10** from CI (`apply`), then pinned; a `publish` run on the pinned policies succeeded.
>
> **Pending owner activation (this branch):** the separate publisher identity (`wtfa-site-github-publish`,
> environment `production-publish`, variable `AWS_PUBLISH_ROLE_ARN`) and the updated pinned infrastructure
> policy are not yet created or applied in AWS. Until then the `publish` job fails closed. Order: create the
> environment, role and variable; merge; replace the infrastructure role policy; run `publish`, then `plan`.
> See [iam/README.md](iam/README.md). Code-level checks: 147 unit tests, 7 `terraform test` tests, IAM
> simulation 70 pinned and 68 bootstrap cases (0 unexpected), no Access Analyzer findings.
>
> Lifecycle (for re-creating the stack), all deployments from CI:
>
> 1. One-time IAM grant (owner/admin): render the bootstrap policies with
>    `iam/render.py --bootstrap`, simulate them, apply the state bucket policy, create the plan,
>    infrastructure and publisher roles, put the bootstrap policies on the plan and infrastructure roles and
>    the publisher policy (no resource IDs, unchanged after deployment) on the publisher role; configure the
>    GitHub environments and variables.
> 2. First deployment from CI: **Manage production website**, operation `apply`.
> 3. Pin (one-time, owner/admin): render the pinned policies **locally** from `terragrunt output -json`
>    (run in `infra/`, see [Running Terragrunt locally](#running-terragrunt-locally); they are not printed to the public job summary) and replace the bootstrap policies. From then on
>    publishing and infrastructure updates run only from CI.
>
> See [docs/operations.md](docs/operations.md) and [iam/README.md](iam/README.md).

| Document | Use it for |
| --- | --- |
| [docs/operations.md](docs/operations.md) | Setup, first deployment, publishing, rollback, incidents, cost |
| **[docs/decommission.md](docs/decommission.md)** | **Kill switch: take the site offline, remove everything, verify nothing is left** |
| [docs/security-review.md](docs/security-review.md) | Threat model, findings, accepted risks |
| [docs/security-scanning.md](docs/security-scanning.md) | What is scanned, when and with what data; pinned components and updates; exceptions; owner settings |
| [docs/website-content.md](docs/website-content.md) | Rules for site content, which application files each page depends on, release checklist |
| [docs/website-acceptance-test.md](docs/website-acceptance-test.md) | Manual clean-install test of the Get started walkthrough |
| [docs/website-statistics.md](docs/website-statistics.md) | Aggregate website statistics: what exists, the daily totals workflow, privacy limits, IAM, costs, owner steps |
| [docs/roadmap.md](docs/roadmap.md) | Website and infrastructure roadmap (the application has its own) |
| [iam/README.md](iam/README.md) | Plan, infrastructure and publisher roles, trust policies, rendering and simulation |
| [SECURITY.md](SECURITY.md) | Reporting vulnerabilities |

## Architecture

```mermaid
flowchart LR
  Browser -->|HTTPS| CF[CloudFront]
  Fn["CloudFront function<br/>ltfa.bermanoc.net → website"] --> CF
  DNS["Route 53 A/AAAA alias<br/>wtfa and ltfa (existing bermanoc.net zone)"] --> CF
  ACM["ACM certificate<br/>us-east-1, DNS validated"] --> CF
  CF -->|"OAC, SigV4"| S3["Private S3 site bucket<br/>versioned, 30-day noncurrent"]
  subgraph GHA[GitHub Actions: Manage production website]
    Plan["plan job<br/>env production-plan<br/>read-only role"] -->|reviewed digest| Apply["apply job (apply only)<br/>env production, reviewer<br/>infrastructure role"]
    Plan -->|no pending changes| Publish["publish job<br/>env production-publish<br/>publisher role"]
    Apply --> Publish
  end
  Plan -->|plan + lock| State["Separate state bucket<br/>wtfa-tfstate-&lt;ACCOUNT_ID&gt;-us-west-2"]
  Apply -->|apply| CF
  Apply --> State
  Publish -->|"site/ objects, restore"| S3
  Publish -->|invalidate| CF
```

The publisher role has no Terraform state, DNS, ACM or IAM access; the infrastructure role cannot write
website objects or invalidate. Neither CI role can change the lifecycle, bucket policy or versioning of the
site bucket, or delete object versions: those are owner/admin operations (the one-time bootstrap policy may
create them on first deployment).

- Site bucket `wtfa-site-<ACCOUNT_ID>-us-west-2`: all public access blocked, `BucketOwnerEnforced`, SSE-S3,
  bucket policy allows only this distribution. Versioning keeps replaced objects 30 days for rollback.
- `ltfa.bermanoc.net`: a second name on the same certificate and distribution. A viewer-request function
  redirects it to the website and passes every other request through
  ([operations](docs/operations.md#the-second-name-ltfabermanocnet)). It is added to the deployed stack by a
  one-time local admin apply, not by CI.
- CloudFront: PriceClass_100, redirect HTTP to HTTPS, TLSv1.2_2021, security response headers, custom 404.
- DNS: A/AAAA aliases and the ACM validation CNAME for both names in the **existing** public `bermanoc.net` zone, looked up by
  ID. The zone itself is never created or changed; records use `allow_overwrite = false`.
- State: `wtfa-tfstate-<ACCOUNT_ID>-us-west-2`, key `wtfa-site/production.tfstate`, native S3 lockfile.
  Created once by `scripts/bootstrap-state.sh`, outside Terraform.
- Terragrunt: `root.hcl` (repo root) and `infra/terragrunt.hcl` run the module in `infra/` in place (no
  `source`, committed lock file, same state key). There is deliberately no `remote_state` block, so Terragrunt
  never creates or changes the state bucket; the partial `backend "s3"` block stays in `infra/versions.tf` and
  Terragrunt only adds `-backend-config` bucket/region, `-lockfile=readonly` and `-input=false` on `init`, and
  `-lock-timeout=5m` on `plan`/`apply`. Inputs come from `AWS_ACCOUNT_ID`, `AWS_REGION`, `ROUTE53_ZONE_ID`,
  `TF_STATE_BUCKET` and `TF_STATE_REGION`, with no defaults: a missing one stops Terragrunt before Terraform
  runs. `TF_VAR_*` variables are not used.
- Guards: `allowed_account_ids` on both providers; `prevent_destroy` on the site bucket, distribution and
  validation record (removal is a deliberate local code change, see docs/decommission.md).

## Deploy workflow (`.github/workflows/deploy.yml`)

Manual `workflow_dispatch` on `master` only. The plan and apply jobs install the pinned, checksum-verified
Terragrunt v1.2.4 (`scripts/ci/install-tools.sh`) and run `terragrunt init|plan|show|apply` in `infra/` with
raw Terraform output (`TG_TF_FORWARD_STDOUT`); Terragrunt needs no extra AWS permissions. AWS access via GitHub OIDC only (no access keys). Each job
assumes its own role through its own GitHub environment: `production-plan` (`AWS_PLAN_ROLE_ARN`),
`production` (`AWS_ROLE_ARN`) and `production-publish` (`AWS_PUBLISH_ROLE_ARN`). Role trust policies match GitHub's *immutable* subject (`repo:OWNER@OWNER_ID/REPO@REPO_ID:environment:ENV`); the plain `repo:OWNER/REPO` form is rejected for this repository. See [iam/README.md](iam/README.md).

| Operation | Effect |
| --- | --- |
| `plan` | Plan job only: settings check, state bucket preflight, `terragrunt init` (adds `-lockfile=readonly` and the backend settings), plan printed to the log (never uploaded), `plan_guard.py` |
| `publish` | Plan job (must show no pending infrastructure changes), then publish job: `publish.py` uploads `site/`, invalidates and smoke-tests, restoring the previous revision on failure |
| `apply` | Plan job, then apply job (required reviewer): re-plan must match the reviewed digest; `terragrunt apply` of that re-plan; then the publish job. Also used for the first deployment. Nothing is rendered into the job summary; render pinned IAM policies locally |

There is **no destroy operation**. The plan guard rejects deletes, replacements, imports, moves, forgets,
resources outside its allowlist, and changes that break production invariants (Terraform variables, DNS
zone/name/type, bucket name, aliases, certificate name). It also rejects CI *updates* to the bucket policy,
lifecycle, versioning, public access block and ownership controls (administrative changes, local `--admin`
only). The apply job fails closed if its plan digest differs from the reviewed one; the digest covers the
before and after values of every change (a change-set digest, not a byte-identical plan).

`publish.py` does not read Terraform state: it derives the bucket from account and region, finds the single
distribution aliased to the hostname (or `SITE_DISTRIBUTION_ID`) and verifies both before uploading. It
records the current version of every object it overwrites; if the smoke test still fails, it copies those
versions back, removes keys only the failed revision added, invalidates, verifies the previous revision is
live and fails the job (a first publish has nothing to restore). Objects in neither the current nor the
previous manifest are deleted only after a passing smoke test; deletions keep noncurrent versions for 30
days. Asset names are not content-hashed (no build step; short cache TTLs; assets are uploaded before HTML),
so a mixed-version window of a few minutes during a publish is an accepted risk.

## CI (`.github/workflows/ci.yml`, required check `validate`)

Credential-free (no AWS, no secrets, no `id-token`), safe for fork PRs. Tools are pinned and SHA-256 verified
by `scripts/ci/install-tools.sh`.

- gitleaks over full history
- `scripts/check-site.py` (static site checks)
- `python -m unittest discover -s tests` (plan guard, publish and restore, smoke test, state preflight
  including negative paths, settings, repository consistency)
- shellcheck, `node --check site/assets/site.js`, actionlint
- `terraform fmt -check`, `init -backend=false -lockfile=readonly`, `validate`, `test` (plain Terraform, no
  backend)
- `terragrunt hcl fmt --check`; `terragrunt render` must fail when a setting is missing and succeed with
  placeholder values (no AWS access)
- tflint with the AWS ruleset
- `trivy config` with four justified, expiring exceptions in `.trivyignore.yaml`
- `scripts/check_dependencies.py --inventory`: `security/components.json` lists exactly the pinned tools,
  providers and actions, and nothing else downloads or runs outside code without a recorded review
- the published-content scan (`scripts/content_scan.py`, through `check-site.py`): secrets, account IDs,
  private addresses and profile paths in text, image metadata, and a review of every image recorded by hash with who reviewed it

Also: CodeQL (`codeql.yml`, every change and weekly) and the weekly, credential-free `security.yml` (advisories
for every pinned component, secret and IaC scans, exception review, live site checks). See
[docs/security-scanning.md](docs/security-scanning.md).

## Local development

```bash
# Preview at http://localhost:8000
python tools/site-pages/preview.py      # http://127.0.0.1:8000 with the production headers

# Same checks as CI (no AWS credentials needed)
python scripts/check-site.py
python -m unittest discover -s tests
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra init -backend=false -lockfile=readonly
terraform -chdir=infra validate
terraform -chdir=infra test
```

Module development (`fmt`, `validate`, `test`, `providers lock`) uses plain `terraform`: no backend, no AWS.

Edit `site/index.html`, `site/404.html` and `site/assets/`. Only `site/` is uploaded; `publish.py` accepts a
fixed set of file extensions, no hidden files or symlinks, and at most 5 MB per file.

## Running Terragrunt locally

Every operation against the production state (`init`, `plan`, `apply`, `show`, `output`, `state`, `import`,
`force-unlock`, `destroy`) goes through Terragrunt, never plain `terraform` with `-backend-config` or
`TF_VAR_*`. Install Terragrunt **v1.2.4** and verify the binary against the release's `SHA256SUMS` before use
(`root.hcl` requires `>= 1.2.4, < 2.0.0`). Deployments still run only from CI; locally use read-only commands
unless a runbook in [docs/operations.md](docs/operations.md) or [docs/decommission.md](docs/decommission.md)
says otherwise.

```bash
# Set once per shell (replace the placeholders; nothing has a default)
export AWS_ACCOUNT_ID=<ACCOUNT_ID> AWS_REGION=us-west-2 ROUTE53_ZONE_ID=<ZONE_ID>
export TF_STATE_BUCKET=wtfa-tfstate-<ACCOUNT_ID>-us-west-2 TF_STATE_REGION=us-west-2
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true

cd infra
terragrunt init
terragrunt plan -lock=false       # read-only: does not take the state lock
terragrunt output -json           # e.g. for iam/render.py; never commit or paste the output
terragrunt state list
# Equivalent without cd: terragrunt --working-dir infra <command>
```

## Changing the domain

The certificate validation records ignore changes (see `infra/main.tf`), so a changed name also needs them
removed and re-created by hand. Update all of these in one PR:

- `infra/variables.tf`: `domain_name`, `redirect_domain_name` and `hosted_zone_name` defaults
- `scripts/wtfa_common.py`: `HOSTNAME`, `REDIRECT_HOSTNAME`, `ZONE_NAME`
- `infra/terraform.tfvars.example`, `infra/tests/guards.tftest.hcl`
- `site/index.html` (canonical, `og:url`), `site/sitemap.xml`, `site/robots.txt`
- `.github/workflows/deploy.yml`: `environment.url`
- IAM: templates use the `HOSTNAME` placeholder; re-render with `iam/render.py` and re-apply the policies;
  the `iam/simulate.py` cases hard-code the zone name
- `tests/` (fixtures and assertions use the hostname)
- GitHub variable `ROUTE53_ZONE_ID` if the zone changes, and the docs

## Maintenance rules

1. **New AWS resource, bootstrap dependency, IAM identity or recurring cost**: update
   [docs/decommission.md](docs/decommission.md) (inventory and runbook) and the allowlist in
   `scripts/plan_guard.py` (`ALLOWED_MANAGED`) in the same PR. IAM roles, GitHub environments and variables
  are created by the owner outside Terraform, so the runbook must list them by hand. CI enforces both: `tests/test_repository.py`
   fails if a Terraform resource type in `infra/*.tf` is missing from docs/decommission.md, or if the managed
   resource addresses differ from `ALLOWED_MANAGED`.
2. **Terraform and provider updates**: change versions deliberately in `infra/versions.tf`, then refresh the
   lock file for all platforms and commit it (CI and deploy use `-lockfile=readonly`):

   ```bash
   terraform -chdir=infra providers lock \
     -platform=linux_amd64 -platform=windows_amd64 -platform=darwin_arm64
   git add infra/.terraform.lock.hcl
   ```

3. **CI tool versions** in `scripts/ci/install-tools.sh` (including Terragrunt, used by the deploy workflow),
   `terraform_version` and the TFLint ruleset are pinned and not covered by Dependabot. The weekly Security
   workflow reports advisories and newer releases. Update version and checksum together, update
   `security/components.json` (CI checks it), and keep `terragrunt_version_constraint` in `root.hcl` consistent with
   the Terragrunt pin. Steps: [docs/security-scanning.md](docs/security-scanning.md#pinned-components-and-updates).
4. **Never commit** state, plan files, rendered IAM policies or `*.tfvars` (render IAM output outside the repo).

## Repo map

```
.github/
  dependabot.yml             dependency update proposals (Actions, Terraform)
  workflows/ci.yml           credential-free validation (required check "validate")
  workflows/deploy.yml       manual plan | publish | apply (jobs plan, apply, publish)
  workflows/codeql.yml       CodeQL code scanning (Python, JavaScript, Actions)
  workflows/security.yml     weekly credential-free security checks
  workflows/release-version.yml  daily reminder when the site is verified against an older app release
  workflows/site-sync.yml    every 30 min: propose app website content as one pull request (no AWS)
content/
  app-content.lock.json      app release, source commit and archive hash the site is verified against
  app/content.json           app-owned website content (contract: docs/website-content-contract.md)
security/
  components.json            inventory of every pinned tool, provider and action
  vulnerability-exceptions.json  accepted advisories (expiring)
  reviewed-images.json       published images reviewed for private information, by SHA-256
.trivyignore.yaml            justified, expiring Trivy exceptions
root.hcl                     shared Terragrunt settings: backend bucket/region, inputs, locking (from env)
tools/telemetry-demo/         make the public dataset behind /demo.html from a private recording (its README has the rules)
tools/overhead/               measure what WTFA's processes use, and how to test the effect on games
tools/site-sync/site_sync.py  verify the app's website content and render it into marked page regions
iam/
  trust-policy.json.tmpl     OIDC trust (immutable sub, per environment)
  plan-policy.json.tmpl      read-only plan role
  deploy-policy.json.tmpl    infrastructure role, pinned to resource ARNs (no content writes)
  publish-policy.json.tmpl   publisher role: site objects + tagged-distribution invalidation only
  bootstrap-plan-policy.json.tmpl    one-time plan role policy for the first deployment
  bootstrap-deploy-policy.json.tmpl  one-time infrastructure role policy for the first deployment
  state-bucket-policy.json.tmpl  TLS-only + DenyStateDeletion
  render.py                  render templates locally (--bootstrap, or from terraform outputs)
  simulate.py                IAM policy simulation cases (--bootstrap for bootstrap policies)
infra/
  versions.tf  main.tf  variables.tf  outputs.tf
  redirect.js.tftpl          CloudFront function: redirect ltfa.bermanoc.net to the website
  terragrunt.hcl             production unit: includes root.hcl, runs this module in place
  .terraform.lock.hcl        committed provider lock
  .tflint.hcl                tflint config (AWS ruleset)
  terraform.tfvars.example
  tests/guards.tftest.hcl    terraform test with mock providers
scripts/
  bootstrap-state.sh         create the state bucket once
  check-site.py              static site validation
  content_scan.py            final-content scan of everything published (also run by publish.py)
  check_dependencies.py      pinned-component inventory and known-vulnerability check
  check_exceptions.py        scanner exceptions still needed and in date
  require_ci_passed.py       deploy only commits that passed ci.yml on master
  check_release_version.py   version markers match the verified release; compare with the latest
  check_deploy_settings.py   workflow settings check
  state_preflight.py         state bucket checks: deny scopes, foreign principals (fails closed)
  plan_guard.py              plan allowlist, admin-only updates, change-set digest
  publish.py                 verify, upload, invalidate, smoke test, restore on failure, prune
  site_manifest.py           manifest of site/
  smoke_test.py              live hashes, MIME types, headers on every file, revision, 404, redirect
  inventory-aws.sh / inventory_aws.py  read-only AWS inventory
  wtfa_common.py             shared constants (HOSTNAME, ZONE_NAME)
  ci/install-tools.sh        pinned, checksum-verified CI tools (including Terragrunt)
site/
  index.html  404.html  robots.txt  sitemap.xml
  assets/                    logo.svg, site.css, site.js
tests/                       unit and negative-path tests
```
