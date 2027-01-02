# Decommissioning wtfa.bermanoc.net (kill switch)

The redirect name `ltfa.bermanoc.net` is part of the same stack and goes with it.

This runbook stops hosting `https://wtfa.bermanoc.net` for good. It removes every AWS resource created for
this project, including the ones outside Terraform, so the project stops costing money. The GitHub
repository, its history, issues and pull requests stay. Every command is bash; Git Bash on Windows works.
Tools: the AWS CLI, `gh`, Python, Terraform 1.15.5 (the version CI uses) and Terragrunt v1.2.4. The
production stack is run through Terragrunt (`root.hcl`, `infra/terragrunt.hcl`): it supplies the state
backend settings and the module inputs from environment variables and passes every Terraform command
through. Install exactly v1.2.4 from the `gruntwork-io/terragrunt` GitHub release and check the download
against that release's `SHA256SUMS` before use, as CI does (`scripts/ci/install-tools.sh`).

Placeholders: `<ACCOUNT_ID>` (12 digits), `<ZONE_ID>` (public `bermanoc.net` zone), `<ADMIN_PROFILE>`,
`<DISTRIBUTION_ID>`, `<CERT_ARN>`, `<LOCK_ID>`, `<VERSION_ID>`. Never commit real values, state, plans,
inventories or rendered policies.

## 0. Summary and safety rules

**What gets removed:** the 20 Terraform-managed resources in `infra/main.tf`, every website object version,
the Terraform state bucket (`scripts/bootstrap-state.sh`), the three GitHub OIDC roles and their inline
policies (plan and infrastructure roles: bootstrap and/or pinned; publisher role: `wtfa-site-publish`),
the AWS Budget if one was created, the GitHub OIDC provider only if nothing else uses it, and the GitHub
environments (`production-plan`, `production`, `production-publish`) and their variables.

**What must survive (never delete or modify):**

- The public hosted zone `bermanoc.net` and every record in it that is not under `wtfa.bermanoc.net` or
  `ltfa.bermanoc.net` (the redirect name).
- The `deploy.bermanoc.net` zone.
- Unrelated CloudFront distributions (2 at the time of writing), other ACM certificates (3 in us-east-1),
  other S3 buckets, IAM roles and users.
- The GitHub OIDC provider `token.actions.githubusercontent.com` if any role other than `wtfa-site-*`
  trusts it.
- The application repository `Berman510/wintelefluxana`, and this repository's code, history, issues and PRs.

**Rules:**

1. Use an **administrative identity on your own machine** (short-lived SSO or assumed-role credentials with
   MFA). It must not be one of the `wtfa-site-github-*` roles, because they get deleted and cannot delete
   anything anyway. CI has **no destroy path**: `deploy.yml` has no destroy operation, `plan_guard.py`
   rejects deletes, and both the one-time bootstrap deploy policy (`iam/bootstrap-deploy-policy.json.tmpl`)
   and the pinned deploy policy (`iam/deploy-policy.json.tmpl`) explicitly deny `Delete*` on CloudFront
   and ACM and `s3:DeleteBucket`. The publisher policy (`iam/publish-policy.json.tmpl`) can only write and
   delete current website objects and invalidate the WTFA distribution; it explicitly denies
   `s3:DeleteObjectVersion`, `s3:DeleteBucket` and CloudFront update/delete. (The legacy over-broad inline policy `wtfa-site-deploy`, which did grant
   those deletes on `*`, was deleted on 2026-12-09.)
2. **Confirm before every destructive command.** The helpers in 0.2 refuse to continue unless you type the
   exact resource name. Do not paste destructive commands without the guard.
3. **Never decide ownership from a name or tag alone.** Before deleting, cross-check at least two sources:
   Terraform output/state, the alias or origin, the domain, the trust policy, CloudTrail.
4. **Terraform state may be incomplete.** An interrupted apply or a manual change can leave resources that
   state does not know about. Section 5 finds them independently of state.
5. **No account-wide wildcards.** Every command names one bucket, distribution, certificate, role or record.
6. If a step does something you did not expect, stop. Every step can be re-run (section 6).

**Status when this was written (2026-12-09):** the Terraform stack has **not** been deployed. In AWS the
state bucket exists (it was created without the `DenyStateDeletion` statement). The GitHub OIDC provider
exists, created for this project, and no other role trusts it. Role `wtfa-site-github-deploy` exists with
no policies (the legacy over-broad inline policy `wtfa-site-deploy` was deleted). No budget exists. The
first deployment is run by CI after a one-time IAM grant, so depending on when you decommission, the roles
may carry the bootstrap inline policies (`wtfa-site-deploy-bootstrap`, `wtfa-site-plan-bootstrap`), the
pinned ones (`wtfa-site-deploy`, `wtfa-site-plan`), or both. §4.1 deletes whatever inline policies exist.
If the stack is still not deployed when you decommission, section 3 has nothing to destroy: confirm that
state is empty and go on.

**Update (2026-12-10):** the stack was deployed from CI and the plan and infrastructure roles were pinned.
Website publishing moves to a third role, `wtfa-site-github-publish` (inline policy `wtfa-site-publish`,
GitHub environment `production-publish`, variable `AWS_PUBLISH_ROLE_ARN`). The owner creates it as a
one-time step; until then it may not exist. §4.1 handles it either way.

### 0.1 Execution order

| Step | Section | Takes the site offline? |
|---|---|---|
| Disable the deploy workflow, take the inventory, back up state | 2 | no |
| Empty the website bucket, then `terragrunt apply` the reviewed destroy plan | 3 | yes |
| Orphan discovery (uses the state backups) | 5 | - |
| IAM roles, OIDC provider, budget, logs | 4.1-4.3 | - |
| State bucket (**last AWS resource**) | 4.4 | - |
| GitHub cleanup | 7 | - |
| Final verification, then billing again next cycle | 8 | - |

### 0.2 Session setup (run first in every new shell)

```bash
export AWS_PROFILE=<ADMIN_PROFILE>         # administrative identity, never a wtfa-site-* role
export AWS_PAGER=""
export ACCOUNT_ID=<ACCOUNT_ID>
export SUB_PREFIX="$(gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub --jq .sub_claim_prefix)"
export ZONE_ID=<ZONE_ID>                   # public bermanoc.net zone, verified in 2.1
export REGION=us-west-2                    # website bucket and state bucket region
export SITE_HOST=wtfa.bermanoc.net         # not HOSTNAME: bash already sets that variable
export REDIRECT_HOST=ltfa.bermanoc.net     # second name on the same distribution
export REPO=Berman510/wintelefluxana-infra
export SITE_BUCKET="wtfa-site-${ACCOUNT_ID}-${REGION}"
export STATE_BUCKET="wtfa-tfstate-${ACCOUNT_ID}-${REGION}"
export STATE_KEY=wtfa-site/production.tfstate
# Terragrunt settings (root.hcl). No defaults: if one is missing, Terragrunt stops before Terraform runs.
# AWS_REGION also becomes the AWS CLI default region; every us-east-1 command below passes --region.
export AWS_ACCOUNT_ID="$ACCOUNT_ID" AWS_REGION="$REGION" ROUTE53_ZONE_ID="$ZONE_ID"
export TF_STATE_BUCKET="$STATE_BUCKET" TF_STATE_REGION="$REGION"
export TG_TF_PATH=terraform TG_NON_INTERACTIVE=true TG_NO_AUTO_INIT=true TG_TF_FORWARD_STDOUT=true
# Work directory OUTSIDE the repository; `pwd -W` gives a C:/ path that native Windows tools understand.
export WORK="$(cd ~ && (pwd -W 2>/dev/null || pwd))/wtfa-decommission"
mkdir -p "$WORK/backup" && chmod 700 "$WORK"
py="$(command -v python3 || command -v python)"
cd ~/Repos/wintelefluxana-infra
terragrunt --version                       # expect v1.2.4

nocr() { tr -d '\r'; }                     # Windows CLIs may emit CRLF

confirm() {                                # confirm <exact text>
  local answer
  read -r -p "Type '$1' to proceed (anything else aborts): " answer
  [[ "$answer" == "$1" ]] || { echo 'Not confirmed; nothing done.' >&2; return 1; }
}

right_account() {
  [[ "$ACCOUNT_ID" =~ ^[0-9]{12}$ ]] || { echo 'ACCOUNT_ID is not set.' >&2; return 1; }
  local acct arn
  acct="$(aws sts get-caller-identity --query Account --output text | nocr)"
  arn="$(aws sts get-caller-identity --query Arn --output text | nocr)"
  [[ "$acct" == "$ACCOUNT_ID" ]] || { echo "Credentials are for $acct, not $ACCOUNT_ID." >&2; return 1; }
  [[ "$arn" != *wtfa-site-github-* ]] || { echo "Refusing: $arn is a CI role." >&2; return 1; }
}

# Permanently deletes EVERY object version, delete marker and multipart upload in ONE of the two project
# buckets. It refuses any other bucket name and requires the typed bucket name.
empty_bucket() {
  local bucket="$1" n errs key upload
  case "$bucket" in
    "$SITE_BUCKET"|"$STATE_BUCKET") ;;
    *) echo "Refusing: '$bucket' is neither $SITE_BUCKET nor $STATE_BUCKET." >&2; return 1 ;;
  esac
  right_account || return 1
  echo "PERMANENTLY deleting all object versions and delete markers in s3://$bucket"
  confirm "$bucket" || return 1
  while :; do
    aws s3api list-object-versions --bucket "$bucket" --expected-bucket-owner "$ACCOUNT_ID" --max-items 500 \
      --query '{Objects: [(Versions || `[]`)[].{Key: Key, VersionId: VersionId}, (DeleteMarkers || `[]`)[].{Key: Key, VersionId: VersionId}][], Quiet: `true`}' \
      --output json > "$WORK/batch.json" || return 1
    n="$("$py" -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["Objects"]))' "$WORK/batch.json" | nocr)"
    [[ "$n" =~ ^[0-9]+$ ]] || return 1
    (( n > 0 )) || break
    echo "Deleting $n version(s)/delete marker(s) (at most 1000 per request)..."
    errs="$(cd "$WORK" && aws s3api delete-objects --bucket "$bucket" --expected-bucket-owner "$ACCOUNT_ID" \
      --delete file://batch.json --query 'length(Errors || `[]`)' --output text | nocr)" || return 1
    [[ "$errs" == 0 ]] || { echo "$errs deletion(s) failed (AccessDenied? bucket policy?). Stopping." >&2; return 1; }
  done
  aws s3api list-multipart-uploads --bucket "$bucket" --expected-bucket-owner "$ACCOUNT_ID" \
    --query 'Uploads[].[Key,UploadId]' --output text | nocr |
  while IFS=$'\t' read -r key upload; do
    [[ -n "$upload" && "$key" != None ]] || continue
    aws s3api abort-multipart-upload --bucket "$bucket" --expected-bucket-owner "$ACCOUNT_ID" \
      --key "$key" --upload-id "$upload" && echo "Aborted multipart upload of $key"
  done
  rm -f "$WORK/batch.json"
  aws s3api list-object-versions --bucket "$bucket" --expected-bucket-owner "$ACCOUNT_ID" --max-items 1 \
    --query '{versions: length(Versions || `[]`), delete_markers: length(DeleteMarkers || `[]`)}' --output text
}
right_account && echo "OK: account $ACCOUNT_ID with a non-CI identity"
```

## 1. Resource inventory

Every resource type in `infra/*.tf`, and everything created outside Terraform. "Managed by" says how the
resource is removed. The recurring cost is the cost of leaving the resource in place. Pricing was taken
from the official AWS pages on 2026-12-09. S3 prices were not verified.

| Resource | Discovery | Ownership evidence | Managed by | Recurring cost? | Deletion dependencies | Removal | Verification |
|---|---|---|---|---|---|---|---|
| `aws_s3_bucket` `site`: `wtfa-site-<ACCOUNT_ID>-us-west-2` | `terragrunt --working-dir infra output website_bucket`; `aws s3api list-buckets` | Name has the account ID; tag `Project=wtfa-site`; it is the distribution's only origin | Terraform (`prevent_destroy`, `force_destroy = false`) | Yes, storage and requests (about 45 KB; negligible) | Must be empty of **all** versions, delete markers and uploads; the distribution goes first | §3: `empty_bucket`, then destroy plan | `aws s3api head-bucket` returns 404 |
| Website objects, noncurrent versions, delete markers, multipart uploads | `aws s3api list-object-versions` / `list-multipart-uploads` on the site bucket | `deploy-manifest.json` revision equals a commit of this repo | `publish.py` (not in state) | Yes, storage (noncurrent versions expire after 30 days) | None | §3.4 `empty_bucket "$SITE_BUCKET"` | `empty_bucket` prints 0 versions and 0 delete markers |
| `aws_s3_bucket_ownership_controls`, `aws_s3_bucket_public_access_block`, `aws_s3_bucket_server_side_encryption_configuration`, `aws_s3_bucket_versioning`, `aws_s3_bucket_lifecycle_configuration` | `terragrunt --working-dir infra state list` | Attached to the site bucket | Terraform | No | None (they are removed before the bucket) | §3 destroy plan | They go with the bucket |
| `aws_s3_bucket_policy` (CloudFront read via OAC, TLS only) | `aws s3api get-bucket-policy --bucket "$SITE_BUCKET"` | `AWS:SourceArn` is the WTFA distribution | Terraform | No | References the distribution, so it is removed before it | §3 destroy plan | Goes with the bucket |
| `aws_cloudfront_distribution` (aliases `wtfa.bermanoc.net`, `ltfa.bermanoc.net`) | `terragrunt --working-dir infra output distribution_id`; `aws cloudfront list-distributions` alias match | Aliases are the two hostnames; origin is the site bucket; comment mentions WTFA | Terraform (`prevent_destroy`) | Usage only (requests, transfer), inside the free tier at this traffic | Route 53 aliases and the bucket policy go first; Terraform disables it, waits, then deletes it | §3 destroy plan | No distribution has the alias (§8) |
| `aws_cloudfront_origin_access_control` `wtfa-site-<ACCOUNT_ID>` | `terragrunt --working-dir infra output origin_access_control_id`; `list-origin-access-controls` | Exact name; used only by the WTFA distribution | Terraform | No | Distribution deleted first | §3 destroy plan | §8 name query is empty |
| `aws_cloudfront_cache_policy` `wtfa-site-<ACCOUNT_ID>` | `terragrunt --working-dir infra output cache_policy_id`; `list-cache-policies --type custom` | Exact name; used only by the WTFA distribution | Terraform | No | Distribution deleted first | §3 destroy plan | §8 name query is empty |
| `aws_cloudfront_response_headers_policy` `wtfa-site-<ACCOUNT_ID>` | `terragrunt --working-dir infra output response_headers_policy_id`; `list-response-headers-policies --type custom` | Exact name; used only by the WTFA distribution | Terraform | No | Distribution deleted first | §3 destroy plan | §8 name query is empty |
| `aws_cloudfront_function` `wtfa-site-<ACCOUNT_ID>` (redirect for `ltfa.bermanoc.net`) | `aws cloudfront list-functions` | Exact name; associated only with the WTFA distribution | Terraform | Only invocations beyond 2 million a month | Distribution deleted first | §3 destroy plan | §8 name query is empty |
| `aws_acm_certificate` (us-east-1, `wtfa.bermanoc.net` and `ltfa.bermanoc.net`) | `terragrunt --working-dir infra output certificate_arn`; `aws acm list-certificates --region us-east-1` | Domain is `wtfa.bermanoc.net`, the only other name `ltfa.bermanoc.net`; `InUseBy` is only the WTFA distribution | Terraform | No (public certificate) | `InUseBy` must be empty, so the distribution is deleted first | §3 destroy plan | No certificate for the hostname (§8) |
| `aws_acm_certificate_validation` | `terragrunt --working-dir infra state list` | Logical resource; it has no AWS object | Terraform | No | None | Removed from state by §3 | Not in `terragrunt --working-dir infra state list` |
| `aws_route53_record` `site["A"]`, `site["AAAA"]` (alias to CloudFront) | `list-resource-record-sets` in `<ZONE_ID>` | Name is exactly the hostname; alias target is the WTFA distribution domain | Terraform (`allow_overwrite = false`) | No (alias queries to CloudFront are free) | None; removed first | §3 destroy plan | No record under the hostname (§8) |
| `aws_route53_record` `redirect["A"]`, `redirect["AAAA"]` (alias to CloudFront, `ltfa.bermanoc.net`) | `list-resource-record-sets` in `<ZONE_ID>` | Name is exactly `ltfa.bermanoc.net`; alias target is the WTFA distribution domain | Terraform (`allow_overwrite = false`) | No | None; removed first | §3 destroy plan | No record under the name (§8) |
| `aws_route53_record` `certificate_redirect` (ACM validation `CNAME _<hash>.ltfa.bermanoc.net`) | Same | `_`-prefixed name under `ltfa.bermanoc.net` | Terraform (`prevent_destroy`) | No | Removed before the certificate | §3 destroy plan | Same |
| `aws_route53_record` `certificate` (ACM validation `CNAME _<hash>.wtfa.bermanoc.net`) | Same | `_`-prefixed name under the hostname; its value matches the certificate's `DomainValidationOptions` | Terraform (`prevent_destroy`) | No | Removed after validation and before the certificate | §3 destroy plan | Same |
| State bucket `wtfa-tfstate-<ACCOUNT_ID>-us-west-2` and its bucket policy | `aws s3api list-buckets`; `get-bucket-tagging` | Tags `Project=wtfa-site`, `Purpose=terraform-state`, `ManagedBy=bootstrap-state.sh` | `scripts/bootstrap-state.sh` (outside Terraform) | Yes, storage (KBs; negligible) | **Last.** Terraform state must be empty and backed up. `DenyStateDeletion` blocks deleting versions and the bucket until the policy is removed | §4.4 | `head-bucket` returns 404 |
| State objects: `wtfa-site/production.tfstate` (all versions), `.tflock` | `list-object-versions --prefix wtfa-site/` | Key and bucket | Terraform backend | In the bucket's storage | Back up first (§2.5) | §4.4 `empty_bucket "$STATE_BUCKET"` | Gone with the bucket |
| IAM role `wtfa-site-github-plan` and its inline policies (`wtfa-site-plan-bootstrap` until pinned, then `wtfa-site-plan`; either or both may exist) | `aws iam get-role`; `list-role-policies` | Trust names environment `production-plan` of this repo (immutable `repo:OWNER@ID/REPO@ID` subject) | Manual (`iam/README.md`) | No | None | §4.1 | `get-role` returns NoSuchEntity |
| IAM role `wtfa-site-github-deploy` (infrastructure role) and its inline policies (`wtfa-site-deploy-bootstrap` until pinned, then `wtfa-site-deploy`; either or both may exist) | Same | Trust names environment `production` of this repo | Manual | No | None | §4.1 | Same |
| IAM role `wtfa-site-github-stats` and its inline policy `wtfa-site-stats` (exists only if the owner created it: [website-statistics.md](website-statistics.md#owner-only-steps)); environment `site-stats`; branch `site-stats` | `aws iam get-role --role-name wtfa-site-github-stats` | Trust names environment `site-stats` of this repo; tag `Project=wtfa-site` | Manual ([website-statistics.md](website-statistics.md#owner-only-steps)) | No | Inline policy first | `aws iam delete-role-policy`, then `aws iam delete-role`; delete the environment and branch in GitHub | `get-role` returns NoSuchEntity |
| IAM role `wtfa-site-github-publish` (publisher role) and its inline policy `wtfa-site-publish` (may not exist if the owner never created it) | Same | Trust names environment `production-publish` of this repo; tag `Project=wtfa-site` | Manual (`iam/README.md`) | No | None | §4.1 | Same |
| IAM users or access keys (none expected; the access-key fallback was removed) | `aws iam list-users`; inventory `iam-user` | A name with `wtfa`/`wintelefluxana`; CloudTrail | Manual | No | Keys, policies, groups, login profile go first | §4.1 (only if found) | Inventory has no `iam-user` |
| GitHub OIDC provider `token.actions.githubusercontent.com` | `aws iam list-open-id-connect-providers` | Created for this project on 2026-12-09. Remove it only if no role outside `wtfa-site-*` (the plan, infrastructure and publisher roles) trusts it | Manual | No | The roles are deleted first | §4.2 (conditional) | Decision recorded (§8) |
| AWS Budget (suggested name `wtfa-site-monthly`; none at the time of writing) | `aws budgets describe-budgets` | Name, and the owner's own record | Manual | No (Budgets monitoring is free) | None; keep it until the billing check in §8 if you want alerts | §4.3 | No budget with `wtfa` in its name |
| CloudWatch log groups and alarms (none by default; CloudFront logging is off, Trivy exception AWS-0010) | `describe-log-groups` / `describe-alarms` with prefix `wtfa`, in us-west-2 and us-east-1 | Name and creation event | Manual | Yes if any exist | None | §4.3 | Empty queries |
| Leftovers from failed or interrupted deploys (a duplicate certificate, a distribution or bucket that is not in state, records without state) | §5 | Alias, domain, origin, CloudTrail session `wtfa-deploy-*`, historical state | None (orphans) | Depends | Same as the Terraform type | §6 import-and-destroy, or the manual commands in §6.2 | Inventory `resources: []` |
| GitHub environments `production-plan`, `production`, `production-publish` and their variables (`AWS_PLAN_ROLE_ARN`, `AWS_ROLE_ARN`, `AWS_PUBLISH_ROLE_ARN`, and the shared settings) | `gh api "repos/$REPO/environments"`; `gh variable list` | This repository | Manual (GitHub settings) | No | Delete after the roles, so no run can start | §7 | §8 environments query is empty |
| Local files: state backups, plans, inventories, rendered IAM policies (outside the repo) | `ls "$WORK"`, render `--out` directory | You created them | You | No | Keep until §8 passes | Encrypt the state backup, delete the rest | - |

## 2. Pre-decommission checklist

### 2.1 Identity, regions, zone

```bash
aws sts get-caller-identity                                    # Account must be <ACCOUNT_ID>; Arn is your admin
right_account
aws route53 list-hosted-zones-by-name --dns-name bermanoc.net --max-items 5 \
  --query "HostedZones[?Name=='bermanoc.net.'].[Id,Config.PrivateZone,ResourceRecordSetCount]" --output text
aws route53 get-hosted-zone --id "$ZONE_ID" \
  --query '{name: HostedZone.Name, private: HostedZone.Config.PrivateZone, ns: DelegationSet.NameServers}'
# Expect name bermanoc.net., private false, and name servers. Snapshot the whole zone for the §8 diff:
aws route53 list-resource-record-sets --hosted-zone-id "$ZONE_ID" --output json > "$WORK/zone-before.json"
```

The website bucket and state bucket are in us-west-2. The ACM certificate is in us-east-1. CloudFront,
IAM, Route 53 and Budgets are global (CloudTrail records them in us-east-1).

### 2.2 Disable automated deployments, prove nothing is running

```bash
gh workflow disable "Manage production website" -R "$REPO"     # stops plan, apply and publish runs
gh workflow list -R "$REPO" --all                               # "Manage production website" shows disabled_manually
gh run list -R "$REPO" --workflow deploy.yml --limit 20 \
  --json databaseId,status,createdAt --jq '.[] | select(.status != "completed")'   # expect no output
aws s3api head-object --bucket "$STATE_BUCKET" --key "$STATE_KEY.tflock" \
  --expected-bucket-owner "$ACCOUNT_ID"                         # expect 404 Not Found (no lock)
```

Disabling a workflow does not cancel a run that is already going. If a run is active, wait for it or
cancel it (`gh run cancel <RUN_ID> -R "$REPO"`). If a lock exists with no run and no local process
holding it, see §6.3.

### 2.3 Identifiers, cross-checked from two sources

On a clean checkout of `master`:

```bash
git status --porcelain                                         # expect no output
terragrunt --working-dir infra init                            # root.hcl adds -lockfile=readonly and the backend settings
terragrunt --working-dir infra state list                      # 20 resource addresses + 2 data sources if deployed
terragrunt --working-dir infra output                          # ids only, no secrets

# Distribution: the Terraform output must equal the alias match
terragrunt --working-dir infra output -raw distribution_id; echo
aws cloudfront list-distributions \
  --query "DistributionList.Items[?Aliases.Items && contains(Aliases.Items, '$SITE_HOST')].[Id,ARN,Status,Origins.Items[0].DomainName]" --output text
# Certificate: the Terraform output must equal the ACM domain match, and InUseBy must be only that distribution
terragrunt --working-dir infra output -raw certificate_arn; echo
aws acm list-certificates --region us-east-1 \
  --includes keyTypes=RSA_1024,RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1,EC_secp521r1 \
  --query "CertificateSummaryList[?DomainName=='$SITE_HOST'].[CertificateArn,Status]" --output text
aws acm describe-certificate --region us-east-1 --certificate-arn <CERT_ARN> \
  --query 'Certificate.{sans: SubjectAlternativeNames, status: Status, in_use_by: InUseBy}'
# Records under both hostnames (expect, for each, A + AAAA alias and one _xxx CNAME)
for h in "$SITE_HOST" "$REDIRECT_HOST"; do
  aws route53 list-resource-record-sets --hosted-zone-id "$ZONE_ID" \
    --query "ResourceRecordSets[?Name=='$h.' || ends_with(Name, '.$h.')].[Name,Type,AliasTarget.DNSName]" --output text
done
# The redirect function
aws cloudfront list-functions --query "FunctionList.Items[?Name=='wtfa-site-$ACCOUNT_ID'].[Name,FunctionMetadata.Stage]" --output text
# Buckets and roles
aws s3api list-buckets --query "Buckets[?starts_with(Name, 'wtfa-')].Name" --output text
aws iam list-roles --query "Roles[?starts_with(RoleName, 'wtfa-site-')].[RoleName,Arn]" --output text
# expect wtfa-site-github-plan, wtfa-site-github-deploy and (once created) wtfa-site-github-publish
```

Stop if the two sources disagree, for example if the alias match finds a distribution that Terraform does
not output. That means an orphan or drift: read §5 and §6 first.

### 2.4 Record the inventory

`SUB_PREFIX` is the immutable OIDC subject prefix (`gh api repos/OWNER/REPO/actions/oidc/customization/sub`,
field `sub_claim_prefix`). With it, a role is `confirmed` only when its trust policy names this repository by
its immutable owner and repository IDs and one of its environments (`production-plan`, `production`,
`production-publish`, `site-stats`). A `wtfa-site-` name alone never makes a role this project's, and the
GitHub OIDC provider is preserved whenever any role not proven to be this project's trusts it, or a trust
policy cannot be read. This is a structural reading of the policies, not a full IAM evaluation.

```bash
scripts/inventory-aws.sh --account "$ACCOUNT_ID" --zone-id "$ZONE_ID" --github-sub-prefix "$SUB_PREFIX" --pretty > "$WORK/inventory-before.json"
"$py" -c 'import json,sys; d=json.load(open(sys.argv[1])); [print(r["ownership"].ljust(10), r["type"], r["id"]) for r in d["resources"]]; print("preserve:", [p["id"] for p in d["preserve"]]); print("errors:", d["errors"])' "$WORK/inventory-before.json"
```

The script is read-only: it refuses any operation that is not get, list, describe or head. Every
`uncertain` row needs a manual decision before you delete anything. `errors` must be empty. A section
error means that area was not checked.

### 2.5 Back up state (sensitive)

State holds the full configuration and every resource ID of the stack. Store it **outside the repo**, on
an encrypted disk, and encrypt it (§4.4). **Never commit it.**

```bash
aws s3api list-object-versions --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID" --prefix wtfa-site/ \
  --output json > "$WORK/backup/state-object-versions.json"
aws s3api list-object-versions --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID" --prefix "$STATE_KEY" \
  --query "Versions[?Key=='$STATE_KEY'].[VersionId,LastModified]" --output text | nocr |
while read -r vid lm; do
  aws s3api get-object --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID" --key "$STATE_KEY" \
    --version-id "$vid" "$WORK/backup/state-$vid.json" >/dev/null && echo "saved $vid ($lm)"
done
aws s3 cp "s3://$STATE_BUCKET/$STATE_KEY" "$WORK/backup/current.tfstate"   # 404 if no apply ever wrote state
```

Optional content backup. The site source is in git, but this keeps exactly what was live:
`aws s3 sync "s3://$SITE_BUCKET" "$WORK/backup/site-live/"`.

### 2.6 Checklist

- [ ] Admin identity verified (`right_account`), not a CI role
- [ ] Zone ID verified public `bermanoc.net`; `zone-before.json` saved
- [ ] Deploy workflow disabled; no active run; no `.tflock`
- [ ] Distribution, certificate, records, buckets and roles (plan, infrastructure, publisher) cross-checked
- [ ] `inventory-before.json` reviewed; every `uncertain` item decided
- [ ] State versions backed up outside the repo
- [ ] Destroy plan reviewed (§3.3) **before** emptying the bucket

## 3. Terraform teardown (ordered)

### 3.1 Remove the deletion guards on a local branch

`prevent_destroy` on `aws_s3_bucket.site`, `aws_cloudfront_distribution.site`,
`aws_route53_record.certificate` and `aws_route53_record.certificate_redirect` exists so that no plan, CI run
or accidental change can delete the site's content, its distribution or the records ACM renewal depends on. Removing them is a deliberate local edit.
**Do not commit or push it.** The code on `master` keeps the guards for a future restore.

```bash
git switch master && git pull --ff-only && git switch -c decommission-local
sed -i '/prevent_destroy = true/d' infra/main.tf
git diff --stat                                                # infra/main.tf | 4 ---- (exactly four deletions)
grep -c prevent_destroy infra/main.tf                          # 0
```

Empty `lifecycle {}` blocks are valid (the record blocks keep `ignore_changes`).

### 3.2 Initialise

```bash
right_account
terragrunt --working-dir infra init      # = terraform init -input=false -lockfile=readonly -backend-config=bucket/region
```

Terragrunt reads the five settings from §0.2; in a new shell, run §0.2 first. Use
`terragrunt --working-dir infra init -reconfigure` if init reports a backend change. `TG_NO_AUTO_INIT=true`
means no command initialises on its own: if one reports that init is required, run this step again.

### 3.3 Create and review the destroy plan (outside the repo)

```bash
terragrunt --working-dir infra plan -destroy -out="$WORK/destroy.tfplan"   # root.hcl adds -input=false -lock-timeout=5m
terragrunt --working-dir infra show -json "$WORK/destroy.tfplan" > "$WORK/destroy.json"
"$py" - "$WORK/destroy.json" <<'PY'
import json, sys
EXPECTED = {
    "aws_s3_bucket.site", "aws_s3_bucket_ownership_controls.site", "aws_s3_bucket_public_access_block.site",
    "aws_s3_bucket_server_side_encryption_configuration.site", "aws_s3_bucket_versioning.site",
    "aws_s3_bucket_lifecycle_configuration.site", "aws_s3_bucket_policy.site", "aws_acm_certificate.site",
    "aws_acm_certificate_validation.site", "aws_route53_record.certificate", 'aws_route53_record.site["A"]',
    'aws_route53_record.site["AAAA"]', "aws_cloudfront_origin_access_control.site",
    "aws_route53_record.certificate_redirect", 'aws_route53_record.redirect["A"]',
    'aws_route53_record.redirect["AAAA"]', "aws_cloudfront_function.redirect",
    "aws_cloudfront_cache_policy.site", "aws_cloudfront_response_headers_policy.site",
    "aws_cloudfront_distribution.site",
}
plan = json.load(open(sys.argv[1], encoding="utf-8"))
managed = [r for r in plan.get("resource_changes", []) if r.get("mode") == "managed"]
bad = []
for r in sorted(managed, key=lambda r: r["address"]):
    actions = r["change"]["actions"]
    print(f'{"/".join(actions):8} {r["address"]}')
    if r["address"] not in EXPECTED:
        bad.append(f"unexpected address {r['address']}")
    if actions != ["delete"]:
        bad.append(f"{r['address']}: {actions} is not a plain delete")
missing = sorted(EXPECTED - {r["address"] for r in managed})
if missing:
    print("Not in state (never created, already gone, or an orphan to find in section 5):", *missing, sep="\n  ")
if bad:
    sys.exit("STOP: " + "; ".join(bad))
print(f"OK: {len(managed)} delete(s) of expected addresses and nothing else.")
PY
```

Also read the human-readable plan: `terragrunt --working-dir infra show "$WORK/destroy.tfplan"`. Confirm the
Route 53 records are only the A/AAAA and `_…` CNAME records of `wtfa.bermanoc.net` and `ltfa.bermanoc.net`.
Confirm the distribution has the WTFA aliases and the bucket is `$SITE_BUCKET`. A full deployment shows
**20 deletes**.

### 3.4 Empty the website bucket (the site goes offline here)

Versioning is on and `force_destroy = false`, so S3 refuses `DeleteBucket` until every version, delete
marker and multipart upload is gone. From this point the site serves errors. That is expected.

```bash
empty_bucket "$SITE_BUCKET"                                    # type the bucket name; ends with 0 / 0
```

### 3.5 Apply the reviewed destroy plan

```bash
right_account && confirm "destroy $SITE_HOST" && \
  terragrunt --working-dir infra apply "$WORK/destroy.tfplan"   # root.hcl adds -input=false -lock-timeout=5m
terragrunt --working-dir infra state list                      # expect no output
```

The order comes from dependencies:

1. The Route 53 `A`/`AAAA` aliases of both names go first (seconds).
2. Then the bucket policy.
3. Then the CloudFront distribution: disable, wait until Deployed, delete. Expect **5-20+ minutes** for
   this step. It dominates the run.
4. Then the OAC, cache policy, response headers policy, function and the certificate validation (state only).
5. Then the validation `CNAME`s, which reference the certificate.
6. Then the ACM certificate. It must no longer be `InUseBy` the distribution.
7. Then the bucket configuration resources, and the bucket last.

If a step fails, Terraform has already removed whatever it destroyed from state. Re-run 3.3 and 3.5: the
new plan contains only what is left, so the procedure can resume. **Never use `terragrunt state rm` (or `terraform state rm`) to make
a failure look like success.** That hides a live, billable resource from every later step.

| Failure | Meaning | Recovery |
|---|---|---|
| CloudFront delete timed out or `DistributionNotDisabled` | Still propagating | `aws cloudfront wait distribution-deployed --id <DISTRIBUTION_ID>` (repeat if the waiter gives up), then plan and apply again |
| `OriginAccessControlInUse` / `CachePolicyInUse` / `ResponseHeadersPolicyInUse` | The distribution still exists | As above |
| ACM `ResourceInUseException` | `InUseBy` still lists the distribution; it is not fully deleted yet | Check `describe-certificate ... --query Certificate.InUseBy`; wait, then plan and apply again |
| S3 `BucketNotEmpty` | Versions or delete markers remain | `empty_bucket "$SITE_BUCKET"`, then plan and apply again |
| `AccessDenied` | Wrong identity, an SCP or a permissions boundary | `right_account`; use a real admin; never use a CI role |
| Saved plan is stale | State changed since the plan | Create and review a new plan (3.3) |

After success, delete the plan files and the local branch. The guards stay on `master`.

```bash
rm -f "$WORK/destroy.tfplan" "$WORK/destroy.json"
git checkout -- infra/main.tf && git switch master && git branch -D decommission-local
```

## 4. Resources outside Terraform

Run §5 (orphan discovery) before this section, and finish 4.1-4.3 before 4.4.

### 4.1 IAM roles (admin identity, independent of these roles)

Deleting the roles revokes all CI access. Sessions already issued expire on their own, after at most
1800 s (plan and publish) or 3600 s (deploy).

```bash
for role in wtfa-site-github-plan wtfa-site-github-deploy wtfa-site-github-publish; do
  echo "== $role"
  aws iam get-role --role-name "$role" --query 'Role.[Arn,AssumeRolePolicyDocument]' --output json || continue
  aws iam list-role-policies --role-name "$role" --output text
  aws iam list-attached-role-policies --role-name "$role" --output text
  aws iam list-instance-profiles-for-role --role-name "$role" --query 'InstanceProfiles[].InstanceProfileName' --output text
done
```

Before deleting, confirm the trust policy names `token.actions.githubusercontent.com` and an
`...wintelefluxana-infra@...:environment:production`, `...:production-plan` or `...:production-publish`
subject. Expected inline policies: `wtfa-site-plan-bootstrap` and/or `wtfa-site-plan` on the plan role,
`wtfa-site-deploy-bootstrap` and/or `wtfa-site-deploy` on the deploy role (the bootstrap ones remain if
the pin step was never done), and `wtfa-site-publish` on the publisher role (`NoSuchEntity` for that role
just means it was never created). No attached policies are expected. `delete_role` deletes **every** inline policy the role has, whatever its
name, then detaches managed policies, then deletes the role. Then, for each role:

```bash
delete_role() {
  local role="$1" p
  case "$role" in
    wtfa-site-github-plan|wtfa-site-github-deploy|wtfa-site-github-publish) ;;
    *) echo "Refusing $role" >&2; return 1 ;;
  esac
  aws iam get-role --role-name "$role" >/dev/null || { echo "$role does not exist; nothing to do."; return 0; }
  right_account && confirm "$role" || return 1
  for p in $(aws iam list-role-policies --role-name "$role" --query 'PolicyNames[]' --output text | nocr); do
    aws iam delete-role-policy --role-name "$role" --policy-name "$p" && echo "deleted inline $p"
  done
  for p in $(aws iam list-attached-role-policies --role-name "$role" --query 'AttachedPolicies[].PolicyArn' --output text | nocr); do
    aws iam detach-role-policy --role-name "$role" --policy-arn "$p" && echo "detached $p"
  done
  aws iam delete-role --role-name "$role" && echo "deleted role $role"
}
delete_role wtfa-site-github-plan
delete_role wtfa-site-github-deploy
delete_role wtfa-site-github-publish
```

Detaching a customer-managed policy does not delete it. If a policy was created only for these roles
(`aws iam get-policy` shows `AttachmentCount: 0`, and its name or CloudTrail ties it to WTFA), delete it
with `aws iam delete-policy` after deleting its non-default versions. If the inventory found IAM users
(none are expected), delete each one's access keys (`list-access-keys`/`delete-access-key`), inline and
attached policies, groups and login profile, then `delete-user`. Do this only after you have proved the
user is WTFA's (CloudTrail, creation date).

### 4.2 GitHub OIDC provider (only if exclusive)

```bash
aws iam list-roles \
  --query "Roles[?contains(to_string(AssumeRolePolicyDocument), 'token.actions.githubusercontent.com')].RoleName" --output text
```

Ignore the project's own `wtfa-site-github-plan`, `wtfa-site-github-deploy` and `wtfa-site-github-publish`
(they should already be deleted by 4.1).

- **Any other output** (roles outside `wtfa-site-*` trust it): the provider is shared. **Preserve** it and record the role names
  in your decommission notes.
- **No output:** it served only this project, which matches its 2026-12-09 creation. It costs nothing,
  but removing it shrinks the attack surface:

```bash
OIDC_ARN="arn:aws:iam::${ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"
right_account && confirm "$OIDC_ARN" && aws iam delete-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN"
```

If other repositories in this account may still be set up to use it later, keep it. Recreating it is
cheap. Write the decision down either way.

### 4.3 Budget, logs, alarms

```bash
aws budgets describe-budgets --account-id "$ACCOUNT_ID" --query 'Budgets[].BudgetName' --output text
right_account && confirm wtfa-site-monthly && \
  aws budgets delete-budget --account-id "$ACCOUNT_ID" --budget-name wtfa-site-monthly      # only if it exists
for r in "$REGION" us-east-1; do
  aws logs describe-log-groups --region "$r" --log-group-name-prefix wtfa --query 'logGroups[].logGroupName' --output text
  aws cloudwatch describe-alarms --region "$r" --alarm-name-prefix wtfa --query 'MetricAlarms[].AlarmName' --output text
done
```

You can keep the budget until the §8 billing check if you want alerts, then delete it. It is free. Delete
any log group or alarm found only after confirming it belongs to WTFA, one by one
(`aws logs delete-log-group --log-group-name <NAME>`, `aws cloudwatch delete-alarms --alarm-names <NAME>`).
If an SNS topic was created for budget alerts, delete it too.

### 4.4 State bucket (last AWS resource)

```bash
terragrunt --working-dir infra state list                      # must print nothing
gh run list -R "$REPO" --workflow deploy.yml --limit 5 --json status --jq '.[].status'   # all completed
aws s3api head-object --bucket "$STATE_BUCKET" --key "$STATE_KEY.tflock" --expected-bucket-owner "$ACCOUNT_ID"  # 404
# Refresh the backup with the final (empty) state and the full version list
aws s3 cp "s3://$STATE_BUCKET/$STATE_KEY" "$WORK/backup/final.tfstate"     # 404 if no apply ever wrote state
aws s3api list-object-versions --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID" --output json \
  > "$WORK/backup/state-bucket-versions-final.json"
# Encrypt the backup, check it decrypts, then remove the plaintext
tar -C "$WORK" -czf - backup | gpg --symmetric --cipher-algo AES256 -o "$WORK/wtfa-state-backup.tar.gz.gpg"
gpg -d "$WORK/wtfa-state-backup.tar.gz.gpg" | tar -tzf - | head
rm -rf "$WORK/backup"
```

The bucket policy may contain `DenyStateDeletion`. That statement denies `s3:DeleteObjectVersion` and
`s3:DeleteBucket` to **every** principal, admins included. Remove the policy first:

```bash
aws s3api get-bucket-policy --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID" --query Policy --output text
right_account && confirm "$STATE_BUCKET" && \
  aws s3api delete-bucket-policy --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID"
empty_bucket "$STATE_BUCKET"                                   # all state versions, delete markers, .tflock, uploads
right_account && confirm "$STATE_BUCKET" && \
  aws s3api delete-bucket --bucket "$STATE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID" --region "$REGION"
```

If `delete-bucket-policy` itself is denied, the account root user can always remove a bucket policy.

## 5. Orphan discovery (read-only, independent of state)

No single AWS API lists everything. Combine these sources. **Never delete something because its name
contains `wtfa`.** Use §6.2 only after you have proved ownership.

```bash
# 1. Inventory script (S3, CloudFront, ACM, Route 53, IAM, OIDC, Budgets, CloudWatch, CloudFormation, tags)
scripts/inventory-aws.sh --account "$ACCOUNT_ID" --zone-id "$ZONE_ID" --github-sub-prefix "$SUB_PREFIX" --pretty > "$WORK/inventory-orphans.json"

# 2. Tag API (covers only taggable, supported resource types; untagged leftovers are not listed)
for r in "$REGION" us-east-1; do
  aws resourcegroupstaggingapi get-resources --region "$r" --tag-filters Key=Project,Values=wtfa-site \
    --query 'ResourceTagMappingList[].ResourceARN' --output text
done

# 3. Hostname associations: §2.3 alias / ACM domain / Route 53 queries. Also any certificate whose SANs include the host:
aws acm list-certificates --region us-east-1 \
  --includes keyTypes=RSA_1024,RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1,EC_secp521r1 \
  --query "CertificateSummaryList[?contains(SubjectAlternativeNameSummaries || \`[]\`, '$SITE_HOST')].[CertificateArn,Status,InUse]" --output text

# 4. CloudTrail event history (last 90 days only; global services log to us-east-1)
start="$(date -u -d '-90 days' +%Y-%m-%dT%H:%M:%SZ)"
for spec in us-east-1:CreateDistribution us-east-1:CreateOriginAccessControl us-east-1:CreateCachePolicy \
            us-east-1:CreateResponseHeadersPolicy us-east-1:RequestCertificate us-east-1:ChangeResourceRecordSets \
            us-east-1:CreateRole us-east-1:PutRolePolicy us-east-1:CreateUser us-east-1:CreateAccessKey \
            us-east-1:CreateOpenIDConnectProvider us-east-1:CreateBudget us-east-1:CreateBucket "$REGION:CreateBucket"; do
  r="${spec%%:*}"; e="${spec#*:}"
  echo "== $e ($r)"
  aws cloudtrail lookup-events --region "$r" --start-time "$start" \
    --lookup-attributes AttributeKey=EventName,AttributeValue="$e" \
    --query 'Events[].[EventTime,Username,join(`,`, Resources[].ResourceName || `[]`)]' --output text
done > "$WORK/cloudtrail-creates.txt"
grep -E 'wtfa-(deploy|plan|publish)-|wtfa|<ADMIN_USER_OR_SESSION>' "$WORK/cloudtrail-creates.txt"
```

CI sessions are named `wtfa-plan-<run_id>-<attempt>`, `wtfa-deploy-<run_id>-<attempt>` (infrastructure)
and `wtfa-publish-<run_id>-<attempt>` (website objects and invalidations only), and that name is the
`Username` in CloudTrail; the first deployment also runs in CI, as a `wtfa-deploy-*` session. The state
bucket bootstrap, the one-time IAM grant, the pin step, the creation of the publisher role and any local
fallback deployment show your admin user or session name. For any event that interests you, read the full event (`lookup-events ... --query 'Events[].CloudTrailEvent'`)
to get the created resource ID, then check whether it still exists.

```bash
# 5. Historical state versions (decrypt the backup to a temp dir if already encrypted; keep it outside the repo)
for f in "$WORK"/backup/state-*.json; do
  echo "== $f"
  "$py" -c 'import json,sys
s = json.load(open(sys.argv[1], encoding="utf-8"))
for r in s.get("resources", []):
    if r.get("mode") == "managed":
        for i in r.get("instances", []):
            print("  ", r["type"], r["name"], i.get("index_key", ""), i.get("attributes", {}).get("id"))' "$f"
done
```

An older state version may list a resource that a later apply lost, for example after an interrupted
replacement. Check each ID it lists against AWS.

Investigate these by hand: anything marked `uncertain` or `likely`; `tagged-resource` rows; extra ACM
certificates for the hostname (a `create_before_destroy` replacement or a retried first apply);
distributions whose origin is the site bucket but which have no alias; CloudFormation stacks named
`wtfa`; resources that CloudTrail shows were created more than 90 days ago (no history: use dates and
historical state).

## 6. Partial failure recovery

### 6.1 Missing or corrupt state

**Symptoms:** `terragrunt --working-dir infra state list` is empty or fails although resources exist, or state shows an
unexpected lineage.

1. Make sure no run or process holds the lock (§2.2).
2. Pick the last good version from `state-object-versions.json` or `aws s3api list-object-versions`. Inspect
   it with `terragrunt --working-dir infra show -json "$WORK/backup/state-<VERSION_ID>.json"` (`$WORK` is an
   absolute path; running in `infra` gives `show` the initialised providers it needs for JSON output).
3. Restore it as the current version:
   `terragrunt --working-dir infra state push -force "$WORK/backup/state-<VERSION_ID>.json"`. `-force` overrides the
   serial/lineage check, so this is deliberate.
4. Run `terragrunt --working-dir infra plan -refresh-only -out="$WORK/refresh.tfplan"` and read it. Apply
   it (`confirm refresh-only && terragrunt --working-dir infra apply "$WORK/refresh.tfplan"`) only if it only
   drops or refreshes resources you know about. (root.hcl adds `-input=false` to every apply, so an apply
   without a saved plan cannot ask for confirmation; always apply a reviewed plan file.)
5. If no good version exists, rebuild the inventory from AWS (§5). Then either **import into a fresh local
   state** (6.2) after verifying each resource, or delete manually (6.2) after proving ownership.

If a **local** apply could not save state, Terraform writes `errored.tfstate` in `infra/`. Push it with
`terragrunt --working-dir infra state push errored.tfstate`. Never commit it.

### 6.2 Resources not in state (failed first deployment, lost state)

**Symptoms:** a re-apply fails with `CNAMEAlreadyExists`, `BucketAlreadyOwnedByYou`, or "record already
exists" (`allow_overwrite = false`); or §5 finds resources that `terragrunt --working-dir infra state list` does not.

**Preferred: import into a throw-away local state, then destroy with the §3 checks.**

```bash
mkdir -p "$WORK/rebuild"
cp infra/*.tf infra/*.tftpl infra/.terraform.lock.hcl "$WORK/rebuild/"
sed -i '/prevent_destroy = true/d' "$WORK/rebuild/main.tf"
cat > "$WORK/rebuild/backend_override.tf" <<'EOF'
terraform {
  backend "local" {
    path = "rebuild.tfstate"
  }
}
EOF
# Stand-alone Terragrunt unit: same inputs from the §0.2 settings, but it does NOT include root.hcl, so no S3
# backend settings are added and nothing here touches the production state.
cat > "$WORK/rebuild/terragrunt.hcl" <<'EOF'
inputs = {
  aws_account_id = get_env("AWS_ACCOUNT_ID")
  aws_region     = get_env("AWS_REGION")
  hosted_zone_id = get_env("ROUTE53_ZONE_ID")
}
EOF
terragrunt --working-dir "$WORK/rebuild" init -input=false -lockfile=readonly
# Import ONLY resources whose ownership is proven. ID formats:
tfi() { terragrunt --working-dir "$WORK/rebuild" import -input=false "$@"; }
tfi aws_s3_bucket.site "$SITE_BUCKET"
for t in aws_s3_bucket_ownership_controls aws_s3_bucket_public_access_block \
         aws_s3_bucket_server_side_encryption_configuration aws_s3_bucket_versioning \
         aws_s3_bucket_lifecycle_configuration aws_s3_bucket_policy; do tfi "$t.site" "$SITE_BUCKET"; done
tfi aws_cloudfront_distribution.site <DISTRIBUTION_ID>
tfi aws_cloudfront_origin_access_control.site <OAC_ID>
tfi aws_cloudfront_cache_policy.site <CACHE_POLICY_ID>
tfi aws_cloudfront_response_headers_policy.site <RESPONSE_HEADERS_POLICY_ID>
tfi aws_acm_certificate.site <CERT_ARN>
tfi 'aws_route53_record.site["A"]'    "${ZONE_ID}_${SITE_HOST}_A"
tfi 'aws_route53_record.site["AAAA"]' "${ZONE_ID}_${SITE_HOST}_AAAA"
tfi aws_route53_record.certificate    "${ZONE_ID}__<HASH>.${SITE_HOST}_CNAME"
tfi aws_cloudfront_function.redirect  "wtfa-site-${ACCOUNT_ID}"
tfi 'aws_route53_record.redirect["A"]'    "${ZONE_ID}_${REDIRECT_HOST}_A"
tfi 'aws_route53_record.redirect["AAAA"]' "${ZONE_ID}_${REDIRECT_HOST}_AAAA"
tfi aws_route53_record.certificate_redirect "${ZONE_ID}__<HASH>.${REDIRECT_HOST}_CNAME"
# aws_acm_certificate_validation is not importable and has no AWS object; skip it.
```

Then run §3.3 with `--working-dir "$WORK/rebuild"` instead of `--working-dir infra`. Missing addresses are
expected here. Then run §3.4, then §3.5 with the rebuild directory (add `-input=false` to its apply: this unit
does not include root.hcl). Delete `$WORK/rebuild` afterwards; its state is sensitive.

**Manual fallback, one resource at a time, after proving ownership.** Run these in dependency order:
records, distribution, policies, certificate, bucket.

```bash
# Route 53: build a DELETE batch from the exact live records under both hostnames, review it, apply it
aws route53 list-resource-record-sets --hosted-zone-id "$ZONE_ID" --output json \
  --query "ResourceRecordSets[?Name=='$SITE_HOST.' || ends_with(Name, '.$SITE_HOST.') || Name=='$REDIRECT_HOST.' || ends_with(Name, '.$REDIRECT_HOST.')]" \
  > "$WORK/wtfa-records.json"
"$py" - "$WORK/wtfa-records.json" "$WORK/delete-records.json" "$SITE_HOST" "$REDIRECT_HOST" <<'PY'
import json, sys
recs, hosts = json.load(open(sys.argv[1])), [h + "." for h in sys.argv[3:]]
ok = [r for r in recs if any((r["Name"] == host and r["Type"] in ("A", "AAAA") and "AliasTarget" in r)
      or (r["Name"].startswith("_") and r["Name"].endswith("." + host) and r["Type"] == "CNAME") for host in hosts)]
for r in recs:
    print("DELETE" if r in ok else "SKIP  ", r["Name"], r["Type"])
json.dump({"Comment": "WTFA decommission", "Changes": [{"Action": "DELETE", "ResourceRecordSet": r} for r in ok]},
          open(sys.argv[2], "w"))
PY
right_account && confirm "delete records under $SITE_HOST" && \
  (cd "$WORK" && aws route53 change-resource-record-sets --hosted-zone-id "$ZONE_ID" --change-batch file://delete-records.json)

# CloudFront: disable, wait, delete (DIST must have exactly the WTFA alias)
DIST=<DISTRIBUTION_ID>
aws cloudfront get-distribution-config --id "$DIST" --output json > "$WORK/dist.json"
"$py" - "$WORK/dist.json" "$WORK/dist-disabled.json" "$SITE_HOST" "$REDIRECT_HOST" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); c = d["DistributionConfig"]
aliases = set(c["Aliases"].get("Items") or [])
assert sys.argv[3] in aliases and aliases <= set(sys.argv[3:]), f"alias mismatch: {c['Aliases']}"
c["Enabled"] = False
json.dump(c, open(sys.argv[2], "w")); print("ETag", d["ETag"])
PY
right_account && confirm "$DIST" && (cd "$WORK" && aws cloudfront update-distribution --id "$DIST" \
  --if-match "$(aws cloudfront get-distribution-config --id "$DIST" --query ETag --output text | nocr)" \
  --distribution-config file://dist-disabled.json >/dev/null)
aws cloudfront wait distribution-deployed --id "$DIST"          # repeat if it gives up
right_account && confirm "$DIST" && aws cloudfront delete-distribution --id "$DIST" \
  --if-match "$(aws cloudfront get-distribution --id "$DIST" --query ETag --output text | nocr)"

# OAC / cache policy / response headers policy (names wtfa-site-<ACCOUNT_ID>), after the distribution is gone
right_account && confirm <OAC_ID> && aws cloudfront delete-origin-access-control --id <OAC_ID> \
  --if-match "$(aws cloudfront get-origin-access-control --id <OAC_ID> --query ETag --output text | nocr)"
right_account && confirm <CACHE_POLICY_ID> && aws cloudfront delete-cache-policy --id <CACHE_POLICY_ID> \
  --if-match "$(aws cloudfront get-cache-policy --id <CACHE_POLICY_ID> --query ETag --output text | nocr)"
right_account && confirm <RESPONSE_HEADERS_POLICY_ID> && aws cloudfront delete-response-headers-policy --id <RESPONSE_HEADERS_POLICY_ID> \
  --if-match "$(aws cloudfront get-response-headers-policy --id <RESPONSE_HEADERS_POLICY_ID> --query ETag --output text | nocr)"

# Redirect function, after the distribution is gone
right_account && confirm "wtfa-site-$ACCOUNT_ID" && aws cloudfront delete-function --name "wtfa-site-$ACCOUNT_ID" \
  --if-match "$(aws cloudfront describe-function --name "wtfa-site-$ACCOUNT_ID" --query ETag --output text | nocr)"

# Certificate (InUseBy must be empty)
right_account && confirm <CERT_ARN> && aws acm delete-certificate --region us-east-1 --certificate-arn <CERT_ARN>

# Website bucket
empty_bucket "$SITE_BUCKET"
right_account && confirm "$SITE_BUCKET" && aws s3api delete-bucket --bucket "$SITE_BUCKET" --expected-bucket-owner "$ACCOUNT_ID"
```

### 6.3 Stale lock

**Symptom:** `Error acquiring the state lock`, and the message includes the lock ID.

1. Confirm no workflow run is active (§2.2) and no local `terragrunt` or `terraform` process is running on any machine you
   use.
2. Read the lock: `aws s3 cp "s3://$STATE_BUCKET/$STATE_KEY.tflock" -`. It shows `ID`, `Who` and `Created`.
3. Release it: `terragrunt --working-dir infra force-unlock <LOCK_ID>` (it asks for confirmation; answer `yes`). Fallback:
   `aws s3api delete-object --bucket "$STATE_BUCKET" --key "$STATE_KEY.tflock" --expected-bucket-owner "$ACCOUNT_ID"`.
   On a versioned bucket this adds a delete marker, which `DenyStateDeletion` allows.

### 6.4 Interrupted destroy, slow CloudFront, certificate still in use, buckets with versions, AccessDenied

These are covered by the §3.5 table. The rule is always the same: fix the cause, then make a **new** plan,
review it, and apply it. State already reflects what was destroyed.

### 6.5 Deleted resources still in state

**Symptom:** a plan tries to act on something already removed by hand. Run
`terragrunt --working-dir infra plan -refresh-only -out="$WORK/refresh.tfplan"`, check that it only drops
the vanished resources, then `confirm refresh-only && terragrunt --working-dir infra apply "$WORK/refresh.tfplan"`.
Do not run `state rm` blindly.

### 6.6 Resources already removed earlier

Every step can be re-run. A destroy plan refreshes first, so resources that no longer exist drop out of
it. The `aws` checks return NotFound or empty output. `empty_bucket` on an empty bucket prints 0 / 0.

## 7. GitHub cleanup (keep code, history, issues, PRs)

Never touch `Berman510/wintelefluxana`.

```bash
gh workflow disable "Manage production website" -R "$REPO"      # if not already done in 2.2
for env in production production-plan production-publish; do
  echo "== $env"; gh variable list -R "$REPO" --env "$env"; gh secret list -R "$REPO" --env "$env"
done
gh variable list -R "$REPO"; gh secret list -R "$REPO"           # secrets: expect none anywhere

confirm "delete variables" && for env in production production-plan production-publish; do
  for v in $(gh variable list -R "$REPO" --env "$env" --json name --jq '.[].name' | nocr); do
    gh variable delete "$v" -R "$REPO" --env "$env"
  done
done
# Repository-level copies, if any (AWS_ACCOUNT_ID, AWS_REGION, TF_STATE_BUCKET, TF_STATE_REGION, ROUTE53_ZONE_ID, AWS_ROLE_ARN, AWS_PLAN_ROLE_ARN, AWS_PUBLISH_ROLE_ARN):
# gh variable delete <NAME> -R "$REPO"

for env in production production-plan production-publish; do
  confirm "$env" && gh api -X DELETE "repos/$REPO/environments/$env"
done
gh api "repos/$REPO/environments" --jq '.environments[].name'   # expect no output
```

Leave the CI workflow (`validate`) enabled while the repository still takes pull requests, because the
`master` ruleset requires that check. To make the change visible in the code, open a PR that removes
`.github/workflows/deploy.yml` and notes in the README that the site is decommissioned. Keep `infra/`,
`scripts/` and `iam/` so the site can be restored. Optional: `gh repo archive "$REPO" --yes` makes the
repository read-only and keeps the code, history, issues and PRs.

**Restoring hosting later:**

Everything except the state bucket, the one-time IAM grant (including the publisher role) and the pin step
runs in CI. See [operations.md](operations.md) and `iam/README.md` for the full procedure.

1. `gh repo unarchive "$REPO" --yes`. Add `deploy.yml` back if it was removed, and re-enable the workflow.
2. Re-run `scripts/bootstrap-state.sh` ([State bucket bootstrap](operations.md#state-bucket-bootstrap))
   with an admin identity. It refuses an existing bucket.
3. One-time IAM grant (admin identity; nothing can grant itself permissions). Render and check the
   bootstrap policies outside the repo, without any Terraform outputs:

   ```bash
   python3 iam/render.py --bootstrap --out ../wtfa-iam-bootstrap --account <ACCOUNT_ID> --zone-id <ZONE_ID> \
     --region us-west-2 --github-sub-prefix "repo:OWNER@OWNER_ID/REPO@REPO_ID" --validate
   python3 iam/simulate.py --rendered ../wtfa-iam-bootstrap --bootstrap
   ```

   If the OIDC provider was deleted, recreate it. Apply `state-bucket-policy.json` to the state bucket.
   Create the plan and infrastructure roles (`trust-plan.json`, `trust-deploy.json`, max session 3600 s)
   with the inline policies `wtfa-site-plan-bootstrap` (`bootstrap-plan-policy.json`) and
   `wtfa-site-deploy-bootstrap` (`bootstrap-deploy-policy.json`), and the publisher role
   `wtfa-site-github-publish` (`trust-publish.json`, max session 3600 s, tag `Project=wtfa-site`) with the
   inline policy `wtfa-site-publish` (`publish-policy.json`; it needs no resource IDs, so the bootstrap
   rendering is already final), per `iam/README.md`. Recreate the `production-plan`, `production` (required
   reviewer) and `production-publish` environments, all limited to `master`, and the variables, including
   `AWS_PLAN_ROLE_ARN`, `AWS_ROLE_ARN` and `AWS_PUBLISH_ROLE_ARN` (on `production-publish`).
4. First deployment from CI: Actions, "Manage production website", operation `apply`. The plan job plans
   the creations; the CloudFront function needs an admin identity (the CI roles may not create it);
   after approval the apply job applies with the infrastructure role, then the publish
   job uploads the site with the publisher role, smoke-tests it and restores the previous revision if
   verification fails (there is no previous revision on the first publish). No IAM policies are printed
   in the job summary.
5. Pin (admin identity, one-time): render the pinned plan and deploy policies locally, outside the repo,
   from the new Terraform outputs (`terragrunt --working-dir infra init`, then
   `terragrunt --working-dir infra output -json > ../wtfa-outputs.json` with the five Terragrunt settings and
   `TG_*` variables exported as in §0.2, then
   `python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json --region us-west-2
   --github-sub-prefix "repo:OWNER@OWNER_ID/REPO@REPO_ID" --validate`), simulate them
   (`python3 iam/simulate.py --rendered ../wtfa-iam-rendered`), put the inline policies `wtfa-site-plan` and
   `wtfa-site-deploy`, then delete `wtfa-site-plan-bootstrap` and `wtfa-site-deploy-bootstrap`. The
   publisher policy does not change. From then on infrastructure updates (operation `apply`) and
   publishing (operation `publish`) run in CI, each with its own role.

Never commit rendered policies, outputs, state or plans.

## 8. Final verification

Run all of these with the admin identity. Each check names its expected result.

```bash
aws cloudfront list-distributions \
  --query "DistributionList.Items[?Aliases.Items && contains(Aliases.Items, '$SITE_HOST')].Id" --output text   # empty
aws cloudfront list-origin-access-controls --query "OriginAccessControlList.Items[?Name=='wtfa-site-$ACCOUNT_ID'].Id" --output text  # empty
aws cloudfront list-cache-policies --type custom \
  --query "CachePolicyList.Items[?CachePolicy.CachePolicyConfig.Name=='wtfa-site-$ACCOUNT_ID'].CachePolicy.Id" --output text   # empty
aws cloudfront list-response-headers-policies --type custom \
  --query "ResponseHeadersPolicyList.Items[?ResponseHeadersPolicy.ResponseHeadersPolicyConfig.Name=='wtfa-site-$ACCOUNT_ID'].ResponseHeadersPolicy.Id" --output text  # empty
aws cloudfront list-functions --query "FunctionList.Items[?Name=='wtfa-site-$ACCOUNT_ID'].Name" --output text  # empty
aws acm list-certificates --region us-east-1 \
  --includes keyTypes=RSA_1024,RSA_2048,RSA_3072,RSA_4096,EC_prime256v1,EC_secp384r1,EC_secp521r1 \
  --query "CertificateSummaryList[?DomainName=='$SITE_HOST'].CertificateArn" --output text                    # empty
aws route53 list-resource-record-sets --hosted-zone-id "$ZONE_ID" \
  --query "ResourceRecordSets[?Name=='$SITE_HOST.' || ends_with(Name, '.$SITE_HOST.') || Name=='$REDIRECT_HOST.' || ends_with(Name, '.$REDIRECT_HOST.')].[Name,Type]" --output text  # empty
aws s3api list-buckets --query "Buckets[?starts_with(Name, 'wtfa-site-') || starts_with(Name, 'wtfa-tfstate-')].Name" --output text  # empty
aws iam list-roles --query "Roles[?starts_with(RoleName, 'wtfa-site-')].RoleName" --output text               # empty
for role in wtfa-site-github-plan wtfa-site-github-deploy wtfa-site-github-publish; do
  aws iam get-role --role-name "$role" >/dev/null 2>&1 && echo "STILL EXISTS: $role"
done                                                            # no output
aws iam list-open-id-connect-providers --output text            # provider absent, or kept with the decision recorded
aws budgets describe-budgets --account-id "$ACCOUNT_ID" --query 'Budgets[].BudgetName' --output text            # no wtfa budget
for r in "$REGION" us-east-1; do
  aws logs describe-log-groups --region "$r" --log-group-name-prefix wtfa --query 'logGroups[].logGroupName' --output text
  aws cloudwatch describe-alarms --region "$r" --alarm-name-prefix wtfa --query 'MetricAlarms[].AlarmName' --output text
done                                                            # empty
gh workflow list -R "$REPO" --all                               # deploy workflow disabled or removed
gh api "repos/$REPO/environments" --jq '.environments[].name'   # empty (no production-plan, production, production-publish)
gh variable list -R "$REPO"                                     # no WTFA variables (AWS_*_ROLE_ARN and the rest)

# Shared resources intact: the zone exists and only WTFA records disappeared
aws route53 get-hosted-zone --id "$ZONE_ID" --query 'HostedZone.Name' --output text   # bermanoc.net.
aws route53 list-resource-record-sets --hosted-zone-id "$ZONE_ID" --output json > "$WORK/zone-after.json"
"$py" - "$WORK/zone-before.json" "$WORK/zone-after.json" "$SITE_HOST" "$REDIRECT_HOST" <<'PY'
import json, sys
hosts = [h + "." for h in sys.argv[3:]]
key = lambda r: json.dumps(r, sort_keys=True)
before = {key(r) for r in json.load(open(sys.argv[1]))["ResourceRecordSets"]}
after = {key(r) for r in json.load(open(sys.argv[2]))["ResourceRecordSets"]}
gone = [json.loads(k) for k in before - after]
foreign = [r for r in gone if not any(r["Name"] == h or r["Name"].endswith("." + h) for h in hosts)]
print("removed:", [(r["Name"], r["Type"]) for r in gone], "| added:", len(after - before))
sys.exit("STOP: non-WTFA records changed: %s" % foreign if foreign else 0)
PY
aws cloudfront list-distributions --query 'DistributionList.Items[].[Id,Aliases.Items]' --output text   # unrelated distributions still there
nslookup "$SITE_HOST"; nslookup "$REDIRECT_HOST"                # NXDOMAIN once negative caching expires

scripts/inventory-aws.sh --account "$ACCOUNT_ID" --zone-id "$ZONE_ID" --github-sub-prefix "$SUB_PREFIX" --pretty > "$WORK/inventory-after.json"
"$py" -c 'import json,sys; d=json.load(open(sys.argv[1])); print("resources:", d["resources"]); print("errors:", d["errors"])' "$WORK/inventory-after.json"
```

**Accept** when `resources` is `[]` and `errors` is `[]`. One exception: an OIDC provider you decided to
keep may still be listed, with that decision recorded.

**Billing.** Open Billing and Cost Management, then Cost Explorer (the console is free; each Cost
Explorer API request is billed, about USD 0.01 at the time of writing, not re-verified). Filter by
service: CloudFront, S3, Route 53, Certificate Manager. If `Project` was activated as a cost allocation
tag, also filter by tag `Project=wtfa-site`. Activation is not retroactive. The CLI equivalent:

```bash
aws ce get-cost-and-usage --region us-east-1 \
  --time-period Start="$(date -u +%Y-%m-01)",End="$(date -u -d tomorrow +%Y-%m-%d)" \
  --granularity DAILY --metrics UnblendedCost --group-by Type=DIMENSION,Key=SERVICE \
  --filter '{"Tags":{"Key":"Project","Values":["wtfa-site"]}}' --output table
```

Caveats:

- Billing data lags by up to 24-48 hours, and some charges settle at month end.
- Usage before the teardown is still payable.
- A service filter includes **unrelated** buckets and distributions in the account.
- The shared `bermanoc.net` hosted zone (USD 0.50/month) keeps billing. That is expected.
- The dashboard can lag.

Check again after the next billing cycle closes. **Acceptance: no ongoing charges attributable to WTFA.**

Then delete the remaining local files you no longer need: inventories, zone snapshots, the CloudTrail
extract and rendered IAM policies. Keep only the encrypted state backup for as long as you want an audit
trail.

## 9. Maintenance rule

Any change that adds an AWS resource, a bootstrap dependency, an IAM identity, a GitHub environment or
variable, or a recurring cost must update the §1 inventory and this runbook **in the same PR**. `tests/test_repository.py` fails CI if any
Terraform resource type used in `infra/*.tf` does not appear in this file.

## 10. Known gaps

- **CloudTrail event history covers 90 days.** It cannot show who created anything older than that, such
  as the OIDC provider if you decommission after early March 2027. Without a trail delivering to S3, older
  provenance rests on historical state, tags and your own records.
- **OIDC provider provenance:** it was created for this project on 2026-12-09. A later project in the same
  account may start trusting it, so always re-run the trust check in §4.2.
- **The tag API covers only taggable, supported types.** Untagged leftovers, the certificate validation
  record, OAC, cache policy and response headers policy are not covered. They are found by name, alias
  and domain instead.
- **The inventory script** checks a fixed list of services and regions (us-west-2 and us-east-1). Its
  `list-object-versions` counts stop at 1000. Resources created by hand in other regions are not found.
- **Shared cost continues:** the `bermanoc.net` hosted zone charge is not WTFA's and stays.
- **DNS caches** keep answering for the old records until their TTL and negative-cache TTL expire.

**Shared resources to preserve (repeat):** the `bermanoc.net` public hosted zone and all non-WTFA records;
the `deploy.bermanoc.net` zone; unrelated CloudFront distributions and ACM certificates; other S3 buckets,
IAM roles and users; the GitHub OIDC provider whenever a role outside `wtfa-site-*` trusts it; the
`Berman510/wintelefluxana` repository; this repository's code, history, issues and PRs.
