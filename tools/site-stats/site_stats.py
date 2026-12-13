#!/usr/bin/env python3
"""Aggregate statistics for the WTFA website, kept on the `site-stats` branch.

Commands (standard-library Python 3.9 or later):

  collect  One read-only `cloudwatch get-metric-data` call (us-east-1) for the last N complete UTC days of
           CloudFront's free metrics; validates the response and saves one observation as JSON.
  update   Validate an observation and the branch checkout, merge, and regenerate the CSV, JSON and Markdown
           files. Deterministic and idempotent: the same data and observation always give the same files.
  import   Normalize a CSV exported by hand from a CloudFront console report or Search Console into an
           approved, report-specific schema. Without --write it only previews exactly what would be published.

Only aggregate numbers are read. A request is not a page view, a visit or a visitor, and passing these checks
does not make a report anonymous: imports are reviewed by the owner before they are written.
See docs/website-statistics.md.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA = 2
DAY_S = 86400
FINE_S = 300               # 5-minute points: CloudWatch keeps them 63 days (1-minute points only 15)
MAX_DAYS = 60
MAX_DATAPOINTS = 100_800   # GetMetricData's per-call limit; the request is sized to stay under it
EARLIEST_DAY = dt.date(2026, 1, 1)
MAX_HISTORY_DAYS = 3660
MAX_FILE_BYTES = 5_000_000
MAX_FILES = 5_000
DISTRIBUTION_RE = re.compile(r"^E[A-Z0-9]{8,20}$")
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# query id -> (CloudFront metric, statistic, period, kind)
QUERIES = {
    "req_day": ("Requests", "Sum", DAY_S, "count"),
    "bytes_day": ("BytesDownloaded", "Sum", DAY_S, "count"),
    "req_5m": ("Requests", "Sum", FINE_S, "count"),
    "rate4xx_5m": ("4xxErrorRate", "Average", FINE_S, "pct"),
    "rate5xx_5m": ("5xxErrorRate", "Average", FINE_S, "pct"),
}
FRESH_AFTER = dt.timedelta(hours=6)  # CloudWatch can still add late points for a few hours after a day ends

DAILY_FIELDS = ["date", "status", "requests", "bytes_downloaded", "est_4xx_responses", "est_5xx_responses",
                "error_estimate", "error_4xx_pct", "error_5xx_pct", "provisional",
                "requests_observed_at", "bytes_observed_at", "errors_observed_at"]
WEEKLY_FIELDS = ["week", "first_day", "days_with_requests", "requests", "days_with_bytes", "bytes_downloaded",
                 "days_with_error_estimates", "est_4xx_responses", "est_5xx_responses", "error_4xx_pct",
                 "error_5xx_pct", "complete"]
STATIC_FILES = {"README.md", "data/daily.csv", "data/daily.json", "data/weekly.csv", "data/metadata.json"}
ALLOWED_DIRS = {"data", "data/manual", "reports", "reports/weekly"}


class StatsError(Exception):
    pass


# ================================================================ time and numbers

def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s) -> dt.datetime:
    """CloudWatch and stored timestamps, UTC only (Z or +00:00)."""
    if not isinstance(s, str):
        raise StatsError(f"Timestamp is not text: {s!r}")
    s = s.replace("+00:00", "Z")
    if not TIME_RE.match(s):
        raise StatsError(f"Timestamp is not a UTC time: {s!r}")
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def midnight(t: dt.datetime) -> dt.datetime:
    return t.astimezone(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def number(v, kind: str, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise StatsError(f"{where}: not a finite number: {v!r}")
    if v < 0:
        raise StatsError(f"{where}: negative value {v!r}")
    if kind == "pct" and v > 100:
        raise StatsError(f"{where}: percentage above 100: {v!r}")
    return float(v)


def pct(part, whole) -> str:
    return f"{100 * part / whole:.2f}" if part is not None and whole else ""


# ================================================================ collect

def query(distribution_id: str, days: int, now: dt.datetime) -> dict:
    if not DISTRIBUTION_RE.match(distribution_id or ""):
        raise StatsError("The distribution ID does not look like a CloudFront distribution ID")
    if not 1 <= days <= MAX_DAYS:
        raise StatsError(f"--days must be between 1 and {MAX_DAYS}")
    end = midnight(now)  # complete UTC days only
    start = end - dt.timedelta(days=days)
    points = sum(days * DAY_S // period for _, _, period, _ in QUERIES.values())
    if points > MAX_DATAPOINTS:
        raise StatsError(f"{points} data points would need more than one GetMetricData call")
    dims = [{"Name": "DistributionId", "Value": distribution_id}, {"Name": "Region", "Value": "Global"}]
    return {
        "StartTime": iso(start), "EndTime": iso(end), "ScanBy": "TimestampAscending", "MaxDatapoints": MAX_DATAPOINTS,
        "MetricDataQueries": [
            {"Id": qid, "ReturnData": True, "MetricStat": {
                "Metric": {"Namespace": "AWS/CloudFront", "MetricName": name, "Dimensions": dims},
                "Period": period, "Stat": stat}}
            for qid, (name, stat, period, _) in QUERIES.items()],
    }


def run_aws(request: dict) -> dict:
    """Exactly one read-only call, billed as len(QUERIES) metrics. Pagination is off: a NextToken is an error."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "request.json")
        path.write_text(json.dumps(request), encoding="utf-8")
        out = subprocess.run(["aws", "cloudwatch", "get-metric-data", "--region", "us-east-1", "--no-paginate",
                              "--cli-input-json", f"file://{path}", "--output", "json"],
                             capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise StatsError(f"aws cloudwatch get-metric-data failed: {out.stderr.strip()[-500:]}")
    try:
        return json.loads(out.stdout)
    except ValueError as e:
        raise StatsError(f"CloudWatch response is not JSON: {e}") from None


def observation(request: dict, response: dict, observed_at: dt.datetime) -> dict:
    """Validate a GetMetricData response and turn it into a stored observation."""
    if not isinstance(response, dict):
        raise StatsError("CloudWatch response is not an object")
    if response.get("NextToken"):
        raise StatsError("CloudWatch returned a NextToken: the response is incomplete")
    for m in response.get("Messages") or []:
        raise StatsError(f"CloudWatch message: {m}")
    start, end = parse_time(request["StartTime"]), parse_time(request["EndTime"])
    results = response.get("MetricDataResults")
    if not isinstance(results, list):
        raise StatsError("CloudWatch response has no MetricDataResults")
    series, status = {}, {}
    for r in results:
        qid = r.get("Id") if isinstance(r, dict) else None
        if qid not in QUERIES or qid in series:
            raise StatsError(f"Unexpected or repeated result id {qid!r}")
        code = r.get("StatusCode")
        if code not in ("Complete", "PartialData"):
            raise StatsError(f"{qid}: status {code!r}")
        stamps, values = r.get("Timestamps") or [], r.get("Values") or []
        if len(stamps) != len(values):
            raise StatsError(f"{qid}: {len(stamps)} timestamps but {len(values)} values")
        _, _, period, kind = QUERIES[qid]
        points = {}
        for t, v in zip(stamps, values):
            when = parse_time(t)
            if not start <= when < end:
                raise StatsError(f"{qid}: timestamp {t} outside {iso(start)}..{iso(end)}")
            if (when - start).total_seconds() % period:
                raise StatsError(f"{qid}: timestamp {t} not aligned to {period} s")
            key = iso(when)
            if key in points:
                raise StatsError(f"{qid}: repeated timestamp {t}")
            points[key] = number(v, kind, f"{qid} {t}")
        series[qid], status[qid] = dict(sorted(points.items())), code
    missing = sorted(set(QUERIES) - set(series))
    if missing:
        raise StatsError(f"CloudWatch returned no result for {missing}")
    return {"schema": SCHEMA, "observed_at": iso(observed_at), "start": iso(start), "end": iso(end),
            "status": status, "series": series}


def validate_observation(obs) -> dict:
    """The same checks for an observation read back from a file (the artifact is not trusted blindly)."""
    if not isinstance(obs, dict) or obs.get("schema") != SCHEMA:
        raise StatsError("The observation has an unknown schema")
    start, end, observed = parse_time(obs.get("start")), parse_time(obs.get("end")), parse_time(obs.get("observed_at"))
    if start != midnight(start) or end != midnight(end) or not 0 < (end - start).days <= MAX_DAYS:
        raise StatsError("The observation window is not 1-60 whole UTC days")
    if observed < end:
        raise StatsError("The observation was made before its window ended")
    if not isinstance(obs.get("series"), dict) or set(obs["series"]) != set(QUERIES):
        raise StatsError("The observation's series are not the expected metrics")
    if not isinstance(obs.get("status"), dict) or set(obs["status"]) != set(QUERIES) or \
            not set(obs["status"].values()) <= {"Complete", "PartialData"}:
        raise StatsError("The observation's status codes are invalid")
    response = {"MetricDataResults": [
        {"Id": q, "StatusCode": obs["status"][q], "Timestamps": list(obs["series"][q]),
         "Values": list(obs["series"][q].values())} for q in QUERIES]}
    return observation({"StartTime": obs["start"], "EndTime": obs["end"]}, response, observed)


# ================================================================ daily aggregation and merging

def days_of(obs: dict) -> list[str]:
    start, end = parse_time(obs["start"]), parse_time(obs["end"])
    return [(start + dt.timedelta(days=i)).strftime("%Y-%m-%d") for i in range((end - start).days)]


def daily_from(obs: dict) -> dict[str, dict]:
    """Per UTC day, three independent measurements, each with its own freshness:

    - requests and bytes: the day's own Sum data point, or unknown (None) when CloudWatch has none;
    - estimated 4xx/5xx responses: each 5-minute rate x that 5 minutes' requests, complete only if every
      5-minute period with requests has both rates and the 5-minute requests add up to the daily total.
    """
    s, st = obs["series"], obs["status"]
    observed = parse_time(obs["observed_at"])
    out = {}
    for day in days_of(obs):
        stamp = f"{day}T00:00:00Z"
        day_end = parse_time(stamp) + dt.timedelta(days=1)
        fresh = observed - day_end < FRESH_AFTER

        def measured(qids, value):
            return {"value": value, "observed_at": obs["observed_at"],
                    "provisional": fresh or any(st[q] != "Complete" for q in qids)}
        req = s["req_day"].get(stamp)
        byt = s["bytes_day"].get(stamp)
        fine = {t: v for t, v in s["req_5m"].items() if t.startswith(day)}
        busy = [t for t, v in fine.items() if v > 0]
        missing_rates = [t for t in busy if t not in s["rate4xx_5m"] or t not in s["rate5xx_5m"]]
        reconciled = req is not None and abs(sum(fine.values()) - req) < 0.5
        complete = req is not None and reconciled and not missing_rates
        errors = measured(("req_day", "req_5m", "rate4xx_5m", "rate5xx_5m"), None)
        errors.update(complete=complete, periods_with_requests=len(busy), periods_missing_rates=len(missing_rates),
                      requests_reconciled=reconciled)
        if complete:
            errors["est_4xx"] = round(sum(fine[t] * s["rate4xx_5m"][t] / 100 for t in busy))
            errors["est_5xx"] = round(sum(fine[t] * s["rate5xx_5m"][t] / 100 for t in busy))
        else:
            errors["est_4xx"] = errors["est_5xx"] = None
        del errors["value"]
        out[day] = {"requests": measured(("req_day",), None if req is None else round(req)),
                    "bytes": measured(("bytes_day",), None if byt is None else round(byt)),
                    "errors": errors}
    return out


def known(m: dict, field: str) -> bool:
    return (m.get("complete") is True) if field == "errors" else m.get("value") is not None


def merge(existing: dict[str, dict], obs: dict) -> dict[str, dict]:
    """Each measurement merges on its own. A newer reading replaces an older one unless it knows less (a known
    value is never replaced by an unknown one, a complete error estimate never by an incomplete one). An older
    reading only fills what is still unknown. Merging the same observation again changes nothing."""
    merged = {d: dict(r) for d, r in existing.items()}
    for day, rec in daily_from(obs).items():
        old = merged.get(day, {})
        new = dict(old)
        for field in ("requests", "bytes", "errors"):
            o, n = old.get(field), rec[field]
            if o is None:
                new[field] = n
            elif n["observed_at"] > o["observed_at"]:
                if known(n, field) or not known(o, field):
                    new[field] = n
            elif n["observed_at"] < o["observed_at"] and known(n, field) and not known(o, field):
                new[field] = n
        merged[day] = new
    return dict(sorted(merged.items()))


def status_of(rec: dict | None) -> str:
    if rec is None:
        return "not-collected"
    r, b = known(rec["requests"], "requests"), known(rec["bytes"], "bytes")
    if r and b:
        return "ok"
    return "partial" if r or b else "no-datapoints"


def rows_with_gaps(days: dict[str, dict]) -> list[dict]:
    if not days:
        return []
    first, last = dt.date.fromisoformat(min(days)), dt.date.fromisoformat(max(days))
    rows = []
    for i in range((last - first).days + 1):
        d = (first + dt.timedelta(days=i)).isoformat()
        rec = days.get(d)
        row = {k: "" for k in DAILY_FIELDS}
        row.update(date=d, status=status_of(rec))
        if rec:
            req, byt, err = rec["requests"], rec["bytes"], rec["errors"]
            row.update(requests="" if req["value"] is None else req["value"],
                       bytes_downloaded="" if byt["value"] is None else byt["value"],
                       requests_observed_at=req["observed_at"], bytes_observed_at=byt["observed_at"],
                       errors_observed_at=err["observed_at"],
                       provisional="yes" if req["provisional"] or byt["provisional"] or err["provisional"] else "no")
            if err["complete"]:
                row.update(est_4xx_responses=err["est_4xx"], est_5xx_responses=err["est_5xx"], error_estimate="complete",
                           error_4xx_pct=pct(err["est_4xx"], req["value"]), error_5xx_pct=pct(err["est_5xx"], req["value"]))
            else:
                row["error_estimate"] = "incomplete"
        rows.append(row)
    return rows


def weekly(rows: list[dict]) -> list[dict]:
    weeks: dict[str, dict] = {}
    for r in rows:
        d = dt.date.fromisoformat(r["date"])
        y, w, _ = d.isocalendar()
        key = f"{y}-W{w:02d}"
        wk = weeks.setdefault(key, {"week": key, "first_day": (d - dt.timedelta(days=d.weekday())).isoformat(),
                                    "days_with_requests": 0, "requests": 0, "days_with_bytes": 0,
                                    "bytes_downloaded": 0, "days_with_error_estimates": 0, "est_4xx_responses": 0,
                                    "est_5xx_responses": 0, "_provisional": False})
        if r["requests"] != "":
            wk["days_with_requests"] += 1
            wk["requests"] += r["requests"]
        if r["bytes_downloaded"] != "":
            wk["days_with_bytes"] += 1
            wk["bytes_downloaded"] += r["bytes_downloaded"]
        if r["error_estimate"] == "complete":
            wk["days_with_error_estimates"] += 1
            wk["est_4xx_responses"] += r["est_4xx_responses"]
            wk["est_5xx_responses"] += r["est_5xx_responses"]
        wk["_provisional"] |= r["provisional"] == "yes"
    out = []
    for wk in weeks.values():
        complete = (wk["days_with_requests"] == wk["days_with_bytes"] == wk["days_with_error_estimates"] == 7
                    and not wk.pop("_provisional"))
        wk.pop("_provisional", None)
        errors_complete = wk["days_with_error_estimates"] == 7
        wk["error_4xx_pct"] = pct(wk["est_4xx_responses"], wk["requests"]) if errors_complete else ""
        wk["error_5xx_pct"] = pct(wk["est_5xx_responses"], wk["requests"]) if errors_complete else ""
        if not errors_complete:
            wk["est_4xx_responses"] = wk["est_5xx_responses"] = ""
        if not wk["days_with_requests"]:
            wk["requests"] = ""  # no known day: unknown, not zero
        if not wk["days_with_bytes"]:
            wk["bytes_downloaded"] = ""
        wk["complete"] = "yes" if complete else "no"
        out.append(wk)
    return out


# ================================================================ the branch checkout

def check_checkout(root: Path, branch: str | None = None) -> None:
    """The branch is data written by a bot and by hand. Refuse anything outside the expected layout."""
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise StatsError("The data directory is not a real directory")
    if branch is not None:
        git = root / ".git"
        if git.is_symlink() or not git.is_dir():
            raise StatsError("The data directory is not the root of a git checkout")
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head != f"ref: refs/heads/{branch}":
            raise StatsError(f"The checkout is not on branch {branch}")
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        if rel_dir == ".":
            dirnames[:] = [d for d in dirnames if d != ".git"]
            rel_dir = ""
        for name in dirnames + filenames:
            p = Path(dirpath, name)
            rel = f"{rel_dir}/{name}" if rel_dir else name
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or getattr(os.path, "isjunction", lambda _: False)(p):
                raise StatsError(f"Refusing the checkout: {rel} is a link")
            if name in dirnames:
                if not stat.S_ISDIR(st.st_mode) or not (rel in ALLOWED_DIRS or re.fullmatch(
                        rf"data/manual/({'|'.join(REPORTS)})", rel)):
                    raise StatsError(f"Refusing the checkout: unexpected directory {rel}")
                continue
            if not stat.S_ISREG(st.st_mode):
                raise StatsError(f"Refusing the checkout: {rel} is not a regular file")
            if rel not in STATIC_FILES and not re.fullmatch(r"reports/weekly/\d{4}-W\d{2}\.md", rel) and \
                    not re.fullmatch(rf"data/manual/({'|'.join(REPORTS)})/\d{{4}}-\d{{2}}-\d{{2}}_\d{{4}}-\d{{2}}-\d{{2}}\.(csv|json)", rel):
                raise StatsError(f"Refusing the checkout: unexpected file {rel}")
            if os.name != "nt" and st.st_mode & 0o111:
                raise StatsError(f"Refusing the checkout: {rel} is executable")
            if st.st_size > MAX_FILE_BYTES:
                raise StatsError(f"Refusing the checkout: {rel} is larger than {MAX_FILE_BYTES} bytes")
            count += 1
            if count > MAX_FILES:
                raise StatsError("Refusing the checkout: too many files")


def read_bounded(path: Path) -> str:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise StatsError(f"{path.name} is not a regular file")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise StatsError(f"{path.name} is larger than {MAX_FILE_BYTES} bytes")
    return path.read_text(encoding="utf-8")


def validate_measure(m, field: str, where: str) -> dict:
    keys = {"value", "observed_at", "provisional"} if field != "errors" else \
        {"observed_at", "provisional", "complete", "est_4xx", "est_5xx", "periods_with_requests",
         "periods_missing_rates", "requests_reconciled"}
    if not isinstance(m, dict) or set(m) != keys:
        raise StatsError(f"{where}: unexpected fields")
    parse_time(m["observed_at"])
    if not isinstance(m["provisional"], bool):
        raise StatsError(f"{where}: provisional is not true/false")
    values = [m["value"]] if field != "errors" else [m["est_4xx"], m["est_5xx"]]
    if field == "errors":
        if not isinstance(m["complete"], bool) or not isinstance(m["requests_reconciled"], bool):
            raise StatsError(f"{where}: invalid flags")
        if m["complete"] != (None not in values):
            raise StatsError(f"{where}: completeness does not match the values")
        for k in ("periods_with_requests", "periods_missing_rates"):
            if not isinstance(m[k], int) or isinstance(m[k], bool) or not 0 <= m[k] <= DAY_S // FINE_S:
                raise StatsError(f"{where}: invalid {k}")
    for v in values:
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0):
            raise StatsError(f"{where}: counts must be whole non-negative numbers")
    return m


def load_days(root: Path, today: dt.date) -> dict[str, dict]:
    path = Path(root) / "data" / "daily.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(read_bounded(path))
    except ValueError as e:
        raise StatsError(f"data/daily.json is not JSON: {e}") from None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("days"), list):
        raise StatsError("data/daily.json has an unknown schema")
    days = {}
    for d in data["days"]:
        if not isinstance(d, dict) or set(d) != {"date", "requests", "bytes", "errors"}:
            raise StatsError("data/daily.json: unexpected day record")
        date = d["date"]
        if not isinstance(date, str) or not DATE_RE.match(date) or date in days:
            raise StatsError(f"data/daily.json: invalid or repeated date {date!r}")
        if not EARLIEST_DAY <= dt.date.fromisoformat(date) <= today:
            raise StatsError(f"data/daily.json: date {date} out of range")
        days[date] = {f: validate_measure(d[f], f, f"{date} {f}") for f in ("requests", "bytes", "errors")}
    if days and (dt.date.fromisoformat(max(days)) - dt.date.fromisoformat(min(days))).days > MAX_HISTORY_DAYS:
        raise StatsError("data/daily.json spans too many days")
    return days


def write(root: Path, rel: str, text: str) -> None:
    base = Path(root).resolve()
    path = (base / rel).resolve()
    if base not in path.parents or ".git" in path.relative_to(base).parts:
        raise StatsError(f"Refusing to write outside the checkout: {rel}")
    for parent in [path] + list(path.parents):
        if parent == base:
            break
        if parent.is_symlink():
            raise StatsError(f"Refusing to write through a link: {rel}")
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
  multiplied by that 5 minutes' requests. A day's estimate is `incomplete` (and left empty) unless every
  5-minute period with requests has both rates and they add up to the day's total. Most 4xx responses on a
  small site are bots probing for paths that do not exist.
- **Days are UTC.** `provisional` days were read within 6 hours of their end, or from partial CloudWatch data.
- **Missing is not zero.** `not-collected`: no run covered the day. `no-datapoints`: a run covered it and
  CloudWatch had no daily total (possibly no requests at all, but that is not assumed). `partial`: only one of
  requests and bytes is known. Weeks are `complete` only with every value for all 7 days, none provisional.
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
        "schema": SCHEMA,
        "source": "AWS/CloudFront CloudWatch metrics, Region=Global: Requests and BytesDownloaded (daily Sum), "
                  "Requests, 4xxErrorRate and 5xxErrorRate (5-minute) for the error estimates",
        "first_day": rows[0]["date"] if rows else None, "last_day": rows[-1]["date"] if rows else None,
        "last_observed_at": max((m["observed_at"] for r in days.values() for m in r.values()), default=None),
        "days_by_status": {s: [r["date"] for r in rows if r["status"] == s]
                           for s in ("not-collected", "no-datapoints", "partial")},
        "days_with_incomplete_error_estimates": [r["date"] for r in rows if r["error_estimate"] == "incomplete"],
    }, indent=1, sort_keys=True) + "\n")
    for wk in weeks:
        end = (dt.date.fromisoformat(wk["first_day"]) + dt.timedelta(days=7)).isoformat()
        lines = [f"# Website statistics, {wk['week']} (week from {wk['first_day']}, UTC)", "",
                 f"Complete: {wk['complete']}. Days with requests {wk['days_with_requests']} of 7, with bytes "
                 f"{wk['days_with_bytes']} of 7, with error estimates {wk['days_with_error_estimates']} of 7.", "",
                 "| Day | Status | Requests | Bytes | Est. 4xx | Est. 5xx | Error estimate |",
                 "|---|---|---:|---:|---:|---:|---|"]
        for r in rows:
            if wk["first_day"] <= r["date"] < end:
                lines.append(f"| {r['date']} | {r['status']}{' (provisional)' if r['provisional'] == 'yes' else ''} | "
                             f"{r['requests']} | {r['bytes_downloaded']} | {r['est_4xx_responses']} | "
                             f"{r['est_5xx_responses']} | {r['error_estimate'] or '-'} |")
        lines += ["", CAVEATS]
        write(root, f"reports/weekly/{wk['week']}.md", "\n".join(lines))
    summary = ["# WTFA website statistics", "",
               "Aggregate hosting statistics for https://wtfa.bermanoc.net, updated daily by the "
               "`Website statistics` workflow. Data only: the code is on the default branch.", "",
               "## Recent weeks (UTC)", "",
               "| Week | Complete | Days with requests | Requests | Bytes | Est. 4xx % | Est. 5xx % |",
               "|---|---|---:|---:|---:|---:|---:|"]
    summary += [f"| {w['week']} | {w['complete']} | {w['days_with_requests']} | {w['requests'] if w['requests'] != '' else '-'} | "
                f"{w['bytes_downloaded'] if w['bytes_downloaded'] != '' else '-'} | {w['error_4xx_pct'] or '-'} | {w['error_5xx_pct'] or '-'} |"
                for w in reversed(weeks[-8:])]
    summary += ["", "Partial weeks show sums over the days that have values; see `days_with_*` in "
                    "`data/weekly.csv`. Files: `data/daily.csv` and `data/daily.json` (one row per UTC day), "
                    "`data/weekly.csv`, `reports/weekly/`, and `data/manual/` (normalized, owner-reviewed "
                    "exports of CloudFront console reports and Search Console).", "", CAVEATS]
    write(root, "README.md", "\n".join(summary))


# ================================================================ manual imports

PRIVATE_SUFFIXES = (".local", ".lan", ".home", ".internal", ".intranet", ".corp", ".localdomain", ".localhost",
                    ".home.arpa", ".arpa", ".test", ".example", ".invalid", ".onion", ".private", ".domain")
HOST_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "|")
DEVICE_VALUES = {"desktop": "Desktop", "mobile": "Mobile", "tablet": "Tablet", "smart-tv": "Smart-TV",
                 "smarttv": "Smart-TV", "embedded": "Embedded", "unknown": "Unknown", "empty": "Empty",
                 "bot": "Bot", "custom": "Custom"}
SEARCH_DEVICES = {"desktop": "Desktop", "mobile": "Mobile", "tablet": "Tablet"}
NAME_RE = re.compile(r"^[A-Za-z0-9 .,()'/&+_-]{1,80}$")


def norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower())


def is_ip_literal(text: str) -> bool:
    t = text.strip().strip("[]")
    t = t.split("%", 1)[0]  # zone index
    try:
        ipaddress.ip_address(t)
        return True
    except ValueError:
        pass
    return bool(re.fullmatch(r"(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+)){0,3}", t.lower()))  # 3232235777, 0x7f.1


def public_domain(raw: str) -> str | None:
    """A referrer reduced to its lowercase public host name, or None if it is not one."""
    text = raw.strip()
    if not text:
        return None
    parts = urlsplit(text if "://" in text else f"//{text}")
    try:
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return None
    if not host or is_ip_literal(host) or "xn--" in host and not HOST_RE.match(host):
        return None
    if not HOST_RE.match(host) or host.endswith(PRIVATE_SUFFIXES) or host in ("localhost",):
        return None
    return host


def site_paths() -> set[str]:
    site = Path(__file__).resolve().parents[2] / "site"
    paths = {"/"}
    for p in site.rglob("*"):
        if p.is_file() and not p.name.startswith("."):
            paths.add("/" + p.relative_to(site).as_posix())
    return paths


def site_path(raw: str, known_paths: set[str]) -> str:
    text = raw.strip()
    if "://" in text:
        parts = urlsplit(text)
        if (parts.hostname or "").lower() != "wtfa.bermanoc.net":
            return "other"
        text = parts.path or "/"
    path = text.split("?", 1)[0].split("#", 1)[0]
    if not path.startswith("/"):
        path = "/" + path
    return path if path in known_paths else "other"


def key_country(raw: str, _paths) -> str:
    return raw.strip() if NAME_RE.match(raw.strip()) and not raw.strip().startswith(FORMULA_START) else "other"


def key_device(raw: str, _paths) -> str:
    return DEVICE_VALUES.get(norm_header(raw) if raw.strip() else "empty", "other")


def key_name(raw: str, _paths) -> str:
    return key_country(raw, _paths)


def key_referrer(raw: str, _paths) -> str:
    return public_domain(raw) or "other (not a public domain)"


def key_page(raw: str, paths) -> str:
    return site_path(raw, paths)


def key_search_device(raw: str, _paths) -> str:
    return SEARCH_DEVICES.get(norm_header(raw), "other")


def key_date(raw: str, _paths) -> str:
    t = raw.strip()
    if not DATE_RE.match(t):
        raise StatsError(f"Not a YYYY-MM-DD date: {raw!r}")
    dt.date.fromisoformat(t)
    return t


# report -> (key column header candidates, key normalizer, {output column: (header candidates, kind)})
COUNT = "count"
SCHEMAS = {
    "popular-objects": (("object", "objecturl", "url", "path"), key_page,
                        {"requests": (("requests", "requestcount"), COUNT), "http_2xx": (("http2xx", "2xx"), COUNT),
                         "http_3xx": (("http3xx", "3xx"), COUNT), "http_4xx": (("http4xx", "4xx"), COUNT),
                         "http_5xx": (("http5xx", "5xx"), COUNT)}),
    "top-referrers": (("referrer", "referer", "referrers"), key_referrer, {"requests": (("requests", "requestcount"), COUNT)}),
    "viewers-locations": (("location", "country", "locations"), key_country, {"requests": (("requests", "requestcount"), COUNT)}),
    "viewers-devices": (("device", "devicetype", "devices"), key_device, {"requests": (("requests", "requestcount"), COUNT)}),
    "viewers-browsers": (("browser", "browsers"), key_name, {"requests": (("requests", "requestcount"), COUNT)}),
    "viewers-os": (("operatingsystem", "os", "operatingsystems"), key_name, {"requests": (("requests", "requestcount"), COUNT)}),
    "search-console-pages": (("toppages", "page", "pages"), key_page,
                             {"clicks": (("clicks",), COUNT), "impressions": (("impressions",), COUNT)}),
    "search-console-countries": (("country", "countries"), key_country,
                                 {"clicks": (("clicks",), COUNT), "impressions": (("impressions",), COUNT)}),
    "search-console-devices": (("device", "devices"), key_search_device,
                               {"clicks": (("clicks",), COUNT), "impressions": (("impressions",), COUNT)}),
    "search-console-dates": (("date", "dates"), key_date,
                             {"clicks": (("clicks",), COUNT), "impressions": (("impressions",), COUNT)}),
}
REPORTS = tuple(SCHEMAS)
REFUSED_HEADERS = {"query", "queries", "topqueries", "searchquery", "clientip", "cip", "ip", "ipaddress",
                   "cookie", "cookies", "useragent", "querystring", "csuriquery", "requestid", "xedgerequestid"}


def parse_count(raw: str, where: str) -> int:
    t = raw.strip().replace(",", "")
    if not t:
        return 0
    if t.startswith(FORMULA_START):
        raise StatsError(f"{where}: refusing a formula-like value {raw!r}")
    try:
        v = float(t)
    except ValueError:
        raise StatsError(f"{where}: not a number: {raw!r}") from None
    if not math.isfinite(v) or v < 0 or v != int(v):
        raise StatsError(f"{where}: not a whole non-negative number: {raw!r}")
    return int(v)


def normalize_report(report: str, text: str, known_paths: set[str] | None = None) -> tuple[list[str], list[dict], dict]:
    """Rows of an approved schema, aggregated by normalized key, plus a summary of what was dropped."""
    if report not in SCHEMAS:
        raise StatsError(f"--report must be one of {', '.join(REPORTS)}")
    key_headers, key_fn, columns = SCHEMAS[report]
    known_paths = known_paths if known_paths is not None else site_paths()
    rows = list(csv.reader(io.StringIO(text)))
    header_at = next((i for i, r in enumerate(rows) if any(norm_header(c) in key_headers for c in r)), None)
    if header_at is None:
        raise StatsError(f"No {key_headers[0]!r} column found; is this a {report} export?")
    header = [norm_header(c) for c in rows[header_at]]
    refused = sorted(set(header) & REFUSED_HEADERS)
    if refused:
        raise StatsError(f"This export contains columns that must never be published: {refused}")
    key_col = next(i for i, h in enumerate(header) if h in key_headers)
    picks = {}
    for out_name, (cands, _) in columns.items():
        idx = next((i for i, h in enumerate(header) if h in cands), None)
        if idx is not None:
            picks[out_name] = idx
    if not picks:
        raise StatsError("None of the approved count columns were found")
    dropped_columns = [rows[header_at][i] for i in range(len(header)) if i != key_col and i not in picks.values()]
    totals: dict[str, dict] = {}
    raw_keys = 0
    for n, r in enumerate(rows[header_at + 1:], start=header_at + 2):
        if not any(c.strip() for c in r):
            continue
        if len(r) != len(header):
            raise StatsError(f"line {n}: {len(r)} cells, header has {len(header)}")
        raw = r[key_col]
        if raw.strip().startswith(FORMULA_START) and report != "top-referrers":
            raise StatsError(f"line {n}: refusing a formula-like value {raw!r}")
        key = key_fn(raw, known_paths)
        raw_keys += 1
        agg = totals.setdefault(key, {name: 0 for name in picks})
        for name, idx in picks.items():
            agg[name] += parse_count(r[idx], f"line {n} {name}")
    fields = ["key"] + list(picks)
    out = [{"key": k, **v} for k, v in sorted(totals.items(), key=lambda kv: (-kv[1][fields[1]], kv[0]))]
    for row in out:
        if row["key"].startswith(FORMULA_START):
            raise StatsError(f"Refusing a formula-like key {row['key']!r}")
    info = {"source_rows": raw_keys, "published_rows": len(out), "dropped_columns": dropped_columns,
            "aggregated_into_other": sum(1 for k in totals if k.startswith("other"))}
    return fields, out, info


def import_report(root: Path | None, report: str, start: str, end: str, source: Path, write_it: bool,
                  owner_reviewed: bool, known_paths: set[str] | None = None) -> tuple[str, str]:
    for d in (start, end):
        if not DATE_RE.match(d):
            raise StatsError(f"Dates must be YYYY-MM-DD: {d!r}")
        dt.date.fromisoformat(d)
    if start > end:
        raise StatsError("--from is after --to")
    raw = Path(source).read_bytes()
    if len(raw) > 2_000_000:
        raise StatsError("The CSV is larger than a console report should be")
    fields, rows, info = normalize_report(report, raw.decode("utf-8-sig"), known_paths)
    rel = f"data/manual/{report}/{start}_{end}.csv"
    preview = to_csv(fields, rows)
    if write_it:
        if not owner_reviewed:
            raise StatsError("--write needs --owner-reviewed: read the preview first, then confirm you reviewed it")
        write(root, rel, preview)
        write(root, rel[:-4] + ".json", json.dumps({
            "schema": 1, "report": report, "from": start, "to": end, "reviewed_by": "owner",
            "source_sha256": hashlib.sha256(raw).hexdigest(), **info,
            "note": "Normalized to an approved schema and reviewed before publishing. Passing these checks does "
                    "not by itself make a report anonymous."}, indent=1) + "\n")
    return rel, preview + f"\n# {info['source_rows']} source rows -> {info['published_rows']} published rows; " \
                          f"{info['aggregated_into_other']} 'other' bucket(s); columns dropped: {info['dropped_columns']}\n"


# ================================================================ command line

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
    u.add_argument("--branch", help="require the checkout to be on this branch (the workflow passes site-stats)")
    i = sub.add_parser("import")
    i.add_argument("--report", required=True, choices=REPORTS)
    i.add_argument("--from", dest="start", required=True)
    i.add_argument("--to", dest="end", required=True)
    i.add_argument("--csv", type=Path, required=True)
    i.add_argument("--data-dir", type=Path)
    i.add_argument("--write", action="store_true", help="write the normalized file (default: preview only)")
    i.add_argument("--owner-reviewed", action="store_true", help="confirm the owner reviewed the preview")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "collect":
            now = dt.datetime.now(dt.timezone.utc)
            req = query(a.distribution_id, a.days, now)
            obs = observation(req, run_aws(req), now)
            a.out.write_text(json.dumps(obs, indent=1) + "\n", encoding="utf-8")
            known_days = len(obs["series"]["req_day"])
            print(f"Observed {obs['start']} to {obs['end']}: daily totals for {known_days} of {a.days} days, "
                  f"{sum(obs['series']['req_day'].values()):.0f} requests; status {obs['status']}")
        elif a.cmd == "update":
            check_checkout(a.data_dir, a.branch)
            obs = validate_observation(json.loads(read_bounded(a.observation)))
            today = dt.datetime.now(dt.timezone.utc).date()
            render(a.data_dir, merge(load_days(a.data_dir, today), obs))
            print("Statistics files regenerated")
        else:
            if a.write:
                if a.data_dir is None:
                    raise StatsError("--write needs --data-dir")
                check_checkout(a.data_dir)
            rel, preview = import_report(a.data_dir, a.report, a.start, a.end, a.csv, a.write, a.owner_reviewed)
            print(("Wrote " if a.write else "Preview only (nothing written) for ") + rel)
            print(preview)
    except StatsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
