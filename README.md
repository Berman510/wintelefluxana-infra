# WTFA website

Static landing page and independent infrastructure repository for **https://wtfa.bermanoc.net**. GitHub repository: `Berman510/wintelefluxana-infra`. This repository deploys the public project website only. It does not install, host, or receive PC telemetry from the monitoring application.

The site uses **WTFA / Windows Telemetry & Failure Analysis** as provisional branding, with the previously selected blue-bar/green-status icon recreated as an SVG. All download and documentation links still target `Berman510/wintelefluxana`. No application repo changes are needed. The hero is an explicitly labeled, synthetic dashboard illustration; actual Grafana screenshots are linked in the upstream documentation. No external images, fonts, JavaScript, trackers, build dependencies, or client-side API credentials.

## 1. Preview and edit

```bash
python3 -m http.server 8000 --directory site
```

Open <http://localhost:8000>. Edit `site/index.html`, `site/assets/site.css`, and `site/assets/logo.svg`. The install command copy button uses the Clipboard API on HTTPS or localhost. `site/404.html`, `robots.txt` and `sitemap.xml` are included. Update canonical URLs, sitemap, workflow confirmations and `scripts/publish.sh` together if you change the domain. The footer contribution link can be changed to GitHub Sponsors once your sponsor profile exists; no payment URL has been invented.

## 2. Infrastructure

```mermaid
flowchart LR
  Browser -->|HTTPS| CF[CloudFront]
  DNS[Route 53 A / AAAA] --> CF
  ACM[ACM us-east-1] --> CF
  CF -->|Signed OAC requests| S3[Private S3 website bucket]
  GHA[GitHub Actions] -->|Terraform| CF
  GHA -->|Publish site/| S3
  GHA -->|Remote state and lock| State[Separate private versioned S3 state bucket]
```

- Website bucket in `us-west-2`, name `wtfa-site-ACCOUNT_ID-us-west-2`; no public ACLs, website endpoint, or public S3 bucket policy. CloudFront Origin Access Control (OAC) grants read access scoped to this distribution. Encryption at rest with SSE-S3.
- CloudFront PriceClass_100, HTTP/2 + HTTP/3, IPv6, redirect HTTP to HTTPS, ACM certificate in `us-east-1`, TLS 1.2+ policy, security response headers (including restrictive CSP and HSTS on this hostname only), custom 404 page.
- DNS validation and A/AAAA aliases in your **existing public** `bermanoc.net` Route 53 zone. No hosted zone creation, NS modification, wildcard record, or existing record overwrite is requested. If the name or certificate validation record already exists, inspect/import it rather than enabling overwrite blindly. The hosted zone must be in the same account as the deployment credentials (unless you extend the providers for cross-account DNS).
- Terraform backend uses separate S3 state, server-side encryption, versioning and native `.tflock` locking. State is never a website object or Actions artifact. State bucket intentionally stays after destroy.
- No EC2, load balancer, Lambda, API Gateway, database, container, or NAT gateway. This is intentionally a small static site. AWS usage and requests are still billable; CloudFront cache invalidations, DNS, S3 and data transfer have pricing/limits. Check current [CloudFront pricing](https://aws.amazon.com/cloudfront/pricing/) and [S3 pricing](https://aws.amazon.com/s3/pricing/); set a small AWS Budget before going live. CloudFront standard logging is off by default (no analytics). AWS service operational records may still exist.

## 3. Bootstrap once

Prerequisites: AWS CLI v2 configured locally with a trusted administrative/bootstrap identity, Terraform CLI, Git, Python 3. Git Bash or WSL works on Windows. Commands below are bash. Check the account and hosted zone first:

```bash
aws sts get-caller-identity
aws route53 list-hosted-zones-by-name --dns-name bermanoc.net
# Confirm the public hosted zone is delegated and the wtfa hostname is unused.
export AWS_REGION=us-west-2
./scripts/bootstrap-state.sh
```

The script creates a **new** state bucket only, asks for confirmation, and enables encryption, versioning, public-access blocking, bucket-owner-enforced ownership and a TLS-only policy. It refuses to reuse or modify an existing bucket; if a previous bootstrap partially completed, inspect and repair it manually. If you already have an appropriate dedicated state bucket, skip the script and use that bucket instead after verifying the same protections. Restrict state access to the deploy identity and authorized administrators. Do not set a lifecycle policy that deletes the current state. Keep version history according to your recovery needs.

Initialize locally once to generate the provider dependency lock file and normalize formatting. Terraform CLI 1.15.5 and AWS provider 6.75.0 are selected in the starter; update them deliberately after checking upstream releases and CI. The provider lock file is **not included** because the authoring environment could not install the Terraform provider. Generate and commit it before deploying:

```bash
terraform -chdir=infra fmt -recursive
terraform -chdir=infra init -backend=false
terraform -chdir=infra providers lock -platform=linux_amd64 -platform=windows_amd64 -platform=darwin_arm64
terraform -chdir=infra validate
```

## 4. Create the separate repo and configure Actions

The repository is `https://github.com/Berman510/wintelefluxana-infra` (default branch `master`). Changes go through pull requests; `infra/.terraform.lock.hcl` is committed.

In GitHub: **Settings → Environments → New environment → `production`**. Restrict deployments to the protected `master` branch, configure required reviewers if your plan/repository visibility supports it, and protect `master` with required CI and reviews as appropriate. The management workflow only runs on `master`; environment protection must be configured in GitHub (the YAML does not create it).

Create these environment **variables** (not secrets):

| Variable | Value |
|---|---|
| `AWS_ACCOUNT_ID` | Your 12-digit AWS account ID (required guard) |
| `AWS_REGION` | `us-west-2` (default) |
| `TF_STATE_BUCKET` | Name printed by bootstrap (required) |
| `TF_STATE_REGION` | Region of state bucket, `us-west-2` default |
| `ROUTE53_ZONE_ID` | Optional explicit public hosted zone ID; recommended if duplicate zone names |
| `AWS_ROLE_ARN` | Recommended: dedicated GitHub OIDC role ARN; leave unset for access keys |

### Recommended authentication: GitHub OIDC

Do this once in AWS IAM with your own trusted administrative identity. Create or reuse the OIDC provider `https://token.actions.githubusercontent.com` with audience `sts.amazonaws.com`, then create a dedicated role. Use a trust policy like the following (replace account ID and the repository if different). The environment subject is exact and does not grant access to all repos in the account.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:Berman510@103206092/wintelefluxana-infra@1490854678:environment:production"
      }
    }
  }]
}
```

This repository uses GitHub's immutable OIDC subject format (`repo:OWNER@OWNER_ID/REPO@REPO_ID:...`), so a renamed or re-created repository cannot match the role. Check the exact prefix with `gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub` (`sub_claim_prefix`); a trust policy that uses the plain `repo:OWNER/REPO:...` form fails with "Not authorized to perform sts:AssumeRoleWithWebIdentity".

Use the `production` environment's branch restrictions as well: the environment-based subject does not contain the branch name. [GitHub's AWS OIDC guide](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws). Set `AWS_ROLE_ARN`; no static AWS secrets are necessary.

### Alternatively: access key secrets

Use a **dedicated deployment IAM user**, not your root or everyday administrator credentials. In the `production` environment, add `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` secrets. If using temporary credentials also set `AWS_SESSION_TOKEN` (these expire). Leave `AWS_ROLE_ARN` unset. The workflow checks the AWS account before accessing state or publishing. Rotate/delete keys when no longer needed. Do not add keys to Terraform files, tfvars, or logs.

### IAM scope

Attach a deploy policy to the OIDC role or dedicated IAM user. The bootstrap identity, not the CI identity, creates the state bucket. This starter intentionally does **not** create IAM roles or attach AdministratorAccess. IAM policy authoring depends on your account, zone ID, state bucket and organizational guardrails. Review and narrow these permissions to the following resources; use CloudTrail/IAM Access Analyzer and actual plan/apply failures to refine the exact action set. Some CloudFront list/create APIs and Route 53 zone discovery require `Resource: *`; scope other operations wherever the service permits. Do not blindly grant `iam:*` or access to unrelated buckets.

| Purpose | Scope / operations |
|---|---|
| Identity | STS GetCallerIdentity |
| State | Bucket ListBucket, GetBucketLocation, GetBucketVersioning (also HeadBucket via ListBucket); GetObject and PutObject on `wtfa-site/production.tfstate`; GetObject/PutObject/DeleteObject on `wtfa-site/production.tfstate.tflock`. No state deletion required. |
| Website S3 | Create/delete/list dedicated `wtfa-site-ACCOUNT_ID-REGION` bucket; read/write its ownership, encryption, public access block, tags and bucket policy; GetObject/PutObject/DeleteObject for publishing. Terraform provider may read additional bucket configuration APIs; scope them to this bucket. |
| CloudFront | Create/read/update/delete distribution, cache policy, response headers policy and OAC; tagging; create/read invalidations for this distribution. |
| ACM | Request/describe/list/tag/delete site certificate in us-east-1. |
| Route 53 | List hosted zones when using discovery, get zone, list records, change only wtfa A/AAAA and the matching ACM validation CNAME in the existing public zone, GetChange. Consider record-name and record-type IAM conditions. |

The policy table is a permission design, **not a tested drop-in IAM policy**. Test against a scoped deploy identity before granting broader access. A separate read-only planner identity is an optional later improvement; the manual workflow currently uses the same deploy identity for all three operations.

## 5. Deploy and manage

1. Check `Validate website and infrastructure` on the initial push. This checks local asset links, JavaScript/shell syntax and Terraform init/validate with **no AWS credentials**, including PRs from forks.
2. Actions → **Manage production website** → Run workflow → branch `master` → operation `plan`. Review the Terraform plan and verify it creates only the intended WTFA resources and DNS records. Nothing is applied.
3. Run again with `deploy`. It makes a fresh saved plan, refuses unexpected delete/replace operations, applies that plan, publishes only `site/` with S3 sync, invalidates CloudFront cache and checks HTTPS and CSS. The first run may take a while because ACM validation and CloudFront provisioning are asynchronous AWS operations.
4. Subsequent site edits: push/merge to master, wait for validation, run `deploy`. No code changes trigger automatic AWS deployment by default. To roll back a website change, revert the commit and deploy again. S3 website objects are not versioned; the Git repo is the content history.
5. To remove the website, use `destroy` and enter the exact confirmation `wtfa.bermanoc.net`. The workflow plans destruction, verifies the account and dedicated website bucket, empties its objects and applies the destroy plan. It removes only the resources in this Terraform state, never the parent hosted zone or state bucket. This is destructive and can leave the site empty if destroy fails mid-run; review before approving. If versioning was enabled later on the site bucket, remove object versions explicitly before retrying.

The Actions concurrency group prevents overlapping workflow executions; the S3 backend lock protects state operations including local Terraform. Do not run concurrent local publishes or manual changes during a workflow. The plan-only run is an advisory review, not an immutable approval of a future plan; the deploy run generates its own plan. No state/plan is uploaded to GitHub artifacts. If a normal deploy proposes deletion/replacement, investigate and perform an intentionally reviewed local Terraform operation instead. Do not disable the guard to make an unexplained replacement pass.

### Local Terraform operations (optional)

```bash
export AWS_REGION=us-west-2
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
export TF_STATE_BUCKET="wtfa-tfstate-${AWS_ACCOUNT_ID}-${AWS_REGION}"
export TF_STATE_REGION=us-west-2
terraform -chdir=infra init -reconfigure \
  -backend-config="bucket=$TF_STATE_BUCKET" -backend-config="region=$TF_STATE_REGION"
terraform -chdir=infra plan -lock-timeout=5m
# After reviewing the plan, use the workflow or apply locally deliberately.
```

Keep your CLI and Actions settings consistent. Terraform variables can be set with `TF_VAR_*` or a local `terraform.tfvars` (see `.example`); if changing deployment configuration, set equivalent environment variables/workflow inputs so the next Actions run does not undo it. The supplied publishing script is intentionally scoped to the configured WTFA hostname and naming scheme. Terraform's `.terraform.lock.hcl` belongs in Git; `.terraform`, state files, plans and credentials do not.

## 6. Validation status and next steps

This starter was assembled and statically checked in a sandbox: local HTML asset/anchor checks, SVG/XML parsing, JavaScript and Bash syntax checks, and workflow YAML parsing passed. Chromium rendered the desktop (1440 px) and mobile (390 px) layouts without horizontal overflow using inlined preview assets; the local HTTP server was blocked by the sandbox, so the Clipboard API and end-to-end HTTP serving were not exercised. It has not been applied to AWS. The Terraform CLI/provider were not available in the authoring environment, so run `terraform fmt`, `init`, `validate`, and the credentialed `plan` before any apply. There is no live DNS/ACM or existing AWS resource verification. The AWS account, hosted-zone ID, role, state bucket and GitHub environment must be configured by you.

Recommended next iteration: replace the illustration with vetted, sanitized screenshots of the actual dashboard; keep them in `site/assets/`, update the markup/alt text and review for hostnames, usernames, IPs and other identifiable information. Optionally add real funding links and an OG/social preview image. Use the original upstream project license and credit for any reused assets. No sponsor relationship is implied.

## Repo map

```
site/                      static document root (only this is uploaded)
  index.html               landing page
  404.html
  assets/                  logo, CSS, clipboard script
infra/                     Terraform (S3, CloudFront, ACM, Route 53)
scripts/bootstrap-state.sh  create dedicated remote state once
scripts/publish.sh         sync, invalidate, verify HTTPS
scripts/check-site.py      dependency-free local validation
.github/workflows/ci.yml   credential-free validation
.github/workflows/deploy.yml  manual plan/deploy/destroy
.github/dependabot.yml     dependency update proposals
```
