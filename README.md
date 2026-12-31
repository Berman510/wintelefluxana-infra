# WTFA website statistics

Aggregate hosting statistics for https://wtfa.bermanoc.net, updated daily by the `Website statistics` workflow. Data only: the code is on the default branch.

## Recent weeks (UTC)

| Week | Complete | Days with requests | Requests | Bytes | Est. 4xx % | Est. 5xx % |
|---|---|---:|---:|---:|---:|---:|
| 2026-W53 | no | 3 | 1579 | 116072357 | - | - |
| 2026-W52 | yes | 7 | 1425 | 43695121 | 25.47 | 0.00 |
| 2026-W51 | yes | 7 | 1952 | 63121846 | 41.96 | 0.00 |
| 2026-W50 | no | 4 | 4481 | 212181764 | - | - |
| 2026-W49 | no | 0 | - | - | - | - |
| 2026-W48 | no | 0 | - | - | - | - |
| 2026-W47 | no | 0 | - | - | - | - |
| 2026-W46 | no | 0 | - | - | - | - |

Partial weeks show sums over the days that have values; see `days_with_*` in `data/weekly.csv`. Files: `data/daily.csv` and `data/daily.json` (one row per UTC day), `data/weekly.csv`, `reports/weekly/`, and `data/manual/` (normalized, owner-reviewed exports of CloudFront console reports and Search Console).

## What these numbers are

- **Requests** are HTTP requests CloudFront served for the site: pages, images, stylesheets, the sitemap,
  error pages, search engine crawlers, link previews, uptime checks and scanners. They are **not** page views,
  visits or visitors, and nothing here can count people.
- **Bytes** are bytes CloudFront sent to viewers (`BytesDownloaded`).
- **4xx and 5xx responses are estimates**: CloudFront publishes error *rates*, so each 5-minute rate is
  multiplied by that 5 minutes' requests. A day's estimate is `incomplete` (and left empty) unless every
  5-minute period with requests has both rates and they add up to the day's total. Most 4xx responses on a
  small site are bots probing for paths that do not exist.
- **Days are UTC.** `provisional` days were read within 6 hours of their end, or from partial CloudWatch data.
- **Missing is not zero.** `not-collected`: no run covered the day. `no-datapoints`: a run covered it and
  CloudWatch had no daily total (possibly no requests at all, but that is not assumed). `partial`: only one of
  requests and bytes is known. Weeks are `complete` only with every value for all 7 days, none provisional.
- Source: CloudFront's free default CloudWatch metrics, read once a day. No access logs, IP addresses,
  cookies or per-request data exist for this site. Method: `docs/website-statistics.md` in the default branch.
