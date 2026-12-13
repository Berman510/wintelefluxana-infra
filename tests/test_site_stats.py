"""Website statistics collector: response validation, coverage, merging, branch safety and import privacy."""
import copy
import datetime as dt
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import DIST_ID, ROOT

sys.path.insert(0, str(ROOT / "tools" / "site-stats"))
import site_stats as ss  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 13, 5, 23, tzinfo=UTC)


def cloudwatch(days, now=NOW, seed=1, drop=None, status=None):
    """A realistic GetMetricData response: a few busy 5-minute periods per day, most periods empty (CloudWatch
    returns no point for them), daily sums that equal the 5-minute sums. `drop` removes points: {qid: [ts]}."""
    rnd = random.Random(seed)
    req = ss.query(DIST_ID, days, now)
    start = ss.parse_time(req["StartTime"])
    series = {q: {} for q in ss.QUERIES}
    for d in range(days):
        day = start + dt.timedelta(days=d)
        total = byt = 0
        for slot in sorted(rnd.sample(range(288), 12)):
            t = ss.iso(day + dt.timedelta(seconds=slot * 300))
            n = rnd.randint(1, 9)
            series["req_5m"][t] = float(n)
            series["rate4xx_5m"][t] = rnd.choice([0.0, 0.0, 11.1, 25.0])
            series["rate5xx_5m"][t] = 0.0
            total += n
            byt += n * 20000
        series["req_day"][ss.iso(day)] = float(total)
        series["bytes_day"][ss.iso(day)] = float(byt)
    for q, stamps in (drop or {}).items():
        for t in stamps:
            series[q].pop(t, None)
    results = [{"Id": q, "Label": q, "StatusCode": (status or {}).get(q, "Complete"),
                "Timestamps": [t.replace("Z", "+00:00") for t in pts], "Values": list(pts.values())}
               for q, pts in series.items()]
    return req, {"MetricDataResults": results, "Messages": []}


def observe(days=14, now=NOW, **kw):
    req, resp = cloudwatch(days, now, **kw)
    return ss.observation(req, resp, now)


class QueryAndBillingTests(unittest.TestCase):
    def test_complete_utc_days_and_free_metrics_only(self):
        q = ss.query(DIST_ID, 14, dt.datetime(2026, 12, 12, 4, 30, tzinfo=UTC))
        self.assertEqual((q["StartTime"], q["EndTime"]), ("2026-11-28T00:00:00Z", "2026-12-12T00:00:00Z"))
        names = {m["MetricStat"]["Metric"]["MetricName"] for m in q["MetricDataQueries"]}
        self.assertEqual(names, {"Requests", "BytesDownloaded", "4xxErrorRate", "5xxErrorRate"})
        for m in q["MetricDataQueries"]:
            self.assertEqual(m["MetricStat"]["Metric"]["Namespace"], "AWS/CloudFront")
            self.assertIn({"Name": "Region", "Value": "Global"}, m["MetricStat"]["Metric"]["Dimensions"])

    def test_one_call_of_five_metrics_even_for_60_days(self):
        q = ss.query(DIST_ID, 60, NOW)
        self.assertEqual(len(q["MetricDataQueries"]), 5)  # billed per metric requested, per call
        points = sum(60 * 86400 // m["MetricStat"]["Period"] for m in q["MetricDataQueries"])
        self.assertLess(points, ss.MAX_DATAPOINTS)
        self.assertEqual(q["MaxDatapoints"], ss.MAX_DATAPOINTS)

    def test_rejects_bad_input(self):
        for dist, days in (("not-an-id", 14), (DIST_ID, 0), (DIST_ID, 61)):
            with self.assertRaises(ss.StatsError):
                ss.query(dist, days, NOW)

    def test_cli_call_is_one_unpaginated_read_in_us_east_1(self):
        done = mock.Mock(returncode=0, stdout=json.dumps({"MetricDataResults": []}), stderr="")
        with mock.patch.object(ss.subprocess, "run", return_value=done) as run:
            ss.run_aws(ss.query(DIST_ID, 1, NOW))
        self.assertEqual(run.call_count, 1)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:3], ["aws", "cloudwatch", "get-metric-data"])
        self.assertEqual(argv[argv.index("--region") + 1], "us-east-1")
        self.assertIn("--no-paginate", argv)


class ResponseValidationTests(unittest.TestCase):
    def broken(self, mutate):
        req, resp = cloudwatch(3)
        mutate(resp)
        with self.assertRaises(ss.StatsError):
            ss.observation(req, resp, NOW)

    def test_realistic_14_and_60_day_windows(self):
        for days in (14, 60):
            o = observe(days)
            daily = ss.daily_from(o)
            self.assertEqual(len(daily), days)
            self.assertTrue(all(r["errors"]["complete"] for r in daily.values()), days)
            total = sum(r["requests"]["value"] for r in daily.values())
            self.assertEqual(total, round(sum(o["series"]["req_day"].values())))

    def test_invalid_responses_are_rejected(self):
        first = lambda r, q: next(x for x in r["MetricDataResults"] if x["Id"] == q)  # noqa: E731
        self.broken(lambda r: first(r, "req_day")["Values"].pop())                       # length mismatch
        self.broken(lambda r: first(r, "req_5m")["Timestamps"].__setitem__(0, "2026-12-11T00:01:00Z"))  # misaligned
        self.broken(lambda r: first(r, "req_day")["Timestamps"].__setitem__(0, "2026-01-01T00:00:00Z"))  # outside
        self.broken(lambda r: first(r, "req_day")["Timestamps"].__setitem__(0, "2026-12-11T00:00:00-08:00"))  # not UTC
        self.broken(lambda r: first(r, "req_day")["Values"].__setitem__(0, float("nan")))
        self.broken(lambda r: first(r, "req_day")["Values"].__setitem__(0, -1.0))
        self.broken(lambda r: first(r, "rate4xx_5m")["Values"].__setitem__(0, 101.0))
        self.broken(lambda r: first(r, "req_day").__setitem__("StatusCode", "InternalError"))
        self.broken(lambda r: r["MetricDataResults"].append(copy.deepcopy(first(r, "req_day"))))  # repeated id
        self.broken(lambda r: r["MetricDataResults"].pop())                                     # missing metric
        self.broken(lambda r: r.__setitem__("NextToken", "abc"))                                # paginated
        self.broken(lambda r: r.__setitem__("Messages", [{"Code": "MaxDatapointsExceeded"}]))
        self.broken(lambda r: first(r, "req_day")["Timestamps"].append(first(r, "req_day")["Timestamps"][0]) or
                    first(r, "req_day")["Values"].append(1.0))                                   # repeated timestamp

    def test_partial_data_status_marks_days_provisional(self):
        o = observe(3, status={"rate4xx_5m": "PartialData"})
        d = ss.daily_from(o)
        self.assertTrue(all(r["errors"]["provisional"] for r in d.values()))
        self.assertFalse(any(r["requests"]["provisional"] for r in list(d.values())[:-1]))

    def test_stored_observation_is_revalidated(self):
        o = observe(3)
        self.assertEqual(ss.validate_observation(json.loads(json.dumps(o))), o)
        for mutate in (lambda x: x.__setitem__("schema", 1),
                       lambda x: x.__setitem__("start", "2026-12-10T01:00:00Z"),
                       lambda x: x.__setitem__("observed_at", "2026-12-01T00:00:00Z"),
                       lambda x: x["series"]["req_day"].__setitem__(next(iter(x["series"]["req_day"])), -5),
                       lambda x: x["status"].__setitem__("req_day", "Forbidden"),
                       lambda x: x["series"].pop("bytes_day")):
            bad = json.loads(json.dumps(o))
            mutate(bad)
            with self.assertRaises(ss.StatsError):
                ss.validate_observation(bad)


class CoverageTests(unittest.TestCase):
    def test_missing_rates_make_the_error_estimate_incomplete_not_zero(self):
        req, resp = cloudwatch(3)
        o = ss.observation(req, resp, NOW)
        day = ss.days_of(o)[0]
        busy = [t for t in o["series"]["req_5m"] if t.startswith(day)]
        o2 = observe(3, drop={"rate4xx_5m": busy[:1]})
        e = ss.daily_from(o2)[day]["errors"]
        self.assertFalse(e["complete"])
        self.assertIsNone(e["est_4xx"])
        self.assertEqual(e["periods_missing_rates"], 1)
        self.assertEqual(ss.rows_with_gaps(ss.merge({}, o2))[0]["error_estimate"], "incomplete")

    def test_missing_daily_totals_are_unknown_not_zero(self):
        o = observe(3)
        day = ss.days_of(o)[1]
        o2 = observe(3, drop={"req_day": [f"{day}T00:00:00Z"]})
        rec = ss.daily_from(o2)[day]
        self.assertIsNone(rec["requests"]["value"])
        self.assertFalse(rec["errors"]["complete"])  # cannot reconcile without the daily total
        rows = {r["date"]: r for r in ss.rows_with_gaps(ss.merge({}, o2))}
        self.assertEqual(rows[day]["status"], "partial")
        self.assertEqual(rows[day]["requests"], "")
        o3 = observe(3, drop={"req_day": [f"{day}T00:00:00Z"], "bytes_day": [f"{day}T00:00:00Z"]})
        self.assertEqual({r["date"]: r for r in ss.rows_with_gaps(ss.merge({}, o3))}[day]["status"], "no-datapoints")

    def test_unreconciled_fine_data_is_incomplete(self):
        o = observe(3)
        day = ss.days_of(o)[0]
        t = next(t for t in o["series"]["req_5m"] if t.startswith(day))
        o["series"]["req_5m"][t] += 5
        self.assertFalse(ss.daily_from(o)[day]["errors"]["requests_reconciled"])
        self.assertFalse(ss.daily_from(o)[day]["errors"]["complete"])

    def test_recent_days_are_provisional(self):
        d = ss.daily_from(observe(3, now=dt.datetime(2026, 12, 13, 2, 0, tzinfo=UTC)))
        last = max(d)
        self.assertTrue(d[last]["requests"]["provisional"])
        self.assertFalse(d[min(d)]["requests"]["provisional"])


class MergeTests(unittest.TestCase):
    def test_newer_partial_does_not_replace_older_complete(self):
        full = observe(3)
        day = ss.days_of(full)[0]
        later = NOW + dt.timedelta(days=1)
        partial = observe(3, drop={"req_day": [f"{day}T00:00:00Z"]})
        partial["observed_at"] = ss.iso(later)
        merged = ss.merge(ss.merge({}, full), partial)
        self.assertEqual(merged[day]["requests"]["value"], ss.daily_from(full)[day]["requests"]["value"])
        self.assertEqual(merged[day]["requests"]["observed_at"], full["observed_at"])
        self.assertEqual(merged[day]["bytes"]["observed_at"], ss.iso(later))  # bytes merge independently

    def test_older_complete_fills_newer_unknown_and_never_overrides_known(self):
        full = observe(3)
        day = ss.days_of(full)[0]
        partial = observe(3, drop={"req_day": [f"{day}T00:00:00Z"]})
        partial["observed_at"] = ss.iso(NOW + dt.timedelta(days=1))
        merged = ss.merge(ss.merge({}, partial), full)
        self.assertEqual(merged[day]["requests"]["value"], ss.daily_from(full)[day]["requests"]["value"])
        revised = json.loads(json.dumps(full))
        revised["series"]["req_day"][f"{day}T00:00:00Z"] += 1
        revised["observed_at"] = ss.iso(NOW + dt.timedelta(days=2))
        merged = ss.merge(merged, revised)  # a newer known value replaces an older known one
        self.assertEqual(merged[day]["requests"]["value"], ss.daily_from(full)[day]["requests"]["value"] + 1)
        self.assertEqual(ss.merge(merged, full), merged)  # an older reading never overrides a known newer one

    def test_merge_is_idempotent_and_order_independent_for_known_values(self):
        a, b = observe(14), observe(14, now=NOW + dt.timedelta(days=1), seed=1)
        once = ss.merge(ss.merge({}, a), b)
        self.assertEqual(ss.merge(once, b), once)
        self.assertEqual(ss.merge(ss.merge({}, b), a), once)

    def test_gaps_and_weeks(self):
        a = observe(2, now=dt.datetime(2026, 12, 3, 7, tzinfo=UTC))
        b = observe(1, now=dt.datetime(2026, 12, 6, 7, tzinfo=UTC))
        rows = ss.rows_with_gaps(ss.merge(ss.merge({}, a), b))
        self.assertEqual([r["status"] for r in rows], ["ok", "ok", "not-collected", "not-collected", "ok"])
        wk = ss.weekly(rows)
        self.assertTrue(all(w["complete"] == "no" for w in wk))
        full = observe(7, now=dt.datetime(2026, 12, 14, 7, tzinfo=UTC))  # 2026-12-07..13, ISO week 50
        (w50,) = ss.weekly(ss.rows_with_gaps(ss.merge({}, full)))
        self.assertEqual((w50["week"], w50["complete"], w50["days_with_requests"]), ("2026-W50", "yes", 7))
        self.assertNotEqual(w50["error_4xx_pct"], "")

    def test_weeks_without_known_days_are_blank_not_zero(self):
        o = observe(3, now=dt.datetime(2026, 12, 13, 7, tzinfo=UTC))
        drop = {q: [t for t in o["series"][q]] for q in ("req_day", "bytes_day")}
        empty = observe(3, now=dt.datetime(2026, 12, 13, 7, tzinfo=UTC), drop=drop)
        (wk,) = ss.weekly(ss.rows_with_gaps(ss.merge({}, empty)))
        self.assertEqual((wk["days_with_requests"], wk["requests"], wk["bytes_downloaded"]), (0, "", ""))
        self.assertIn(",0,,0,,", ss.to_csv(ss.WEEKLY_FIELDS, [wk]))


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "stats"
        (self.root / ".git").mkdir(parents=True)
        (self.root / ".git" / "HEAD").write_text("ref: refs/heads/site-stats\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def update(self, o, branch="site-stats"):
        p = Path(self.tmp.name) / "obs.json"
        p.write_text(json.dumps(o), encoding="utf-8")
        args = ["update", "--observation", str(p), "--data-dir", str(self.root)] + (["--branch", branch] if branch else [])
        with mock.patch("sys.stdout"):
            return ss.main(args)

    def files(self):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                      if p.is_file() and ".git" not in p.parts)

    def test_update_writes_only_statistics_files_and_is_deterministic(self):
        o = observe(14)
        self.assertEqual(self.update(o), 0)
        files = self.files()
        self.assertTrue(set(files) >= ss.STATIC_FILES)
        self.assertTrue(all(f in ss.STATIC_FILES or f.startswith("reports/weekly/") for f in files))
        before = {f: (self.root / f).read_bytes() for f in files}
        self.assertEqual(self.update(o), 0)
        self.assertEqual(before, {f: (self.root / f).read_bytes() for f in self.files()})
        self.assertIn("not** page views", (self.root / "README.md").read_text(encoding="utf-8"))

    def test_wrong_branch_or_missing_git_is_refused(self):
        self.assertEqual(self.update(observe(2), branch="master"), 1)
        (self.root / ".git" / "HEAD").unlink()
        (self.root / ".git").rmdir()
        self.assertEqual(self.update(observe(2)), 1)

    def test_unexpected_files_and_directories_are_refused(self):
        for rel in ("data/run.py", "scripts/x.md", "data/manual/top-referrers/raw.csv", "reports/weekly/notes.md"):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x", encoding="utf-8")
            with self.assertRaises(ss.StatsError, msg=rel):
                ss.check_checkout(self.root, "site-stats")
            p.unlink()

    @unittest.skipIf(os.name == "nt", "creating symbolic links needs privileges on Windows")
    def test_links_and_executables_are_refused(self):
        (self.root / "data").mkdir()
        os.symlink("/etc/passwd", self.root / "data" / "daily.csv")
        with self.assertRaises(ss.StatsError):
            ss.check_checkout(self.root, "site-stats")
        (self.root / "data" / "daily.csv").unlink()
        f = self.root / "README.md"
        f.write_text("x", encoding="utf-8")
        f.chmod(0o755)
        with self.assertRaises(ss.StatsError):
            ss.check_checkout(self.root, "site-stats")

    def test_corrupt_history_is_refused_before_writing(self):
        self.assertEqual(self.update(observe(3)), 0)
        path = self.root / "data" / "daily.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["days"][0]["requests"]["value"] = -3
        path.write_text(json.dumps(data), encoding="utf-8")
        before = (self.root / "data" / "daily.csv").read_bytes()
        self.assertEqual(self.update(observe(3)), 1)
        self.assertEqual((self.root / "data" / "daily.csv").read_bytes(), before)

    def test_history_dates_are_bounded(self):
        self.assertEqual(self.update(observe(3)), 0)
        path = self.root / "data" / "daily.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["days"][0]["date"] = "1999-01-01"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ss.StatsError):
            ss.load_days(self.root, NOW.date())

    def test_writes_stay_inside_the_checkout(self):
        for rel in ("../outside.md", ".git/config", "data/../../x"):
            with self.assertRaises(ss.StatsError):
                ss.write(self.root, rel, "x")


PATHS = {"/", "/index.html", "/get-started.html", "/faq.html"}


class ImportPrivacyTests(unittest.TestCase):
    def norm(self, report, text):
        return ss.normalize_report(report, text, PATHS)

    def test_referrers_become_public_domains_only(self):
        text = ("Report,TopReferrers\nDistributionID,EXXX\n\nReferrer,Request Count,Request %\n"
                "https://user:pass@www.reddit.com/r/pcgaming/comments/x?utm=1,10,5\n"
                "news.ycombinator.com,4,2\n"
                "http://192.168.1.20/wiki,3,1\n"
                "http://[::1]:8080/,1,1\n"
                "http://[::ffff:192.168.0.1]/,1,1\n"
                "fe80::1%eth0,1,1\n"
                "http://3232235777/,1,1\n"
                "intranet,2,1\n"
                "nas.local,2,1\n"
                "wiki.corp,2,1\n"
                "router.home.arpa,1,1\n"
                "=HYPERLINK(\"http://evil.example\"),1,1\n")
        fields, rows, info = self.norm("top-referrers", text)
        self.assertEqual(fields, ["key", "requests"])
        keys = {r["key"]: r["requests"] for r in rows}
        self.assertEqual(keys["www.reddit.com"], 10)
        self.assertEqual(keys["news.ycombinator.com"], 4)
        self.assertEqual(keys["other (not a public domain)"], 15)
        self.assertEqual(len(keys), 3)
        self.assertIn("Request %", info["dropped_columns"])
        out = ss.to_csv(fields, rows)
        for leak in ("user", "pass", "utm", "192.168", "::1", "ffff", "intranet", "nas.local", "HYPERLINK", "r/pcgaming"):
            self.assertNotIn(leak, out)

    def test_popular_objects_keep_known_paths_and_aggregate_the_rest(self):
        text = ("Object,Requests,Hits,HTTP 2xx,HTTP 4xx,Total Bytes\n"
                "/get-started.html?ref=x,30,29,30,0,900\n/index.html,20,20,20,0,500\n"
                "/.env,7,0,0,7,0\n/wp-login.php,5,0,0,5,0\n/users/alice/secret.txt,1,0,0,1,0\n")
        fields, rows, _ = self.norm("popular-objects", text)
        self.assertEqual(fields, ["key", "requests", "http_2xx", "http_4xx"])
        keys = {r["key"]: r for r in rows}
        self.assertEqual(set(keys), {"/get-started.html", "/index.html", "other"})
        self.assertEqual(keys["other"]["requests"], 13)
        self.assertNotIn("alice", ss.to_csv(fields, rows))

    def test_search_console_queries_are_refused_and_pages_normalized(self):
        with self.assertRaises(ss.StatsError):
            self.norm("search-console-pages", "Top queries,Clicks,Impressions\nmy name,1,2\n")
        fields, rows, _ = self.norm("search-console-pages", "Top pages,Clicks,Impressions,CTR,Position\n"
                                    "https://wtfa.bermanoc.net/faq.html,3,40,7.5%,8.1\n"
                                    "https://wtfa.bermanoc.net/missing.html,1,2,50%,3\n")
        self.assertEqual(fields, ["key", "clicks", "impressions"])
        self.assertEqual({r["key"] for r in rows}, {"/faq.html", "other"})

    def test_refused_columns_and_formula_values(self):
        with self.assertRaises(ss.StatsError):
            self.norm("viewers-locations", "Location,Requests,Client IP\nGermany,4,1.2.3.4\n")
        with self.assertRaises(ss.StatsError):
            self.norm("viewers-locations", "Location,Requests\nGermany,=1+1\n")
        with self.assertRaises(ss.StatsError):
            self.norm("viewers-browsers", "Browser,Requests\n@SUM(A1),1\n")
        with self.assertRaises(ss.StatsError):
            self.norm("viewers-devices", "Device,Requests\nDesktop,-4\n")
        _, rows, _ = self.norm("viewers-devices", "Device,Requests\nDesktop,\"1,204\"\nToaster,3\n,2\n")
        self.assertEqual({r["key"]: r["requests"] for r in rows}, {"Desktop": 1204, "other": 3, "Empty": 2})

    def test_preview_writes_nothing_and_write_needs_owner_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "loc.csv"
            src.write_text("Location,Requests\nGermany,4\nUnited States,9\n", encoding="utf-8")
            root = Path(tmp) / "stats"
            root.mkdir()
            rel, preview = ss.import_report(root, "viewers-locations", "2026-11-01", "2026-11-30", src, False, False, PATHS)
            self.assertIn("United States,9", preview)
            self.assertEqual(list(root.rglob("*")), [])
            with self.assertRaises(ss.StatsError):
                ss.import_report(root, "viewers-locations", "2026-11-01", "2026-11-30", src, True, False, PATHS)
            ss.import_report(root, "viewers-locations", "2026-11-01", "2026-11-30", src, True, True, PATHS)
            meta = json.loads((root / "data/manual/viewers-locations/2026-11-01_2026-11-30.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["reviewed_by"], "owner")
            self.assertIn("does not by itself make a report anonymous", meta["note"])
            ss.check_checkout(root)

    def test_unknown_report_and_wrong_export_are_refused(self):
        with self.assertRaises(ss.StatsError):
            self.norm("visitors", "a,b\n1,2\n")
        with self.assertRaises(ss.StatsError):
            self.norm("top-referrers", "Object,Requests\n/index.html,3\n")


if __name__ == "__main__":
    unittest.main()
