# Security scanning and vulnerability monitoring

What scans this repository, when, with what data, and what each scan cannot see. The deployment pipeline can
change the production AWS account through GitHub OIDC, so the tools and actions it runs are treated as part of
the attack surface. Threat model and accepted design decisions: [security-review.md](security-review.md).

Passing scanners mean "no known problem was found by these checks", not "no vulnerabilities".

## Coverage

| Concern | Control | When | Fails |
|---|---|---|---|
| Secrets in source | gitleaks, full history | every PR and push (`validate`); weekly | yes |
| Secrets pushed to GitHub | GitHub secret scanning and push protection (provider patterns) | continuously | blocks the push |
| IaC misconfiguration | `trivy config`, embedded checks only (`--skip-check-update`) | `validate`; weekly | yes |
| Terraform correctness | `terraform fmt/validate/test`, TFLint + AWS ruleset, Terragrunt render | `validate` | yes |
| Shell and workflow code | ShellCheck, actionlint | `validate` | yes |
| Python, JavaScript and workflow code (injection, unsafe patterns) | CodeQL (`security-extended`) for `python`, `javascript-typescript`, `actions` | every PR and push; weekly | results under Security -> Code scanning |
| Inventory of pinned components | `check_dependencies.py --offline`: `security/components.json` must match every pin | `validate` | yes |
| Known vulnerabilities in pinned tools, provider and actions | `check_dependencies.py` against OSV (GitHub Security Advisories, Go vulnerability database, Hackage) | weekly; PRs that change pins | yes |
| Newer releases of pinned components | git tags of each upstream repository | weekly | warning |
| Go code compiled into pinned binaries | build information read from each binary, matched against OSV | weekly | informational |
| Actions and Terraform provider updates | Dependabot version updates (weekly, 7-day cooldown) and security updates | weekly / on advisory | proposes PRs |
| Published website content | `content_scan.py`: credentials, account IDs, ARNs, private addresses, e-mail addresses, profile paths, `http://`; image metadata; images reviewed by a person | `validate`; again in `publish.py` on the exact bytes before any AWS call; weekly | yes, and nothing is uploaded |
| Scanner exceptions | `check_exceptions.py`: each Trivy and Gitleaks exception still matches a finding, is justified, scoped and in date | weekly | yes (warning 45 days before expiry) |
| Deploying an unvalidated commit | `require_ci_passed.py`: the exact commit passed `ci.yml` on master | every deploy, before credentials | yes |
| IAM policies | static template tests; `iam/render.py --validate` (Access Analyzer); `iam/simulate.py` (70 allow/deny cases) | static: `validate`; the rest: owner, locally, when policies change | yes |
| Live site behaviour | `smoke_test.py --live`: every file matches the live manifest, security headers, 404, HTTPS redirect, valid certificate | weekly (and after every publish) | yes |

Workflows: `ci.yml` (required check `validate`), `codeql.yml`, `security.yml` (weekly, Mondays), `deploy.yml`
(manual, credentialed), `release-version.yml` (weekly reminder). None of the scanning workflows has AWS
credentials, secrets or an OIDC token.

## How current is the security information?

- **Advisory data is fetched at run time.** The weekly job queries [OSV](https://osv.dev) for every component in
  `security/components.json`. OSV aggregates GitHub Security Advisories (including the GitHub Actions ecosystem),
  the Go vulnerability database and Hackage advisories. Only package names and versions are sent. If the data
  cannot be fetched, the job fails rather than reporting "no vulnerabilities".
- **Scanner rules are not fetched at run time.** Trivy runs with the checks embedded in the pinned, checksum-verified
  binary (`--skip-check-update`), in required CI and in the weekly job. This keeps the March 2026 trust decision
  (security-review.md, I-8): no unverified policy bundle is downloaded and executed. The rules become current when
  Trivy is updated, and the weekly job reports when a newer Trivy is released. Gitleaks rules likewise come with
  the pinned binary; GitHub secret scanning covers newly added provider patterns continuously.
- **CodeQL** downloads its query packs and CLI through the pinned `github/codeql-action`; it runs on every change
  and weekly.

## Coverage verified, not assumed

Checked on 2026-12-12 with the real binaries and live OSV data:

- **The OSV API does not match versions for the GitHub Actions ecosystem.** A query for `tj-actions/changed-files`
  45.0.7 (the March 2025 compromise, GHSA-mrrh-fwg8-r2c3, fixed in 46.0.1) by version returns nothing. The checker
  therefore downloads every advisory for the package and evaluates the ranges itself; the tests use that record.
- **GitHub advisories for a branch without a fix are open-ended in OSV.** GHSA-vqf5-2xx6-9wfm affects codeql-action
  2.x (`< 3.0.0`) but its OSV range has no end, so a naive check flags every later version, including 4.39.6. The
  checker applies the advisory's own bound (`last_known_affected_version_range`).
- **Scanning the binaries' modules alone is misleading.** Terraform and the AWS provider record their own version
  as `(devel)` and Terragrunt as a 0.0.0 pseudo-version, so module scanners match advisories fixed long before the
  pinned release (7 old Terragrunt advisories, all fixed by 1.1.2; Terragrunt 1.2.4 is pinned). The checker
  queries each component by its real pinned version. The compiled-in Go standard library and modules are reported
  separately and do not fail the job: matches are per module, most are in code the tool never calls, and only a new
  upstream release can fix them.
- **ShellCheck** is a Haskell program; OSV covers it through Hackage advisories (none known). Advisory coverage for
  it is thinner than for the Go tools.

## Pinned components and updates

`security/components.json` lists every pinned executable and action: version, where it is pinned, how its integrity
is checked, how it is updated, whether it runs where AWS credentials are present, and the package name advisories
use. Required CI fails when it disagrees with the actual pins, so it cannot go stale.

| Component | Updated by |
|---|---|
| GitHub Actions (`uses:` with full commit SHAs) | Dependabot, weekly, 7-day cooldown |
| AWS provider (`infra/versions.tf` + lock file) | Dependabot, weekly, 7-day cooldown; then refresh the lock file for all platforms (README) |
| Terraform (`terraform_version` in workflows) | Manual: the weekly job warns when a newer release exists |
| Tools in `scripts/ci/install-tools.sh` (Terragrunt, Gitleaks, Trivy, TFLint, ShellCheck, actionlint) | Manual: weekly warning |
| TFLint AWS ruleset (`infra/.tflint.hcl`) | Manual: weekly warning |

Updating a manually pinned tool:

1. Read the release notes and the project's security advisories for the new version.
2. Change the version **and** the SHA-256 together, taken from the release's own checksum file (for Terraform,
   `terraform_version` in every workflow; for the TFLint ruleset, `infra/.tflint.hcl`).
3. Update the entry in `security/components.json`.
4. Open a pull request: `validate` checks the inventory, and the Security workflow runs on PRs that change pins.
   Nothing is merged or deployed automatically. A tool that runs with AWS credentials (Terraform, the provider,
   Terragrunt) is only proven by a production `plan` run after the merge.

### Exceptions

- **Vulnerabilities** in a pinned component: `security/vulnerability-exceptions.json`. One advisory for one
  component, with a reason, a reviewer and an expiry at most 180 days ahead. Expired entries fail the weekly job;
  entries that no longer match are reported for removal. Expiry is not enforced on pull requests, so a date passing
  never blocks unrelated work.
- **IaC findings**: `.trivyignore.yaml` (four accepted decisions: no access logging, no S3 server access logging,
  no WAF, SSE-S3 rather than a CMK; reasoning in security-review.md I-3 to I-6, expiring 2027-12-31). Trivy itself
  enforces the expiry; the weekly job warns 45 days ahead and fails if an exception no longer matches a finding.
- **Secrets**: `.gitleaksignore` (currently none; the previous entry pointed at a commit that is no longer in the
  repository's history and was removed).

## Published content

`scripts/content_scan.py` runs on what is actually uploaded: through `check-site.py` in required CI, and in
`publish.py` on the exact bytes (and the generated `deploy-manifest.json`) before any AWS call. Any finding stops
the publish with nothing uploaded. Matches are reported by rule and line, never echoed.

Text scanners cannot read screenshots. Every published image is therefore recorded by SHA-256 in
`security/reviewed-images.json` with the date and what the reviewer checked. A new or changed image fails until a
person has looked at it for user names, host names, IP addresses, serial numbers, tokens, URLs and paths, and
recorded it. Image metadata (PNG text/EXIF chunks, WebP EXIF/XMP, JPEG APP segments) is refused outright because it
is invisible during that review. Nothing is sent to an external service.

## IAM

Three distinct kinds of evidence, not interchangeable:

| Evidence | What it shows | Where |
|---|---|---|
| Static template tests | Allowed services limited to S3, CloudFront, ACM and Route 53 in every phase (no IAM, STS, KMS or Organizations, so no escalation path); no wildcard actions; the publisher's only `*` resource is `cloudfront:ListDistributions` (no resource-level support); trust only from this account's GitHub OIDC provider, exact immutable repository and environment, `aud` = `sts.amazonaws.com`; state bucket policy only denies; Route 53 changes limited to the site's records | `tests/test_repository.py`, every PR |
| Access Analyzer validation and policy simulation | Policy grammar and AWS-recognised issues; 70 allow and deny cases (including denial of DNS, certificate, IAM and state access to the publisher) | owner, locally: `iam/render.py --validate`, `iam/simulate.py` |
| Live roles | What is attached in the account | owner, read-only: `aws iam get-role-policy` per role |

Results on 2026-12-12 (read-only calls; nothing changed): Access Analyzer had no findings for the plan, deploy,
publish and state bucket policies. For the trust policies it gives a suggestion to confirm the audience claim
(it is `sts.amazonaws.com`, correct for GitHub) and a warning recommending a specific repository and branch. The
trust policies already pin the repository and the environment using GitHub's immutable `owner@id/repo@id` subject;
the warning appears not to recognise that format. All 70 simulation cases behaved as expected. The three live roles
each carry exactly one inline policy and no managed policies, and those and their trust policies are identical to
freshly rendered templates, as is the state bucket policy. Only these three roles in the account trust the GitHub
OIDC provider.

## Deployment pipeline review

- Actions are pinned to full commit SHAs (repository setting enforces it; allowed actions: GitHub-owned,
  `hashicorp/setup-terraform`, `aws-actions/configure-aws-credentials`).
- Default token permissions are read; each workflow sets `contents: read`. Only the three deploy jobs get
  `id-token: write`, each in its own environment restricted to `master`; `production` and `production-publish`
  require the owner's approval. No environment holds secrets.
- The plan job first verifies that the exact commit passed `ci.yml` on master (`actions: read`), so neither apply
  nor publish can run on an unvalidated commit, whatever the branch protection settings are.
- `workflow_dispatch` input `operation` is a fixed choice and only reaches scripts through an environment variable.
  No `${{ }}` expression with user-controlled data is interpolated into a shell script.
- No caches are used, so there is nothing to poison. `persist-credentials: false` on every checkout; AWS
  credentials are short-lived OIDC sessions, scoped per job.
- Pull requests from forks run only the credential-free workflows (and need approval for outside contributors).
- Plans are printed in the run log for review and never uploaded as artifacts; the plan guard prints a summary.
  This is a public repository, so run logs are public: they contain resource names and IDs that are not secrets.
- The required check `validate` is bound to the GitHub Actions app (integration 15368), and the ruleset has no
  bypass actors.

## Live AWS drift (not implemented, by choice)

A scheduled `terraform plan` with the existing read-only plan role would detect changes made outside Terraform.
It is not added: the account has one owner, changes outside CI are rare, every deployment already begins with a
plan, and the publish step independently verifies the bucket's security settings, the distribution's origin, OAC,
TLS and methods, and the bucket policy before it uploads. The credential-free weekly live check covers what visitors
see (content integrity, security headers, HTTPS, the certificate). If wanted later, a scheduled `plan` can reuse the
`production-plan` environment and role unchanged (no new role, no billable service); it would also run the plan
guard and must never apply.

## Owner-only settings

Verified on 2026-12-12 through the GitHub API:

| Setting | State |
|---|---|
| Secret scanning | enabled |
| Push protection | enabled |
| Dependabot alerts | enabled |
| Dependabot security updates | enabled |
| Private vulnerability reporting | enabled |
| Code scanning | was not configured; `codeql.yml` (advanced setup) adds it. Do not also enable "default setup", which conflicts |
| Secret scanning for non-provider patterns | disabled. Optional: Settings -> Code security -> Secret scanning -> "Scan for non-provider patterns" |
| Secret scanning validity checks | disabled. Optional: the same page, "Validity checks" |
| Required checks | `validate` only. Optional: also require CodeQL results ("Require code scanning results" rule in the ruleset) once the first analyses are in |

## Limitations

- Advisories are only as complete as OSV and the upstream projects' disclosures; an undisclosed or unreported
  vulnerability is invisible. Results are module-level, not reachability analysis.
- Terraform is downloaded by `hashicorp/setup-terraform` and pinned by version, not by our own recorded hash.
- The GitHub-hosted runner image (Python, Node, git, curl) is not pinned; GitHub patches it.
- Trivy and Gitleaks rules change only when the tools are updated (by design, see above).
- The image review is a human judgement recorded by hash; it cannot be re-run automatically.
- The weekly workflows report; they do not stop anything that already happened. A scheduled job's failure is
  e-mailed to the owner by GitHub.
