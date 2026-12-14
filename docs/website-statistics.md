# Website statistics

How the project learns which documentation is useful, how people find WTFA and whether the website works,
without tracking anyone. The public statement is the site's [privacy page](../site/privacy.html); this file is
the method behind it.

Status, 2026-12-14:

- **AWS:** the role `wtfa-site-github-stats` exists. The owner approved it and its account-wide us-east-1 metric
  read on 2026-12-12; it was created with exactly the rendered trust and inline policy and tag `Project=wtfa-site`.
- **GitHub:** the protected `site-stats` environment exists, with `SITE_STATS_DISTRIBUTION_ID` and
  `SITE_STATS_ROLE_ARN`; the repository variable `SITE_STATS_ENABLED` is `true`.
- **Collection:** enabled on 2026-12-13; the daily workflow runs and succeeds and the `site-stats` branch holds
  the history. The 60-day backfill saved 2026-10-14 to 2026-12-12, but CloudWatch returned metrics only from
  2026-12-10 onward, so the earlier days are `no-datapoints` and the usable history starts there.
- No logging or DNS change has been made.

Facts about AWS and Google below come from their documentation, read on 2026-12-12 (links inline). No AWS call
was made for this evaluation.

## Four kinds of data

| Kind | Meaning | Policy |
|---|---|---|
| Operational hosting metrics | Totals CloudFront computes to run the service: requests, bytes, error rates | Allowed |
| Aggregate website statistics | Totals across all traffic: pages, referring domains, countries, broad device/browser categories, search impressions and clicks | Allowed, totals only, only what answers a question |
| Individual visitor tracking | Cookies, persistent or IP-derived identifiers, fingerprinting, cross-site or advertising trackers, session recordings, browsing histories, retained IP addresses, linking visits to installations | Prohibited |
| Application telemetry | WTFA reporting from a user's PC to the project | Prohibited (the application does not phone home) |

Also prohibited: sending statistics to an external tracking platform, and any frontend analytics script.

**A request is not a page view, a visit or a visitor.** CloudFront counts every request: pages, images,
stylesheets, `sitemap.xml`, `robots.txt`, 404s from scanners, crawlers, link previews and uptime checks. One page
load is usually several requests. Nothing below estimates people.

## 1. What already exists, with no change

CloudFront builds its console reports from the same data as access logs, but "You don't need to enable access
logs to view the reports" ([reports](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/reports.html)).

| Source | What it gives | History | Export | API |
|---|---|---|---|---|
| CloudWatch default metrics (`AWS/CloudFront`, us-east-1, `DistributionId` + `Region=Global`) | `Requests`, `BytesDownloaded`, `BytesUploaded`, `4xxErrorRate`, `5xxErrorRate`, `TotalErrorRate`; free | 1-minute points 15 days, 5-minute 63 days, 1-hour 455 days ([GetMetricStatistics](https://docs.aws.amazon.com/AmazonCloudWatch/latest/APIReference/API_GetMetricStatistics.html)) | API, console CSV | **Yes**: `GetMetricData` |
| CloudWatch additional metrics | Cache hit rate, origin latency, per-code error rates (401, 403, 404, 502, 503, 504); paid per metric per month | As above | As above | Yes. Not needed: see [costs](#costs) |
| [Cache statistics](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cache-statistics.html) | Requests, hit/miss/error shares, bytes, status codes | 60 days; hourly up to 14 days, else daily | CSV | Console only |
| [Popular objects](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/popular-objects-report.html) | Top 50 objects (pages *and* assets): requests, hits, misses, bytes, 2xx-5xx | Any range in the last 60 days | CSV | Console only |
| [Top referrers](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/top-referrers-report.html) | Top 25 referring domains, requests | Any range in the last 60 days | CSV | Console only |
| [Usage](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/usage-charts.html) | Requests and bytes by protocol and destination | 60 days | CSV | Console only |
| [Viewers](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/viewers-reports.html) | Devices (Desktop, Mobile, Tablet, Smart-TV, Unknown, Empty), top 10 browsers, top 10 operating systems, top 50 locations (countries, or US states) | 60 days | CSV per report | Console only |

Notes from the same pages:

- **Bots.** Only the browser and operating-system reports label them: "Bot/Crawler – primarily requests from
  search engines". The other totals include bots and do not say how many.
- **Approximations.** Popular objects and top referrers totals are approximations and can exceed what access
  logs would show. Percentages cannot be calculated beyond 25 referrers or 50 countries.
- **Delay.** Report data can be up to 24 hours late.
- **No supported API** for popular objects, referrers or viewers was found in the CloudFront documentation. This
  project does not use undocumented console APIs or scrape the console, so those reports are exported by hand.

**Conclusion:** totals, errors and bandwidth have an API. Pages, referrers, countries and device categories are
available today in the console, without logging. That covers every permitted question, so **access logging is
not needed** ([section 5](#5-access-logging)).

## 2. Recommended minimal implementation

1. **Now, no change:** look at the console reports (CloudFront -> Reports & analytics -> this distribution).
2. **Daily totals history** (needs one approval): the `Website statistics` workflow reads the free metrics
   once a day and keeps a public history on a `site-stats` branch, like the application repository's
   `traffic-stats` branch. Files: [`tools/site-stats/site_stats.py`](../tools/site-stats/site_stats.py),
   [`.github/workflows/site-stats.yml`](../.github/workflows/site-stats.yml), tests in
   [`tests/test_site_stats.py`](../tests/test_site_stats.py).
3. **Monthly by hand, owner-reviewed:** export console CSVs for the previous month before they pass the 60-day
   limit, preview what `site_stats.py import` would publish, and write it only after reviewing the preview:
   popular objects, top referrers, viewers locations (countries) and viewers devices. Skip browsers and
   operating systems unless a question needs them ([manual imports](#manual-imports)).
4. **Google Search Console** for search impressions and clicks ([section 4](#4-google-search-console)).

Not recommended: CloudWatch additional metrics, access logging, event measurement, any analytics script.

### How the daily workflow works

- Runs daily at 05:23 UTC and by hand, from the default branch only, never for a pull request.
- **Enablement is one repository variable**, `SITE_STATS_ENABLED`. A job-level `if` cannot read an
  environment's variables, so enablement cannot live in the environment.
  - **Preflight** (no permissions, no credentials) reads it. `true`: enabled. Empty or `false`: the run
    ends with a notice that collection is *intentionally disabled*. Anything else fails as misconfigured.
  - **Collect** (environment `site-stats`, `id-token: write`, `contents: read`) first checks its environment's
    configuration without credentials: the role ARN must be exactly
    `arn:aws:iam::<AWS_ACCOUNT_ID>:role/wtfa-site-github-stats` and the distribution ID well formed.
    Otherwise it fails as *enabled but misconfigured*, before any AWS sign-in.
  - It then assumes the role by OIDC for 15 minutes and makes **one** `aws cloudwatch get-metric-data` call in
    us-east-1, with pagination off: a `NextToken` is an error, so a call is never silently repeated. The call
    requests 5 metric series: `Requests` and `BytesDownloaded` as daily sums, and `Requests`,
    `4xxErrorRate` and `5xxErrorRate` at 5 minutes for the error estimates. At 60 days that is about 52,000
    data points, under the 100,800 per-call limit.
  - The response is validated before anything is saved: status codes (`Complete` or `PartialData` only),
    no messages, every metric present once, equal timestamp and value counts, UTC timestamps inside the
    window and aligned to the period, no repeated timestamps, finite non-negative numbers, rates at most 100.
    The observation (timestamps and numbers only) is uploaded as an artifact for 7 days.
- **Persist** (`contents: write`, no AWS credentials, no `id-token`):
  - checks out the collector from the default branch;
  - creates a SHA-256 repository (this repository's object format), fetches `site-stats` into it, and checks
    it is on that branch at the checkout root;
  - validates the checkout layout, the stored history and the observation again (the artifact is not trusted
    blindly) before writing anything;
  - merges, stages only `README.md`, `data` and `reports`, and commits only if something changed;
  - pushes without force and retries 3 times if the push fails. Nothing from the branch is executed.

**Coverage, per measurement.** Each UTC day has three measurements, each with its own `observed_at` and
`provisional` flag:

- **Requests** and **bytes** come from the day's own daily-sum data point. If CloudWatch has none, the value is
  unknown and left empty, never 0. (CloudWatch returns no data point for a period without requests, so a missing
  point may mean zero traffic, but the collector does not assume it.)
- **Estimated 4xx and 5xx responses** multiply each 5-minute rate by that 5 minutes' requests. A day's estimate
  is `complete` only if every 5-minute period with requests has both rates and the 5-minute requests add up to
  the daily total; otherwise it is `incomplete` and left empty.
- `provisional`: read within 6 hours of the day's end, or from `PartialData`.

**Merging** (deterministic, idempotent):

- Each measurement merges on its own. A newer reading replaces an older one unless it knows less: a known value
  is never replaced by an unknown one, and a complete estimate never by an incomplete one.
- An older reading (a late or re-run artifact) only fills what is still unknown.
- Merging the same observation again changes nothing.

Each run re-reads 14 days, so revisions and late data are picked up. If runs stop for longer, run the workflow
by hand with `days` up to 60.

**Day status:** `ok` (requests and bytes known), `partial` (one of them), `no-datapoints` (a run covered the day
and CloudWatch had neither), `not-collected` (no run covered it). Missing is never shown as zero. A week is
`complete` only with requests, bytes and error estimates for all 7 days, none provisional; partial weeks show sums
over the days that have values, with `days_with_*` counts.

## 3. Historical storage format

Branch `site-stats`, orphaned (no history shared with the code), data only. Schema 2.

| File | Content |
|---|---|
| `data/daily.csv` | One row per UTC day, gaps included: `date, status, requests, bytes_downloaded, est_4xx_responses, est_5xx_responses, error_estimate (complete / incomplete), error_4xx_pct, error_5xx_pct, provisional, requests_observed_at, bytes_observed_at, errors_observed_at` |
| `data/daily.json` | The same days with each measurement's value, `observed_at`, `provisional` and, for errors, the coverage counts. The merge input for the next run, validated on every read |
| `data/weekly.csv` | ISO weeks (Monday to Sunday, UTC): sums over days with values, `days_with_requests`, `days_with_bytes`, `days_with_error_estimates`, `complete` |
| `data/metadata.json` | Source and method, first and last day, last observation, days by status, days with incomplete error estimates |
| `reports/weekly/<year>-W<week>.md` | One readable page per ISO week, with the caveats |
| `data/manual/<report>/<from>_<to>.csv` and `.json` | Normalized, owner-reviewed exports and their import record |
| `README.md` | The last 8 weeks and what the numbers mean |

**Branch safety.** `update` refuses the checkout, writing nothing, if:

- it is not the root of a git checkout on `site-stats`;
- it holds a link (symlink or junction), a non-regular or executable file, a file over 5 MB, more than 5,000
  files, or any directory or file outside the layout above;
- the stored history is invalid: unknown fields, negative or non-whole counts, repeated dates, dates before
  2026 or in the future, or more than 3,660 days.

Writes resolve inside the checkout, never into `.git`, and never through a link.

### Manual imports

CloudFront has no API for its console reports, so exports are added by hand. Each report has an **approved
schema**. Only a key column and named count columns are kept. Everything else is dropped, and the import is
refused outright if it contains a column that must never be published (client IP, cookie, user agent, query
string, request ID, search query).

| Report | Key, normalized | Kept counts |
|---|---|---|
| `popular-objects` | Path, query string removed; only paths that exist in `site/`, everything else in `other` | requests, HTTP 2xx-5xx |
| `top-referrers` | Lowercase public host name only (scheme, credentials, path and query dropped). IP literals (IPv4 in any form, compressed IPv6, IPv4-mapped IPv6, zone IDs), single-label names and private or reserved suffixes (`.local`, `.lan`, `.internal`, `.corp`, `.home.arpa` and others) go to `other (not a public domain)` | requests |
| `viewers-locations`, `viewers-browsers`, `viewers-os` | Plain names only; anything else in `other` | requests |
| `viewers-devices` | CloudFront's device types; anything else in `other` | requests |
| `search-console-pages`, `-countries`, `-devices`, `-dates` | Site paths, names, device types or dates as above | clicks, impressions |

**Search queries are never imported:** they are free text people typed and can contain names or other
personal details. Use the aggregate date, page, country and device exports.

Values that look like spreadsheet formulas (`=`, `+`, `-`, `@`, tab, carriage return, `|`) are refused, and
counts must be whole non-negative numbers.

**Preview first.** Without `--write`, `import` prints exactly the CSV that would be published and writes
nothing. Writing needs both `--write` and `--owner-reviewed`, and records the source file's SHA-256, row counts,
dropped columns and `reviewed_by: owner` next to it.

The checks reduce what can leak, but they do not prove a report is anonymous: a rare referring domain can still
point to a person. The owner's review is the control.

## 4. Google Search Console

Search Console reports clicks, impressions, CTR and average position by query, page, country, device, search
appearance and date ([Performance report](https://support.google.com/webmasters/answer/7576553)). It is Google's
own data about Google searches: nothing runs on this site and nothing is collected from visitors. A
[Search Analytics API](https://developers.google.com/webmaster-tools/v1/searchanalytics/query) exists. It is not
automated here, because it would need a Google credential in CI; a monthly CSV export imported as
`search-console` is enough.

Verification ([methods](https://support.google.com/webmasters/answer/9008080)): a **URL-prefix property** for
`https://wtfa.bermanoc.net/` accepts an HTML file, an HTML `<meta>` tag or DNS. A Domain property needs DNS.

| Method | Effect | Recommendation |
|---|---|---|
| `<meta name="google-site-verification" content="...">` in `index.html` | One inert tag; no script, cookie or request; passes the site checks as is | **Recommended** |
| HTML file `google<token>.html` in `site/` | Needs exceptions in `check-site.py` (every file must be a referenced, templated page) | Not recommended |
| DNS TXT record | Changes the shared `bermanoc.net` zone; not managed by this repository | Only with approval |

Each must stay in place, or verification is lost. Do not add Google Analytics or Tag Manager, which Search
Console also offers as verification methods.

## 5. Access logging

**Stays disabled.** The console reports and CloudWatch metrics answer every permitted question, so standard
logging v2 is not proposed. If an incident ever needs request-level detail, the existing procedure applies:
enable it temporarily and turn it off afterwards ([operations.md](operations.md#unexpected-charges)).

For the record, if logging were ever proposed it would have to use standard logging v2 field selection
([standard logging](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/standard-logging.html)):

- **Allowed fields only:** `date`, `time`, `cs-uri-stem`, `sc-status`, `x-edge-result-type`, `sc-bytes`,
  `c-country`, `cs(Referer)` reduced to its domain during aggregation.
- **Excluded:** `c-ip`, `x-forwarded-for`, `cs(Cookie)` (and cookie logging off), `cs-uri-query`,
  `x-edge-request-id`, `cs(User-Agent)`.
- **Paths:** scanners request paths such as `/.env` or `/wp-login.php`, and mistyped URLs can contain anything.
  Aggregate only known site pages by name and count everything else as `other`.
- **Retention:** raw records in a private bucket with a lifecycle rule of 7 days; only daily aggregates kept.
- **Access:** a dedicated read role; no public access; not readable by the publisher.
- **Cost and overhead:** S3 delivery has no CloudFront charge, only S3 storage and requests (CloudWatch Logs
  delivery would be $0.50 per GB). Small for this site, but it is a new bucket, policy, lifecycle rule,
  aggregation job and decommission step.

## 6. Anonymous event measurement

Evaluated, **not recommended**. Counting download-button clicks or install-command copies would need an
endpoint (a CloudFront Function or a beacon URL) and JavaScript that reports clicks: new infrastructure and a
new kind of collection. The signal mostly exists already, without it:

- **Downloads:** GitHub's release asset download counters, kept daily by the application repository's
  `traffic-stats` job. The one-line installer downloads `get.ps1` and then the ZIP, so both paths are counted.
- **Interest in installing:** requests for `get-started.html` in the popular objects report.
- **Arrivals from the site at GitHub:** `wtfa.bermanoc.net` as a referrer in GitHub's repository traffic.

A copied command cannot be told apart from a command that was run, so it would add little.

## 7. Privacy and security analysis

- **What is read:** numbers. CloudWatch returns timestamps and values; console exports are aggregate tables.
  Nothing identifies or follows a visitor, and no IP address is stored anywhere by the project.
- **Where it goes:** the public `site-stats` branch. Daily totals are harmless in public. Console exports are
  reviewed before they are added: a referring domain can be an unexpected private site (an intranet wiki, a
  mail client's web address). Leave such rows out, or keep that report out of the repository.
- **Bots** inflate every total, and most 4xx responses are scanners. Trends matter more than levels.
- **Branch integrity:** the branch is untrusted input; the persist job refuses unexpected files and never runs
  anything from it. It shares no history with the code, and pushes with the workflow token start no workflow,
  so statistics can never cause a deployment.
- **Credentials:** the collect job alone holds AWS credentials, for 15 minutes, from a role trusted only for
  environment `site-stats` in this repository. The job that can write to the repository holds none.
- **Proportionality:** five free metric series and four monthly exports. Browser, operating system and US-state
  breakdowns are available but not kept unless a question needs them.

## 8. IAM requirements and limitations

A **dedicated role**, `wtfa-site-github-stats`, separate from the plan, infrastructure and publisher roles:

- **Trust** (`iam/trust-policy.json.tmpl` rendered as `trust-stats.json`): GitHub OIDC, this repository by
  immutable owner and repository IDs, environment `site-stats` only.
- **Policy** ([`iam/stats-policy.json.tmpl`](../iam/stats-policy.json.tmpl), rendered as `stats-policy.json`):
  `cloudwatch:GetMetricData` on `*`, only when `aws:RequestedRegion` is `us-east-1`.

**What cannot be restricted.** In the
[service authorization reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazoncloudwatch.html),
`GetMetricData` lists no metric, namespace or dimension resource and no namespace condition. The
`cloudwatch:namespace` key applies to `PutMetricData`, not to reads. So the role can read **every CloudWatch
metric in us-east-1 in this account**, not only this distribution's. In this account that includes any other
us-east-1 metrics, and billing metrics (`AWS/Billing`, published in us-east-1) if billing alerts are enabled.
It cannot read logs, change anything or reach other services. The region condition is the only narrowing.
If that is unacceptable, the alternative is a separate AWS account for the site.

Not used: `GetMetricStatistics` (no resource types at all, and one metric per call) and `ListMetrics` (not
needed: the query names its metrics).

**Checks in the repository:**

- `iam/simulate.py` has 13 cases for the role, run against the rendered policy with a non-root caller:
  - allowed: `GetMetricData` in us-east-1;
  - denied: other regions, `GetMetricStatistics`, `ListMetrics`, `PutMetricData`, alarms, logs, website
    objects, Terraform state, CloudFront reads and invalidation, IAM and STS.
- `tests/test_iam_tools.py` checks the same cases offline against the policy text, with a minimal evaluator
  that is not IAM.
- `scripts/inventory_aws.py` recognises the role from its trust policy: exact provider ARN,
  `sts:AssumeRoleWithWebIdentity`, and a `sub` of this repository's `site-stats` environment. With
  `--github-sub-prefix` it also checks the immutable IDs. The role's name alone is never evidence.
- `docs/decommission.md` lists it.

## Costs

- **CloudWatch:** default CloudFront metrics are free. `GetMetricData` is always charged, outside the free tier,
  per metric requested in each call ([pricing](https://aws.amazon.com/cloudwatch/pricing/)). One call a day
  requests 5 metric series, and pagination is off, so a month is about 150 metrics; at the long-standing
  published rate of $0.01 per 1,000 that is well under one cent (check the pricing page before relying on the
  figure). A 60-day backfill is still one call of 5.
- **GitHub Actions:** free for public repositories.
- **Console reports and exports, Search Console:** free.
- **Not proposed:** additional metrics (a monthly charge per metric, up to 8 per distribution) and logging.

## Owner-only steps

PowerShell, from the repository root. Use a non-root administrative identity for AWS (`--profile <admin>`) and
check it first; never the root user. Commands marked *(done)* were completed on 2026-12-12 and are kept for a
rebuild.

**Required, in order:**

1. **Check the immutable OIDC subject prefix** (read-only):

   ```powershell
   gh api repos/Berman510/wintelefluxana-infra/actions/oidc/customization/sub
   # expect use_immutable_subject: true and sub_claim_prefix repo:Berman510@103206092/wintelefluxana-infra@1490854678
   ```

2. **Render the policies outside the repository** (no AWS call; `outputs.json` is the saved `terraform output -json`):

   ```powershell
   $iam = "$HOME\wtfa-iam\stats"
   python iam\render.py --out $iam --terraform-outputs "$HOME\wtfa-iam\outputs.json" --region us-west-2 `
       --github-sub-prefix "repo:Berman510@103206092/wintelefluxana-infra@1490854678"
   Get-Content "$iam\trust-stats.json", "$iam\stats-policy.json"
   ```

   Optional, with a non-root caller: `python iam\simulate.py --rendered $iam`. This needs the other rendered
   files too, and `iam:SimulateCustomPolicy`.

3. **Create the role and its inline policy** *(done)*. Nothing else:

   ```powershell
   aws sts get-caller-identity --profile <admin> --query Arn --output text   # must not end in :root
   aws iam create-role --profile <admin> --role-name wtfa-site-github-stats --max-session-duration 3600 `
       --assume-role-policy-document "file://$iam/trust-stats.json" --tags Key=Project,Value=wtfa-site
   aws iam put-role-policy --profile <admin> --role-name wtfa-site-github-stats --policy-name wtfa-site-stats `
       --policy-document "file://$iam/stats-policy.json"
   ```

   Verify: `aws iam list-role-policies` shows only `wtfa-site-stats`, `list-attached-role-policies` shows none,
   and `get-role-policy` matches the rendered file.

4. **Create the protected environment** *(done)*, deployments from `master` only:

   ```powershell
   '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' |
       gh api -X PUT repos/Berman510/wintelefluxana-infra/environments/site-stats --input -
   gh api -X POST repos/Berman510/wintelefluxana-infra/environments/site-stats/deployment-branch-policies `
       -f name=master -f type=branch
   ```

5. **Set the environment variables.** `SITE_STATS_DISTRIBUTION_ID` is done. `AWS_ACCOUNT_ID` is already a
   repository variable.

   ```powershell
   gh variable set SITE_STATS_ROLE_ARN --env site-stats --body "arn:aws:iam::321447295215:role/wtfa-site-github-stats"
   gh variable set SITE_STATS_DISTRIBUTION_ID --env site-stats --body "<distribution ID>"
   gh variable delete SITE_STATS_ROLE_ARN   # the repository-level copy from the first test, no longer used
   gh variable list --env site-stats
   ```

6. **Enable collection last**, then run the 60-day backfill once:

   ```powershell
   gh variable set SITE_STATS_ENABLED --body true
   gh workflow run site-stats.yml --ref master -f create_branch=true -f days=60
   gh run list --workflow site-stats.yml --limit 1
   ```

7. **Verify the results:** the run's Preflight, Collect and Persist jobs succeed; then:

   ```powershell
   git fetch origin site-stats
   git show origin/site-stats:data/metadata.json
   git show origin/site-stats:README.md
   ```

   Check that `last_day` is yesterday (UTC), `days_by_status` lists any gaps, and the request totals look
   plausible next to the CloudFront console's usage report.

8. **Protect the branch:** forbid deletion and force pushes, but allow ordinary commits from the workflow:

   ```powershell
   @'
   {"name":"site-stats","target":"branch","enforcement":"active",
    "conditions":{"ref_name":{"include":["refs/heads/site-stats"],"exclude":[]}},
    "rules":[{"type":"deletion"},{"type":"non_fast_forward"}]}
   '@ | gh api -X POST repos/Berman510/wintelefluxana-infra/rulesets --input -
   ```

   Do not add "require a pull request" or "restrict updates": the workflow pushes commits directly.

**Optional:**

- **Monthly imports** (preview, review, then write):

  ```powershell
  git worktree add ..\wtfa-site-stats site-stats
  python tools\site-stats\site_stats.py import --report top-referrers --from 2026-12-01 --to 2026-12-31 `
      --csv "$HOME\Downloads\top-referrers.csv"
  # read the preview; then
  python tools\site-stats\site_stats.py import --report top-referrers --from 2026-12-01 --to 2026-12-31 `
      --csv "$HOME\Downloads\top-referrers.csv" --data-dir ..\wtfa-site-stats --write --owner-reviewed
  git -C ..\wtfa-site-stats add data; git -C ..\wtfa-site-stats commit -m "Import top referrers, December 2026"
  git -C ..\wtfa-site-stats push origin site-stats
  ```

- **Search Console:** add a URL-prefix property for `https://wtfa.bermanoc.net/`, choose the HTML tag method,
  and add the tag to `site/index.html` in a pull request; publish; verify.

**Disable or remove:**

- **Pause:** `gh variable set SITE_STATS_ENABLED --body false`. Runs then end with the "intentionally disabled"
  notice.
- **Remove:**

  ```powershell
  gh variable delete SITE_STATS_ENABLED
  gh api -X DELETE repos/Berman510/wintelefluxana-infra/environments/site-stats
  aws iam delete-role-policy --profile <admin> --role-name wtfa-site-github-stats --policy-name wtfa-site-stats
  aws iam delete-role --profile <admin> --role-name wtfa-site-github-stats
  ```

  Then delete the branch ruleset, and the branch itself if its history is no longer wanted.
