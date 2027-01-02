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
| Python, JavaScript and workflow code | CodeQL (`security-extended`) for `python`, `javascript-typescript`, `actions` | every PR and push; weekly | results under Security -> Code scanning |
| Inventory of executable dependencies | `check_dependencies.py --inventory`: `security/components.json` must match every pin, and any other command that downloads or runs outside code must be reviewed | `validate` | yes |
| Action SHAs are the versions they claim | each pinned SHA must be the commit its upstream `vX.Y.Z` tag points at | weekly; PRs that change workflows or pins | yes |
| Known vulnerabilities in pinned tools, provider and actions | `check_dependencies.py`: OSV (GitHub Security Advisories, Go vulnerability database, Hackage); an advisory that cannot be evaluated counts as UNKNOWN and fails | weekly; PRs that change pins | yes |
| Newer releases of pinned components | git tags of each upstream repository | weekly | warning |
| Go code compiled into pinned binaries | govulncheck, binary mode: advisory IDs, GitHub severity, fixed version, evidence level | weekly | warning |
| Actions and Terraform provider updates | Dependabot version updates (weekly, 7-day cooldown) and security updates | weekly / on advisory | proposes PRs |
| Published website content | `content_scan.py`: credentials, account IDs, ARNs, private addresses, e-mail addresses, profile paths, `http://`; image metadata; every image recorded by SHA-256 with who reviewed it | `validate`; again in `publish.py` on the exact bytes before any AWS call; weekly | yes, and nothing is uploaded |
| Scanner exceptions | `check_exceptions.py`: each Trivy and Gitleaks exception still matches a finding, is justified, scoped and in date | weekly | yes (warning 45 days before expiry) |
| Deploying an unvalidated commit | `require_ci_passed.py` in the deploy workflow's `verify` job (no OIDC permission, no environment) | every deploy, before the plan job | yes |
| IAM policies | static template tests; `iam/render.py --validate` (Access Analyzer); `iam/simulate.py` (70 allow/deny cases); the local tools refuse the root user | static: `validate`; the rest: owner, locally, when policies change | yes |
| Live site | `smoke_test.py --live --from-repository`: the live revision must be a commit on master and every live file must match that commit's `site/`; security headers, 404, HTTPS redirect, certificate | weekly (and after every publish) | yes |

Workflows: `ci.yml` (required check `validate`), `codeql.yml`, `security.yml` (weekly, Mondays, and pull requests
that touch workflows, pins or the scanners), `deploy.yml` (manual, credentialed), `release-version.yml` (weekly
reminder). None of the scanning workflows has AWS credentials, secrets or an OIDC token, and none uses a cache.

## How current is the security information?

- **Advisory data is fetched at run time.** The weekly job queries [OSV](https://osv.dev) for every component in
  `security/components.json`, and govulncheck reads the Go vulnerability database (vuln.go.dev). Only package
  names, versions and advisory IDs are sent. If the data cannot be fetched or parsed, the job fails rather than
  reporting "no vulnerabilities".
- **Scanner rules are not fetched at run time.** Trivy runs with the checks embedded in the pinned, checksum-verified
  binary (`--skip-check-update`), in required CI and in the weekly job. This keeps the March 2026 trust decision
  (security-review.md, I-8): no unverified policy bundle is downloaded and executed. The rules become current when
  Trivy is updated, and the weekly job reports when a newer Trivy is released. Gitleaks rules likewise come with
  the pinned binary; GitHub secret scanning covers newly added provider patterns continuously.
- **CodeQL** downloads its query packs and CLI through the pinned `github/codeql-action`; it runs on every change
  and weekly.

## How advisories are matched

Each component is checked two ways, and the results are combined:

1. **OSV's own matching** (a query by package and version). Authoritative where it works: the Go ecosystem and
   Hackage. It returns nothing for the GitHub Actions ecosystem, even for an affected version (tested with
   `tj-actions/changed-files` 45.0.7, GHSA-mrrh-fwg8-r2c3).
2. **Local evaluation of every advisory for the package**, following the
   [OSV schema](https://ossf.github.io/osv-schema/): `SEMVER` and `ECOSYSTEM` ranges; `introduced`, `fixed`,
   `last_affected` and `limit` events in version order; explicitly listed `versions`; withdrawn advisories
   ignored. GitHub advisories for a branch without a fix ("< 3.0.0") reach OSV as an open-ended range, so the
   advisory's own bound (`last_known_affected_version_range`) is applied. Without it GHSA-vqf5-2xx6-9wfm
   (codeql-action 2.x) would match every later version.

Anything that cannot be evaluated reliably is **UNKNOWN**, never "not affected". That includes a `GIT` range
without a list of released versions, an unknown range type or event, an unparseable version or bound, an
advisory without affected versions, or a malformed or endless OSV response. An UNKNOWN fails the job like a
match, until someone reviews the advisory and records an exception. On 2026-12-12 there were none.

## Go code compiled into the binaries

govulncheck (`-mode=binary`) reads each pinned binary's module list and symbol table and reports each advisory
at the strongest evidence it finds:

- **symbol**: a vulnerable function is compiled into the binary. That is stronger than a version match, but it
  does not show that the tool calls it with attacker-controlled input.
- **package** / **module**: only the dependency version matches.

Nothing here is a demonstrated, reachable vulnerability. The report lists each advisory's ID, GitHub severity
(through its GHSA alias; Go standard library advisories are not rated), and the fixed version. Each component
with symbol-level findings gets a warning annotation, which names whether it runs with AWS credentials. These
findings are warnings, not failures: only a new release of the tool fixes them, and they would otherwise keep
the weekly job permanently red. Advisories on a tool's own module are excluded from these counts, because
Terraform, the provider and Terragrunt don't record their own version in the binary. The component check
above covers them by their real pinned version.

Results on 2026-12-12 (symbol level):

| Binary | Go | Advisories | Highest severity |
|---|---|---|---|
| terraform 1.15.5 (AWS credentials) | 1.25.10 | 57 | HIGH (gRPC, go-jose, klauspost/compress) |
| terragrunt 1.2.4 (AWS credentials) | 1.27.4 | 7 | HIGH (klauspost/compress) |
| terraform-provider-aws 6.75.0 (AWS credentials) | 1.27.4 | 6 | not rated (standard library) |
| gitleaks 8.30.1 | 1.24.11 | 77 | CRITICAL (golang.org/x/crypto ssh agent) |
| actionlint 1.7.12 | 1.26.1 | 47 | not rated |
| tflint 0.66.0, ruleset 0.50.0, trivy 0.77.0 | 1.26-1.27 | 6-11 each | MODERATE |

None of these is shown to be reachable in the way the pipeline uses the tools. Most of the inputs come from this
repository or from AWS responses over TLS, not from an attacker. Terraform 1.17.3, the current release, scans at
6 symbol-level advisories and none of the HIGH ones above. That is evidence for the separate Terraform update
(security-review.md S-8), not a confirmed vulnerability requiring it in this change.

## Pinned components and updates

`security/components.json` records every pinned executable and action: version, where it is pinned, how its
integrity is checked, how it is updated, whether it runs where AWS credentials are present, and the package name
advisories use. Required CI fails when the inventory disagrees with the repository. Discovery is a set of
deliberately simple patterns, not a general parser:

- every workflow `uses:` (each must be a full commit SHA with a `# vX.Y.Z` comment);
- `terraform_version` and `go-version`;
- versioned `go install|run`;
- every provider in `infra/**/*.tf` and in the lock file;
- every TFLint plugin with a `source`;
- every `fetch` line in `install-tools.sh` (a line it does not understand fails);
- every line of a Python `requirements*.txt` (an exact version with a SHA-256, and nothing else).

Anything else that downloads or runs outside code fails until it is pinned and inventoried, or listed in
`reviewed_fetches` with a reason. That covers pip, npm/npx, curl, wget, docker, `| sh`, Terragrunt hooks,
`run_cmd`, `local-exec` and the `external` data source.

| Component | Updated by |
|---|---|
| GitHub Actions (`uses:` with full commit SHAs) | Dependabot, weekly, 7-day cooldown |
| AWS provider (`infra/versions.tf` + lock file) | Dependabot, weekly, 7-day cooldown; then refresh the lock file for all platforms (README) |
| Terraform (`terraform_version` in workflows) | Manual: the weekly job warns when a newer release exists |
| Tools in `scripts/ci/install-tools.sh` (Terragrunt, Gitleaks, Trivy, TFLint, ShellCheck, actionlint) | Manual: weekly warning |
| TFLint AWS ruleset (`infra/.tflint.hcl`) | Manual: weekly warning |
| Go toolchain and govulncheck (weekly job only, no credentials) | Manual: weekly warning |
| `markdown-it-py` and `mdurl` (`tools/site-docs/requirements.txt`, the Documentation pages) | Dependabot, weekly, 7-day cooldown; update the inventory and look at the regenerated pages |

Updating a manually pinned tool:

1. Read the release notes and the project's security advisories for the new version.
2. Change the version **and** the SHA-256 together, taken from the release's own checksum file (for Terraform,
   `terraform_version` in every workflow; for the TFLint ruleset, `infra/.tflint.hcl`).
3. Update the entry in `security/components.json`.
4. Open a pull request: `validate` checks the inventory, and the Security workflow (dependencies, tags and
   compiled-in code) runs on PRs that change pins. Nothing is merged or deployed automatically. A tool that runs
   with AWS credentials (Terraform, the provider, Terragrunt) is only proven by a production `plan` run after
   the merge.

### Exceptions

- **Vulnerabilities** in a pinned component: `security/vulnerability-exceptions.json`. One advisory (affected or
  UNKNOWN) for one component, with a reason, a reviewer and an expiry at most 180 days ahead. Expired entries fail
  the weekly job; entries that no longer match are reported for removal. Expiry is not enforced on pull requests,
  so a date passing never blocks unrelated work.
- **IaC findings**: `.trivyignore.yaml` holds four accepted decisions:
  - no CloudFront access logging;
  - no S3 server access logging;
  - no WAF;
  - SSE-S3 rather than a CMK.

  The reasoning is in security-review.md I-3 to I-6; all four expire on 2027-12-31. Trivy itself enforces
  the expiry; the weekly job warns 45 days ahead and fails if an exception no longer matches a finding.
- **Secrets**: `.gitleaksignore`. There are currently no entries; the previous one pointed at a commit no longer
  in the repository's history and was removed.

## Published content

`scripts/content_scan.py` runs on what is actually uploaded: through `check-site.py` in required CI, and in
`publish.py` on the exact bytes (and the generated `deploy-manifest.json`) before any AWS call. Any finding stops
the publish with nothing uploaded. Matches are reported by rule and line, never echoed.

Text scanners cannot read screenshots, so every published image is recorded by SHA-256 in
`security/reviewed-images.json`, along with what was checked and **who checked it**:

- `agent`: an automated coding agent inspected the image;
- `owner`: the repository owner looked at it and approves it.

A new or changed image fails until it is recorded. An agent record is not an owner approval. `check-site.py`,
`content_scan.py` and `publish.py` list every published image the owner has not confirmed. All 13 current
images are agent reviews. Image metadata (PNG text/EXIF chunks, WebP EXIF/XMP, JPEG APP segments) is refused
outright because it is invisible during a visual review. Nothing is sent to an external service.

## IAM

Three distinct kinds of evidence, not interchangeable:

| Evidence | What it shows | Where |
|---|---|---|
| Static template tests | No escalation path; no wildcard actions; narrow trust; a state bucket policy that only denies; Route 53 changes limited to the site's records (details below the table) | `tests/test_repository.py`, every PR |
| Access Analyzer validation and policy simulation | Policy grammar and AWS-recognised issues; 70 allow and deny cases (including denial of DNS, certificate, IAM and state access to the publisher) | owner, locally: `iam/render.py --validate`, `iam/simulate.py` |
| Live roles | What is attached in the account | owner, read-only: `aws iam get-role-policy` per role |

The static template tests check that:

- every Allow, in every phase, is limited to S3, CloudFront, ACM and Route 53. No IAM, STS, KMS or
  Organizations, so there is no escalation path;
- no action is a wildcard;
- the publisher's only `*` resource is `cloudfront:ListDistributions`, which has no resource-level support;
- the roles trust only this account's GitHub OIDC provider, with the exact immutable repository and
  environment, and `aud` = `sts.amazonaws.com`;
- the state bucket policy only denies;
- Route 53 changes are limited to the site's records.

**Results on 2026-12-12** (read-only calls; nothing changed):

- **Access Analyzer:** no findings for the plan, deploy, publish and state bucket policies. For the trust
  policies it suggests confirming the audience claim, and warns that a specific repository and branch is
  recommended:
  - the audience is `sts.amazonaws.com`, which is correct for GitHub;
  - the trust policies already pin the repository and the environment using GitHub's immutable
    `owner@id/repo@id` subject, which the analyzer appears not to recognise.
- **Simulation:** all 70 cases behaved as expected.
- **Live roles:** the three roles each carry exactly one inline policy and no managed policies. Those policies,
  their trust policies and the state bucket policy are identical to freshly rendered templates. Only these
  three roles in the account trust the GitHub OIDC provider.

**These checks were made with the account root user's access keys**, the credentials configured locally at
the time. That should not have happened and will not be repeated: no further AWS operation is made with root
credentials. The local tools (`iam/render.py --validate`, `iam/simulate.py`, `scripts/inventory_aws.py`,
`scripts/bootstrap-state.sh`) now refuse to run as root. The owner's migration to temporary, non-root
credentials, and the revocation of the root key, are in
[operations.md](operations.md#local-administrative-credentials).

## Deployment pipeline review

- Actions are pinned to full commit SHAs. The repository setting enforces it, and the weekly job checks each
  SHA against its upstream tag. Allowed actions: GitHub-owned, `hashicorp/setup-terraform`,
  `aws-actions/configure-aws-credentials`.
- Default token permissions are read; each workflow sets `contents: read`. Only the three credentialed deploy
  jobs (`plan`, `apply`, `publish`) get `id-token: write`:
  - each runs in its own environment, restricted to `master`;
  - `production` and `production-publish` require the owner's approval;
  - no environment holds secrets.
- **Validation gate.** The `verify` job runs first. It has `contents: read` and `actions: read` only: no
  id-token permission, no environment, so it cannot obtain AWS credentials. `plan` needs `verify`; `apply` and
  `publish` need `plan`.
  - *It guarantees* that no deploy job starts for a commit unless GitHub reports a successful `ci.yml` push run
    on master for exactly that commit. That excludes a validation that failed, was cancelled or never ran, for
    example after an administrator push or while the required check was misconfigured.
  - *It does not protect* against:
    - someone who can change `deploy.yml` or `ci.yml` on master (both come from the commit being deployed, and
      such a change still needs a pull request through the ruleset);
    - re-running a flaky validation until it passes;
    - a compromise of GitHub itself.
- `workflow_dispatch` input `operation` is a fixed choice and only reaches scripts through an environment variable.
  No `${{ }}` expression is interpolated into any `run:` script (checked across all workflows).
- No caches are used; a test enforces it (setup-go caches unless `cache: false`). `persist-credentials: false` on
  every checkout. AWS credentials are short-lived OIDC sessions, scoped per job.
- Pull requests from forks run only the credential-free workflows (and need approval for outside contributors).
- Plans are printed in the run log for review and never uploaded as artifacts; the plan guard prints a summary.
  This is a public repository, so run logs are public: they contain resource names and IDs that are not secrets.
- The required check `validate` is bound to the GitHub Actions app (integration 15368), and the ruleset has no
  bypass actors.

## Live site and AWS drift

The weekly live check is credential-free. It no longer trusts the website's own manifest. The revision named in
`deploy-manifest.json` must be a commit in master's history. The expected files and SHA-256 hashes are rebuilt
from that commit's `site/` with git, and every live file must match them, so changed content is detected even
when the manifest was changed with it.

It does not prove that the latest master is published. A merged but unpublished change is normal, and is shown
by `deploy-manifest.json` naming an older commit.

A scheduled `terraform plan` with the existing read-only plan role would also detect infrastructure changes made
outside Terraform. It is not added, by choice:

- the account has one owner, and changes outside CI are rare;
- every deployment already begins with a plan;
- the publish step independently verifies the bucket's security settings, the distribution's origin, OAC, TLS
  and methods, and the bucket policy before it uploads.

If wanted later, it can reuse the `production-plan` environment and role unchanged (no new role, no billable
service), would run the plan guard, and must never apply.

## Owner-only settings and actions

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

Owner actions:

- Replace the local root access key with temporary, non-root credentials, then deactivate and delete the root
  key ([operations.md](operations.md#local-administrative-credentials)).
- Look at the 13 published images and set `reviewed_by` to `owner` in `security/reviewed-images.json` when you
  approve them.

## Limitations

- Advisories are only as complete as OSV, the Go vulnerability database and the upstream projects' disclosures.
  An undisclosed or unreported vulnerability is invisible.
- govulncheck's symbol level is not reachability analysis, and the GitHub severity is generic, not specific to
  how this pipeline uses the tool.
- Terraform and Go are downloaded by `hashicorp/setup-terraform` and `actions/setup-go` and pinned by version,
  not by a hash this repository records.
- The GitHub-hosted runner image (Python, Node, git, curl) is not pinned; GitHub patches it.
- Inventory discovery is pattern-based. An unusual way of downloading code (for example from inside a Python
  script) is not detected.
- Trivy and Gitleaks rules change only when the tools are updated (by design, see above).
- `reviewed_by` is an honest record, not authentication. Its history is in git and in pull request review.
- The weekly workflows report; they do not stop anything that already happened. GitHub e-mails the owner when
  a scheduled job fails.
