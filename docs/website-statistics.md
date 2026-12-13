# Website statistics

How the project learns which documentation is useful, how people find WTFA and whether the website works,
without tracking anyone. The public statement is the site's [privacy page](../site/privacy.html); this file is
the method behind it.

Status, 2026-12-13: **enabled.** The owner approved the role `wtfa-site-github-stats` (created 2026-12-12 with
exactly the rendered trust and inline policy, tag `Project=wtfa-site`), the `site-stats` environment and the
variables. The first run read 60 days. No logging or DNS change has been made.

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
2. **Daily totals history** (needs one approval): the `Website statistics` workflow reads the four free metrics
   once a day and keeps a public history on a `site-stats` branch, like the application repository's
   `traffic-stats` branch. Files: [`tools/site-stats/site_stats.py`](../tools/site-stats/site_stats.py),
   [`.github/workflows/site-stats.yml`](../.github/workflows/site-stats.yml), tests in
   [`tests/test_site_stats.py`](../tests/test_site_stats.py).
3. **Monthly by hand** (no approval needed beyond the branch existing): export four console CSVs for the
   previous month before they pass the 60-day limit, and add them with `site_stats.py import`:
   popular objects, top referrers, viewers locations (countries) and viewers devices. Skip browsers and
   operating systems unless a question needs them.
4. **Google Search Console** for search impressions and clicks ([section 4](#4-google-search-console)).

Not recommended: CloudWatch additional metrics, access logging, event measurement, any analytics script.

### How the daily workflow works

- Runs daily at 05:23 UTC and by hand, from the default branch only, never for a pull request. The `collect` job
  is **skipped** (not failed) while `vars.SITE_STATS_ROLE_ARN` is empty, so it is safe to merge before approval.
- **Collect** (environment `site-stats`, `id-token: write`, `contents: read`): assumes its own role by OIDC for
  15 minutes and runs one `aws cloudwatch get-metric-data` call in us-east-1 for the last 14 complete UTC days at
  5-minute resolution. The observation (timestamps and numbers only) is uploaded as an artifact for 7 days.
- **Persist** (`contents: write`, no AWS credentials): checks out the collector from the default branch,
  fetches `site-stats` into an empty folder, refuses it if it holds anything but statistics files (no symlinks,
  no executables, no scripts), merges, and commits only if something changed. It never force-pushes and retries
  3 times if the branch moved. Nothing from the branch is executed.
- **Overlap and deduplication:** each run re-reads 14 days. Per UTC day, the newest observation replaces older
  ones; an older observation never replaces a newer one; re-running the same observation changes nothing.
  Days read within 6 hours of their end, or from an incomplete CloudWatch result, are marked `provisional`.
- **Missing is not zero:** a day no run covered is `not-collected`; a covered day with no data points is
  `no-datapoints` (CloudWatch returns nothing for a day with no requests). Both are listed in `metadata.json`.
  If runs stop for more than 14 days, run the workflow by hand with `days` up to 60 to fill the gap.
- **Error responses are estimates:** CloudFront publishes error *rates*, so each 5-minute rate is multiplied by
  that 5 minutes' requests and summed. This weights by traffic, unlike averaging the rates.

## 3. Historical storage format

Branch `site-stats`, orphaned (no history shared with the code), data only:

| File | Content |
|---|---|
| `data/daily.csv` | One row per UTC day, gaps included: `date, status (ok / no-datapoints / not-collected), requests, bytes_downloaded, est_4xx_responses, est_5xx_responses, error_4xx_pct, error_5xx_pct, provisional, observed_at` |
| `data/daily.json` | The same days as JSON (`schema: 1`), the merge input for the next run |
| `data/weekly.csv` | ISO weeks (Monday to Sunday, UTC): totals over days with data, `days_with_data`, `complete` |
| `data/metadata.json` | Source and method, first and last day, last observation, days not collected, days without data points |
| `reports/weekly/<year>-W<week>.md` | One readable page per ISO week, with the caveats |
| `data/manual/<report>/<from>_<to>.csv` | Console exports added by hand. Reports: `popular-objects`, `top-referrers`, `viewers-locations`, `viewers-devices`, `viewers-browsers`, `viewers-os`, `usage`, `cache-statistics`, `search-console` |
| `README.md` | The last 8 weeks and what the numbers mean |

`import` refuses files over 2 MB, files that are not CSV, unknown report names and any CSV containing something
that looks like an IP address.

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
- **Proportionality:** four free metrics and four monthly exports. Browser, operating system and US-state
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

## Costs

- **CloudWatch:** default CloudFront metrics are free. `GetMetricData` is always charged, outside the free tier,
  per 1,000 metrics requested ([pricing](https://aws.amazon.com/cloudwatch/pricing/)). The workflow requests 4 metrics a day, about 120 a
  month; at the long-standing published rate of $0.01 per 1,000 that is well under one cent (check the pricing
  page before relying on the figure).
- **GitHub Actions:** free for public repositories.
- **Console reports and exports, Search Console:** free.
- **Not proposed:** additional metrics (a monthly charge per metric, up to 8 per distribution) and logging.

## Owner-only steps

Each needs the owner's approval and an administrative identity that is not the root user.

1. **Approve** the role, or decide to stay with console reports only.
2. **Render** the policies outside the repository (the existing pinned render now also writes
   `trust-stats.json` and `stats-policy.json`), optionally with `--validate` (Access Analyzer, read-only):

   ```bash
   python3 iam/render.py --out ../wtfa-iam-rendered --terraform-outputs ../wtfa-outputs.json \
       --region us-west-2 --github-sub-prefix "repo:OWNER@OWNER_ID/REPO@REPO_ID" --validate
   ```

3. **Create the role** (the only AWS change):

   ```bash
   aws iam create-role --role-name wtfa-site-github-stats --max-session-duration 3600 \
       --assume-role-policy-document file://../wtfa-iam-rendered/trust-stats.json --tags Key=Project,Value=wtfa-site
   aws iam put-role-policy --role-name wtfa-site-github-stats --policy-name wtfa-site-stats \
       --policy-document file://../wtfa-iam-rendered/stats-policy.json
   ```

4. **GitHub:** create environment `site-stats` (deployment branches: `master` only, no reviewers so the
   schedule can run) with the variable `SITE_STATS_DISTRIBUTION_ID`. Set `SITE_STATS_ROLE_ARN` as a
   **repository** variable: the job-level `if` that keeps the workflow off is evaluated before the
   environment's variables are loaded, so an environment variable there leaves the job skipped.
   `AWS_ACCOUNT_ID` is already a repository variable.
5. **First run:** Actions -> Website statistics -> Run workflow, with `create_branch` ticked and `days` 60 to
   start with two months of history.
6. **Monthly:** export the four console reports for the previous month, review them, and add them:

   ```bash
   git worktree add ../wtfa-site-stats site-stats
   python3 tools/site-stats/site_stats.py import --report popular-objects --from 2026-12-01 --to 2026-12-31 \
       --csv ~/Downloads/popular-objects.csv --data-dir ../wtfa-site-stats
   ```

   Then commit and push the branch.
7. **Search Console:** add a URL-prefix property for `https://wtfa.bermanoc.net/`, choose the HTML tag method,
   and add the tag to `site/index.html` in a pull request; publish; verify.
8. **Removal**, if ever: delete the role (`aws iam delete-role-policy`, then `aws iam delete-role`), the
   `site-stats` environment and variables, and the branch.
