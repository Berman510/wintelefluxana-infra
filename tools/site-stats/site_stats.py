#!/usr/bin/env python3
"""Aggregate statistics for the WTFA website, kept on the `site-stats` branch.

Three commands, standard-library Python 3.9 or later:

  collect  Read CloudFront's free CloudWatch metrics for the last N complete UTC days through the AWS CLI
           (read-only, `cloudwatch:GetMetricData` in us-east-1) and save one observation as JSON.
  update   Merge an observation into a checkout of the `site-stats` branch and regenerate the CSV, JSON
           and Markdown files. Deterministic: the same data and observation always give the same files.
  import   Copy a CSV downloaded by hand from a CloudFront console report into the branch checkout,
           after checking it looks like an aggregate report (CloudFront has no API for those reports).

Only aggregate counts are read. Nothing here can see a visitor, an IP address, a cookie or a request.
A request is not a page view, a visit or a visitor: see docs/website-statistics.md.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = 1
PERIOD = 300  # 5-minute data points: CloudWatch keeps them for 63 days (1-minute ones only 15)
MAX_DAYS = 60
DISTRIBUTION_RE = re.compile(r"^E[A-Z0-9]{8,20}$")
METRICS = {  # query id -> (CloudFront metric, statistic)
    "requests": ("Requests", "Sum"),
    "bytes": ("BytesDownloaded", "Sum"),
    "rate4xx": ("4xxErrorRate", "Average"),
    "rate5xx": ("5xxErrorRate", "Average"),
}
DAILY_FIELDS = ["date", "status", "requests", "bytes_downloaded", "est_4xx_responses", "est_5xx_responses",
                "error_4xx_pct", "error_5xx_pct", "provisional", "observed_at"]
WEEKLY_FIELDS = ["week", "first_day", "days_with_data", "requests", "bytes_downloaded", "est_4xx_responses",
                 "est_5xx_responses", "error_4xx_pct", "error_5xx_pct", "complete"]
REPORTS = ("popular-objects", "top-referrers", "viewers-devices", "viewers-browsers", "viewers-os",
           "viewers-locations", "usage", "cache-statistics", "search-console")
MANUAL_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.csv$")
STATIC_FILES = {"README.md", "data/daily.csv", "data/daily.json", "data/weekly.csv", "data/metadata.json"}
ALLOWED_FILE = re.compile(r"^(reports/weekly/\d{4}-W\d{2}\.md|data/manual/(%s)/\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.csv)$"
                          % "|".join(REPORTS))
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
IPV6 = re.compile(r"(?i)(?<![0-9a-f:])(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}(?![0-9a-f:])")
MAX_IMPORT_BYTES = 2_000_000


class StatsError(Exception):
    pass


# ---------------------------------------------------------------- collect

def utc_midnight(t: dt.datetime) -> dt.datetime:
    return t.astimezone(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s: str) -> dt.datetime:
    return dt.datetime.strptime(s.replace("+00:00", "Z"), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def query(distribution_id: str, days: int, now: dt.datetime) -> dict:
    if not DISTRIBUTION_RE.match(distribution_id):
        raise StatsError("The distribution ID does not look like a CloudFront distribution ID")
    if not 1 <= days <= MAX_DAYS:
        raise StatsError(f"--days must be between 1 and {MAX_DAYS}")
    end = utc_midnight(now)  # complete UTC days only
    start = end - dt.timedelta(days=days)
    dims = [{"Name": "DistributionId", "Value": distribution_id}, {"Name": "Region", "Value": "Global"}]
    return {
        "StartTime": iso(start), "EndTime": iso(end), "ScanBy": "TimestampAscending",
        "MetricDataQueries": [
            {"Id": qid, "ReturnData": True, "MetricStat": {
                "Metric": {"Namespace": "AWS/CloudFront", "MetricName": name, "Dimensions": dims},
                "Period": PERIOD, "Stat": stat}}
            for qid, (name, stat) in METRICS.items()],
    }


def run_aws(request: dict) -> dict:
    """One read-only call. The AWS CLI follows NextToken itself and merges the pages."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "request.json")
        path.write_text(json.dumps(request), encoding="utf-8")
        out = subprocess.run(["aws", "cloudwatch", "get-metric-data", "--region", "us-east-1",
                              "--cli-input-json", f"file://{path}", "--output", "json"],
                             capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise StatsError(f"aws cloudwatch get-metric-data failed: {out.stderr.strip()[-500:]}")
    return json.loads(out.stdout)


def observation(request: dict, response: dict, observed_at: dt.datetime) -> dict:
    series, complete = {}, True
    for r in response.get("MetricDataResults", []):
        if r.get("Id") not in METRICS:
            continue
        points = series.setdefault(r["Id"], {})
        for t, v in zip(r.get("Timestamps", []), r.get("Values", [])):
            points[iso(parse_time(t))] = v
        complete = complete and r.get("StatusCode") == "Complete"
    missing = sorted(set(METRICS) - set(series))
    if missing:
        raise StatsError(f"CloudWatch returned no result for {missing}")
    return {
        "schema": SCHEMA, "observed_at": iso(observed_at), "start": request["StartTime"],
        "end": request["EndTime"], "period_s": PERIOD, "complete": complete,
        "series": {k: dict(sorted(v.items())) for k, v in sorted(series.items())},
    }


# ---------------------------------------------------------------- aggregate and merge

def days_of(obs: dict) -> list[str]:
    start, end = parse_time(obs["start"]), parse_time(obs["end"])
    n = (end - start).days
    return [(start + dt.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def daily_from(obs: dict) -> dict[str, dict]:
    """Per UTC day: sums of requests and bytes; error responses estimated per 5 minutes as requests x rate."""
    s = obs["series"]
    out = {}
    observed = parse_time(obs["observed_at"])
    for day in days_of(obs):
        stamps = [t for t in s["requests"] if t.startswith(day)]
        if not stamps and not any(t.startswith(day) for t in s["bytes"]):
            out[day] = {"status": "no-datapoints"}
        else:
            req = sum(s["requests"].get(t, 0) for t in stamps)
            e4 = sum(s["requests"][t] * s["rate4xx"].get(t, 0) / 100 for t in stamps)
            e5 = sum(s["requests"][t] * s["rate5xx"].get(t, 0) / 100 for t in stamps)
            byt = sum(v for t, v in s["bytes"].items() if t.startswith(day))
            out[day] = {"status": "ok", "requests": round(req), "bytes_downloaded": round(byt),
                        "est_4xx_responses": round(e4), "est_5xx_responses": round(e5)}
        day_end = dt.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc) + dt.timedelta(days=1)
        # CloudWatch can still fill in late data points for a few hours after the day ends.
        out[day]["provisional"] = (observed - day_end) < dt.timedelta(hours=6) or not obs["complete"]
        out[day]["observed_at"] = obs["observed_at"]
    return out


def merge(existing: dict[str, dict], obs: dict) -> dict[str, dict]:
    """The newest observation of a day replaces older ones; an older observation never replaces a newer one."""
    merged = dict(existing)
    for day, rec in daily_from(obs).items():
        old = merged.get(day)
        if old and old["observed_at"] > rec["observed_at"]:
            continue
        if old and old.get("status") == "ok" and rec["status"] != "ok" and not rec["provisional"]:
            # Data points older than CloudWatch's retention disappear: keep what was recorded.
            continue
        merged[day] = rec
    return dict(sorted(merged.items()))


def pct(part, whole) -> str:
    return f"{100 * part / whole:.2f}" if whole else ""


def rows_with_gaps(days: dict[str, dict]) -> list[dict]:
    if not days:
        return []
    first = dt.date.fromisoformat(min(days))
    last = dt.date.fromisoformat(max(days))
    rows = []
    for i in range((last - first).days + 1):
        d = (first + dt.timedelta(days=i)).isoformat()
        rec = days.get(d, {"status": "not-collected"})
        row = {k: "" for k in DAILY_FIELDS}
        row.update(date=d, status=rec["status"])
        if rec["status"] == "ok":
            row.update({k: rec[k] for k in ("requests", "bytes_downloaded", "est_4xx_responses", "est_5xx_responses")})
            row["error_4xx_pct"] = pct(rec["est_4xx_responses"], rec["requests"])
            row["error_5xx_pct"] = pct(rec["est_5xx_responses"], rec["requests"])
        if "observed_at" in rec:
            row.update(provisional="yes" if rec["provisional"] else "no", observed_at=rec["observed_at"])
        rows.append(row)
    return rows


def weekly(rows: list[dict]) -> list[dict]:
    weeks: dict[str, dict] = {}
    for r in rows:
        d = dt.date.fromisoformat(r["date"])
        y, w, _ = d.isocalendar()
        key = f"{y}-W{w:02d}"
        wk = weeks.setdefault(key, {"week": key, "first_day": (d - dt.timedelta(days=d.weekday())).isoformat(),
                                    "days_with_data": 0, "requests": 0, "bytes_downloaded": 0,
                                    "est_4xx_responses": 0, "est_5xx_responses": 0, "provisional": False})
        if r["status"] == "ok":
            wk["days_with_data"] += 1
            for k in ("requests", "bytes_downloaded", "est_4xx_responses", "est_5xx_responses"):
                wk[k] += r[k]
            wk["provisional"] |= r["provisional"] == "yes"
    out = []
    for wk in weeks.values():
        wk["error_4xx_pct"] = pct(wk["est_4xx_responses"], wk["requests"])
        wk["error_5xx_pct"] = pct(wk["est_5xx_responses"], wk["requests"])
        wk["complete"] = "yes" if wk["days_with_data"] == 7 and not wk.pop("provisional") else "no"
        wk.pop("provisional", None)
        out.append(wk)
    return out


# ---------------------------------------------------------------- the branch checkout

def check_checkout(root: Path) -> None:
    """The branch is data written by a bot and by hand: refuse anything that is not a statistics file."""
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if rel == ".git" or rel.startswith(".git/"):
            continue
        if p.is_symlink():
            raise StatsError(f"Refusing the checkout: {rel} is a symbolic link")
        if p.is_dir():
            continue
        if rel not in STATIC_FILES and not ALLOWED_FILE.match(rel):
            raise StatsError(f"Refusing the checkout: unexpected file {rel}")
        if os.name != "nt" and os.access(p, os.X_OK):
            raise StatsError(f"Refusing the checkout: {rel} is executable")


def load_days(root: Path) -> dict[str, dict]:
    path = root / "data" / "daily.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise StatsError("data/daily.json has an unknown schema")
    return {d["date"]: {k: v for k, v in d.items() if k != "date"} for d in data["days"]}


def write(root: Path, rel: str, text: str) -> None:
    path = (root / rel).resolve()
    if root.resolve() not in path.parents or ".git" in path.relative_to(root.resolve()).parts:
        raise StatsError(f"Refusing to write outside the checkout: {rel}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def to_csv(fields: list[str], rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


CAVEATS = """\
## What these numbers are

- **Requests** are HTTP requests CloudFront served for the site: pages, images, stylesheets, the sitemap,
  error pages, search engine crawlers, link previews, uptime checks and scanners. They are **not** page views,
  visits or visitors, and nothing here can count people.
- **Bytes** are bytes CloudFront sent to viewers (`BytesDownloaded`).
- **4xx and 5xx responses are estimates**: CloudFront publishes error *rates*, so each 5-minute rate is
  multiplied by that 5 minutes' requests. Most 4xx responses on a small site are bots probing for paths that
  do not exist.
- **Days are UTC.** `provisional` days were read within 6 hours of their end and may still change.
- **Missing is not zero.** `not-collected` means no run covered that day. `no-datapoints` means CloudWatch
  returned nothing for a day a run did cover, which happens when there were no requests at all.
- Source: CloudFront's free default CloudWatch metrics, read once a day. No access logs, IP addresses,
  cookies or per-request data exist for this site. Method: `docs/website-statistics.md` in the default branch.
"""


def render(root: Path, days: dict[str, dict]) -> None:
    rows = rows_with_gaps(days)
    weeks = weekly(rows)
    write(root, "data/daily.csv", to_csv(DAILY_FIELDS, rows))
    write(root, "data/daily.json", json.dumps(
        {"schema": SCHEMA, "days": [{"date": d, **r} for d, r in days.items()]}, indent=1, sort_keys=True) + "\n")
    write(root, "data/weekly.csv", to_csv(WEEKLY_FIELDS, weeks))
    write(root, "data/metadata.json", json.dumps({
        "schema": SCHEMA, "source": "AWS/CloudFront CloudWatch metrics (Requests, BytesDownloaded, 4xxErrorRate,"
                                    " 5xxErrorRate), Region=Global, 5-minute periods, summed per UTC day",
        "first_day": rows[0]["date"] if rows else None, "last_day": rows[-1]["date"] if rows else None,
        "last_observed_at": max((r["observed_at"] for r in days.values()), default=None),
        "days_not_collected": [r["date"] for r in rows if r["status"] == "not-collected"],
        "days_without_datapoints": [r["date"] for r in rows if r["status"] == "no-datapoints"],
    }, indent=1) + "\n")
    for wk in weeks:
        lines = [f"# Website statistics, {wk['week']} (week from {wk['first_day']}, UTC)", "",
                 f"Days with data: {wk['days_with_data']} of 7" + ("" if wk["complete"] == "yes" else " (incomplete)"),
                 "", "| Day | Status | Requests | Bytes | Est. 4xx | Est. 5xx |", "|---|---|---:|---:|---:|---:|"]
        for r in rows:
            if r["date"] >= wk["first_day"] and r["date"] < (dt.date.fromisoformat(wk["first_day"]) + dt.timedelta(days=7)).isoformat():
                lines.append(f"| {r['date']} | {r['status']}{' (provisional)' if r['provisional'] == 'yes' else ''} | "
                             f"{r['requests']} | {r['bytes_downloaded']} | {r['est_4xx_responses']} | {r['est_5xx_responses']} |")
        lines += ["", f"Total requests: {wk['requests']} (not page views or visitors). "
                      f"Estimated error responses: {wk['error_4xx_pct'] or '-'}% 4xx, {wk['error_5xx_pct'] or '-'}% 5xx.",
                  "", CAVEATS]
        write(root, f"reports/weekly/{wk['week']}.md", "\n".join(lines))
    recent = weeks[-8:]
    summary = ["# WTFA website statistics", "",
               "Aggregate hosting statistics for https://wtfa.bermanoc.net, updated daily by the "
               "`Website statistics` workflow. Data only: the code is on the default branch.", "",
               "## Recent weeks (UTC)", "", "| Week | Days with data | Requests | Bytes | Est. 4xx % | Est. 5xx % |",
               "|---|---:|---:|---:|---:|---:|"]
    summary += [f"| {w['week']}{'' if w['complete'] == 'yes' else ' (incomplete)'} | {w['days_with_data']} | "
                f"{w['requests']} | {w['bytes_downloaded']} | {w['error_4xx_pct'] or '-'} | {w['error_5xx_pct'] or '-'} |"
                for w in reversed(recent)]
    summary += ["", "Files: `data/daily.csv` and `data/daily.json` (one row per UTC day), `data/weekly.csv`, "
                    "`reports/weekly/`, and `data/manual/` (CSV exports of CloudFront console reports and Search "
                    "Console, added by hand).", "", CAVEATS]
    write(root, "README.md", "\n".join(summary))


# ---------------------------------------------------------------- manual imports

def import_csv(root: Path, report: str, start: str, end: str, source: Path) -> str:
    if report not in REPORTS:
        raise StatsError(f"--report must be one of {', '.join(REPORTS)}")
    for d in (start, end):
        dt.date.fromisoformat(d)
    if start > end:
        raise StatsError("--from is after --to")
    raw = source.read_bytes()
    if len(raw) > MAX_IMPORT_BYTES:
        raise StatsError("The CSV is larger than a console report should be")
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2 or len({len(r) for r in rows if r}) > 3:
        raise StatsError("This does not look like a CSV report")
    if IPV4.search(text) or IPV6.search(text):
        raise StatsError("The CSV contains something that looks like an IP address: aggregate reports must not")
    rel = f"data/manual/{report}/{start}_{end}.csv"
    write(root, rel, text.replace("\r\n", "\n"))
    return rel


# ---------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--distribution-id", required=True)
    c.add_argument("--days", type=int, default=14)
    c.add_argument("--out", type=Path, required=True)
    u = sub.add_parser("update")
    u.add_argument("--observation", type=Path, required=True)
    u.add_argument("--data-dir", type=Path, required=True)
    i = sub.add_parser("import")
    i.add_argument("--report", required=True)
    i.add_argument("--from", dest="start", required=True)
    i.add_argument("--to", dest="end", required=True)
    i.add_argument("--csv", type=Path, required=True)
    i.add_argument("--data-dir", type=Path, required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "collect":
            now = dt.datetime.now(dt.timezone.utc)
            req = query(a.distribution_id, a.days, now)
            obs = observation(req, run_aws(req), now)
            a.out.write_text(json.dumps(obs, indent=1) + "\n", encoding="utf-8")
            print(f"Observed {obs['start']} to {obs['end']}: {sum(obs['series']['requests'].values()):.0f} requests")
        elif a.cmd == "update":
            check_checkout(a.data_dir)
            obs = json.loads(a.observation.read_text(encoding="utf-8"))
            if obs.get("schema") != SCHEMA:
                raise StatsError("The observation has an unknown schema")
            render(a.data_dir, merge(load_days(a.data_dir), obs))
            print("Statistics files regenerated")
        else:
            check_checkout(a.data_dir)
            print("Imported", import_csv(a.data_dir, a.report, a.start, a.end, a.csv))
    except StatsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
