# WTFA website infrastructure

Static landing page and infrastructure for **https://wtfa.bermanoc.net**, the website of
**WTFA / Windows Telemetry & Failure Analysis**, published from
[`Berman510/wintelefluxana`](https://github.com/Berman510/wintelefluxana). This repository hosts the public
website only: a private S3 bucket behind CloudFront, deployed with Terraform from a manual GitHub Actions
workflow. It does not install, host or receive telemetry from the monitoring application.

> **Status**
>
> Implemented and verified: CI checks below pass; `terraform test` guard tests (mock providers); IAM
> policies simulated with `iam/simulate.py` (47 steady-state and 49 bootstrap cases, 0 unexpected
> decisions) and checked with IAM Access Analyzer; a credentialed `terraform plan` succeeded before hardening.
>
> **Deployed 2026-12-10** from CI (`apply`), then pinned; a `publish` run on the pinned policies succeeded.
> Lifecycle (for re-creating the stack), all deployments from CI:
>
> 1. One-time IAM grant (owner/admin): render the bootstrap policies with
>    `iam/render.py --bootstrap`, simulate them, apply the state bucket policy, create the plan role and put
>    the bootstrap policies on both roles; configure the GitHub environments and variables.
> 2. First deployment from CI: **Manage production website**, operation `apply`. The job summary shows the
>    steady-state policies pinned to the created resources.
> 3. Pin (one-time, owner/admin): replace the bootstrap policies with the pinned policies. From then on
>    publishing and infrastructure updates run only from CI.
>
> See [docs/operations.md](docs/operations.md) and [iam/README.md](iam/README.md).

| Document | Use it for |
| --- | --- |
| [docs/operations.md](docs/operations.md) | Setup, first deployment, publishing, rollback, incidents, cost |
| **[docs/decommission.md](docs/decommission.md)** | **Kill switch: take the site offline, remove everything, verify nothing is left** |
| [docs/security-review.md](docs/security-review.md) | Threat model, findings, accepted risks |
| [iam/README.md](iam/README.md) | Plan and deploy roles, trust policies, rendering and simulation |
| [SECURITY.md](SECURITY.md) | Reporting vulnerabilities |

## Architecture

```mermaid
flowchart LR
  Browser -->|HTTPS| CF[CloudFront]
  DNS["Route 53 A/AAAA alias<br/>(existing bermanoc.net zone)"] --> CF
  ACM["ACM certificate<br/>us-east-1, DNS validated"] --> CF
  CF -->|"OAC, SigV4"| S3["Private S3 site bucket<br/>versioned, 30-day noncurrent"]
  subgraph GHA[GitHub Actions: Manage production website]
    Plan["plan job<br/>env production-plan<br/>read-only role"] -->|reviewed digest| Deploy["deploy job<br/>env production<br/>deploy role"]
  end
  Plan -->|plan + lock| State["Separate state bucket<br/>wtfa-tfstate-&lt;ACCOUNT_ID&gt;-us-west-2"]
  Deploy -->|apply| CF
  Deploy -->|publish site/| S3
  Deploy --> State
```

- Site bucket `wtfa-site-<ACCOUNT_ID>-us-west-2`: all public access blocked, `BucketOwnerEnforced`, SSE-S3,
  bucket policy allows only this distribution. Versioning keeps replaced objects 30 days for rollback.
- CloudFront: PriceClass_100, redirect HTTP to HTTPS, TLSv1.2_2021, security response headers, custom 404.
- DNS: A/AAAA aliases and the ACM validation CNAME in the **existing** public `bermanoc.net` zone, looked up by
  ID. The zone itself is never created or changed; records use `allow_overwrite = false`.
- State: `wtfa-tfstate-<ACCOUNT_ID>-us-west-2`, key `wtfa-site/production.tfstate`, native S3 lockfile.
  Created once by `scripts/bootstrap-state.sh`, outside Terraform.
- Guards: `allowed_account_ids` on both providers; `prevent_destroy` on the site bucket, distribution and
  validation record (removal is a deliberate local code change, see docs/decommission.md).

## Deploy workflow (`.github/workflows/deploy.yml`)

Manual `workflow_dispatch` on `master` only, AWS access via GitHub OIDC only (no access keys). Role trust policies match GitHub's *immutable* subject (`repo:OWNER@OWNER_ID/REPO@REPO_ID:environment:ENV`); the plain `repo:OWNER/REPO` form is rejected for this repository. See [iam/README.md](iam/README.md).

| Operation | Effect |
| --- | --- |
| `plan` | Plan job only: settings check, state bucket preflight, `terraform init -lockfile=readonly`, plan printed to the log (never uploaded), `plan_guard.py` |
| `publish` | Plan job, then deploy job: re-plan must match the reviewed digest and contain no infrastructure changes; `publish.py` uploads `site/`, invalidates and smoke-tests |
| `apply` | Plan job, then deploy job: re-plan must match the reviewed digest; `terraform apply` of that re-plan, then `publish.py`; also used for the first deployment, and renders the pinned IAM policies into the job summary (applies nothing to IAM) |

There is **no destroy operation**. The plan guard rejects deletes, replacements, imports, moves, forgets,
resources outside its allowlist, and changes that break production invariants (Terraform variables, DNS
zone/name/type, bucket name, aliases, certificate name). The deploy job fails closed if its plan digest differs
from the reviewed one. Add a required reviewer to the `production` environment (owner configuration, not set
today). `publish.py` deletes objects that are in neither the current nor the previous manifest, and only after
the smoke test passes; on failure it deletes nothing and names the previous revision to roll back to.

## CI (`.github/workflows/ci.yml`, required check `validate`)

Credential-free (no AWS, no secrets, no `id-token`), safe for fork PRs. Tools are pinned and SHA-256 verified
by `scripts/ci/install-tools.sh`.

- gitleaks over full history
- `scripts/check-site.py` (static site checks)
- `python -m unittest discover -s tests` (plan guard, publish, smoke test, preflight, settings)
- shellcheck, `node --check site/assets/site.js`, actionlint
- `terraform fmt -check`, `init -backend=false -lockfile=readonly`, `validate`, `test`
- tflint with the AWS ruleset
- `trivy config` with four justified, expiring exceptions in `.trivyignore.yaml`

## Local development

```bash
# Preview at http://localhost:8000
python -m http.server 8000 --directory site

# Same checks as CI (no AWS credentials needed)
python scripts/check-site.py
python -m unittest discover -s tests
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra init -backend=false -lockfile=readonly
terraform -chdir=infra validate
terraform -chdir=infra test
```

Edit `site/index.html`, `site/404.html` and `site/assets/`. Only `site/` is uploaded; `publish.py` accepts a
fixed set of file extensions, no hidden files or symlinks, and at most 5 MB per file.

## Changing the domain

Update all of these in one PR:

- `infra/variables.tf`: `domain_name` and `hosted_zone_name` defaults
- `scripts/wtfa_common.py`: `HOSTNAME`, `ZONE_NAME`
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
   `scripts/plan_guard.py` (`ALLOWED_MANAGED`) in the same PR. CI enforces both: `tests/test_repository.py`
   fails if a Terraform resource type in `infra/*.tf` is missing from docs/decommission.md, or if the managed
   resource addresses differ from `ALLOWED_MANAGED`.
2. **Terraform and provider updates**: change versions deliberately in `infra/versions.tf`, then refresh the
   lock file for all platforms and commit it (CI and deploy use `-lockfile=readonly`):

   ```bash
   terraform -chdir=infra providers lock \
     -platform=linux_amd64 -platform=windows_amd64 -platform=darwin_arm64
   git add infra/.terraform.lock.hcl
   ```

3. **CI tool versions** in `scripts/ci/install-tools.sh` are pinned with SHA-256 checksums and are not covered
   by Dependabot. Review them monthly and update version and checksum together.
4. **Never commit** state, plan files, rendered IAM policies or `*.tfvars` (render IAM output outside the repo).

## Repo map

```
.github/
  dependabot.yml             dependency update proposals (Actions, Terraform)
  workflows/ci.yml           credential-free validation (required check "validate")
  workflows/deploy.yml       manual plan | publish | apply
.trivyignore.yaml            justified, expiring Trivy exceptions
iam/
  trust-policy.json.tmpl     OIDC trust (immutable sub, per environment)
  plan-policy.json.tmpl      read-only plan role
  deploy-policy.json.tmpl    deploy role, pinned to resource ARNs
  bootstrap-plan-policy.json.tmpl    one-time plan role policy for the first deployment
  bootstrap-deploy-policy.json.tmpl  one-time deploy role policy for the first deployment
  state-bucket-policy.json.tmpl  TLS-only + DenyStateDeletion
  render.py                  render templates (--bootstrap, or from terraform outputs)
  simulate.py                IAM policy simulation cases (--bootstrap for bootstrap policies)
infra/
  versions.tf  main.tf  variables.tf  outputs.tf
  .terraform.lock.hcl        committed provider lock
  .tflint.hcl                tflint config (AWS ruleset)
  terraform.tfvars.example
  tests/guards.tftest.hcl    terraform test with mock providers
scripts/
  bootstrap-state.sh         create the state bucket once
  check-site.py              static site validation
  check_deploy_settings.py   workflow settings check
  state_preflight.py         state bucket checks (fails closed)
  plan_guard.py              plan allowlist and digest
  publish.py                 verify, upload, invalidate, smoke test, prune
  site_manifest.py           manifest of site/
  smoke_test.py              live content, revision and header checks
  inventory-aws.sh / inventory_aws.py  read-only AWS inventory
  wtfa_common.py             shared constants (HOSTNAME, ZONE_NAME)
  ci/install-tools.sh        pinned, checksum-verified CI tools
site/
  index.html  404.html  robots.txt  sitemap.xml
  assets/                    logo.svg, site.css, site.js
tests/                       unit and negative-path tests
```
