"""Website statistics collector: query shape, daily aggregation, merging, gaps, branch checks and imports."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import DIST_ID, ROOT

sys.path.insert(0, str(ROOT / "tools" / "site-stats"))
import site_stats as ss  # noqa: E402

UTC = dt.timezone.utc


def obs(start="2026-12-01", days=2, observed="2026-12-03T05:00:00Z", points=None, complete=True):
    """An observation: points maps an ISO timestamp to (requests, bytes, 4xx %, 5xx %)."""
    points = points or {}
    s0 = dt.datetime.fromisoformat(start).replace(tzinfo=UTC)
    series = {k: {} for k in ss.METRICS}
    for t, (r, b, e4, e5) in points.items():
        series["requests"][t], series["bytes"][t], series["rate4xx"][t], series["rate5xx"][t] = r, b, e4, e5
    return {"schema": ss.SCHEMA, "observed_at": observed, "start": ss.iso(s0),
            "end": ss.iso(s0 + dt.timedelta(days=days)), "period_s": 300, "complete": complete, "series": series}


class QueryTests(unittest.TestCase):
    def test_complete_utc_days_and_free_metrics_only(self):
        q = ss.query(DIST_ID, 14, dt.datetime(2026, 12, 12, 4, 30, tzinfo=UTC))
        self.assertEqual((q["StartTime"], q["EndTime"]), ("2026-11-28T00:00:00Z", "2026-12-12T00:00:00Z"))
        names = {m["MetricStat"]["Metric"]["MetricName"] for m in q["MetricDataQueries"]}
        self.assertEqual(names, {"Requests", "BytesDownloaded", "4xxErrorRate", "5xxErrorRate"})
        for m in q["MetricDataQueries"]:
            self.assertEqual(m["MetricStat"]["Metric"]["Namespace"], "AWS/CloudFront")
            self.assertIn({"Name": "Region", "Value": "Global"}, m["MetricStat"]["Metric"]["Dimensions"])
            self.assertEqual(m["MetricStat"]["Period"], 300)

    def test_rejects_bad_input(self):
        now = dt.datetime(2026, 12, 12, tzinfo=UTC)
        for dist, days in (("not-an-id", 14), (DIST_ID, 0), (DIST_ID, 61)):
            with self.assertRaises(ss.StatsError):
                ss.query(dist, days, now)

    def test_cli_call_is_read_only_get_metric_data_in_us_east_1(self):
        done = mock.Mock(returncode=0, stdout=json.dumps({"MetricDataResults": []}), stderr="")
        with mock.patch.object(ss.subprocess, "run", return_value=done) as run:
            ss.run_aws(ss.query(DIST_ID, 1, dt.datetime(2026, 12, 12, tzinfo=UTC)))
        argv = run.call_args.args[0]
        self.assertEqual(argv[:3], ["aws", "cloudwatch", "get-metric-data"])
        self.assertEqual(argv[argv.index("--region") + 1], "us-east-1")

    def test_observation_requires_every_metric(self):
        q = ss.query(DIST_ID, 1, dt.datetime(2026, 12, 12, tzinfo=UTC))
        with self.assertRaises(ss.StatsError):
            ss.observation(q, {"MetricDataResults": [{"Id": "requests", "StatusCode": "Complete"}]},
                           dt.datetime(2026, 12, 12, 5, tzinfo=UTC))
        res = {"MetricDataResults": [{"Id": k, "StatusCode": "Complete", "Timestamps": ["2026-12-11T10:00:00+00:00"],
                                      "Values": [1.0]} for k in ss.METRICS]}
        o = ss.observation(q, res, dt.datetime(2026, 12, 12, 5, tzinfo=UTC))
        self.assertEqual(o["series"]["requests"], {"2026-12-11T10:00:00Z": 1.0})
        self.assertTrue(o["complete"])


class AggregateTests(unittest.TestCase):
    def test_daily_sums_and_weighted_error_estimates(self):
        o = obs(points={"2026-12-01T10:00:00Z": (100, 1000, 10.0, 0.0), "2026-12-01T10:05:00Z": (300, 3000, 0.0, 1.0)})
        d = ss.daily_from(o)
        self.assertEqual(d["2026-12-01"]["requests"], 400)
        self.assertEqual(d["2026-12-01"]["bytes_downloaded"], 4000)
        self.assertEqual(d["2026-12-01"]["est_4xx_responses"], 10)  # weighted by requests, not an average of rates
        self.assertEqual(d["2026-12-01"]["est_5xx_responses"], 3)
        self.assertEqual(d["2026-12-02"]["status"], "no-datapoints")

    def test_recent_days_and_incomplete_results_are_provisional(self):
        d = ss.daily_from(obs(observed="2026-12-03T02:00:00Z"))
        self.assertFalse(d["2026-12-01"]["provisional"])
        self.assertTrue(d["2026-12-02"]["provisional"])
        self.assertTrue(ss.daily_from(obs(complete=False))["2026-12-01"]["provisional"])

    def test_newest_observation_wins_and_older_never_replaces(self):
        a = obs(points={"2026-12-01T10:00:00Z": (5, 1, 0, 0)}, observed="2026-12-03T05:00:00Z")
        b = obs(points={"2026-12-01T10:00:00Z": (7, 1, 0, 0)}, observed="2026-12-04T05:00:00Z")
        self.assertEqual(ss.merge(ss.merge({}, a), b)["2026-12-01"]["requests"], 7)
        self.assertEqual(ss.merge(ss.merge({}, b), a)["2026-12-01"]["requests"], 7)
        once = ss.merge({}, b)
        self.assertEqual(ss.merge(once, b), once)

    def test_gaps_are_labelled_not_zero(self):
        days = ss.merge({}, obs(start="2026-12-01", days=1, points={"2026-12-01T00:00:00Z": (1, 1, 0, 0)}))
        days = ss.merge(days, obs(start="2026-12-04", days=1, observed="2026-12-06T05:00:00Z",
                                  points={"2026-12-04T00:00:00Z": (2, 1, 0, 0)}))
        rows = ss.rows_with_gaps(days)
        self.assertEqual([r["status"] for r in rows], ["ok", "not-collected", "not-collected", "ok"])
        self.assertEqual(rows[1]["requests"], "")

    def test_weeks_are_iso_and_flag_incomplete(self):
        pts = {f"2026-12-{d:02d}T12:00:00Z": (10, 1, 0, 0) for d in range(7, 14)}
        rows = ss.rows_with_gaps(ss.merge({}, obs(start="2026-12-07", days=7, observed="2026-12-15T05:00:00Z",
                                                  points=pts)))
        (wk,) = ss.weekly(rows)
        self.assertEqual((wk["week"], wk["first_day"], wk["requests"], wk["complete"]), ("2026-W50", "2026-12-07", 70, "yes"))
        (wk,) = ss.weekly(rows[:5])
        self.assertEqual(wk["complete"], "no")


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def update(self, o):
        p = self.root.parent / f"obs-{id(o)}.json"
        p.write_text(json.dumps(o), encoding="utf-8")
        try:
            return ss.main(["update", "--observation", str(p), "--data-dir", str(self.root)])
        finally:
            p.unlink()

    def test_update_writes_only_statistics_files_and_is_deterministic(self):
        o = obs(points={"2026-12-01T10:00:00Z": (3, 9, 0, 0)})
        self.assertEqual(self.update(o), 0)
        files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        self.assertEqual(files, ["README.md", "data/daily.csv", "data/daily.json", "data/metadata.json",
                                 "data/weekly.csv", "reports/weekly/2026-W49.md"])
        before = {f: (self.root / f).read_bytes() for f in files}
        self.assertEqual(self.update(o), 0)
        self.assertEqual(before, {f: (self.root / f).read_bytes() for f in files})
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("not** page views", readme)

    def test_refuses_unexpected_files(self):
        (self.root / "data").mkdir()
        (self.root / "data" / "run.py").write_text("print(1)", encoding="utf-8")
        with self.assertRaises(ss.StatsError):
            ss.check_checkout(self.root)

    def test_import_accepts_an_aggregate_report(self):
        src = self.root.parent / "pop.csv"
        src.write_text("Object,Requests\n/index.html,120\n/get-started.html,80\n", encoding="utf-8")
        try:
            rel = ss.import_csv(self.root, "popular-objects", "2026-11-01", "2026-11-30", src)
        finally:
            src.unlink()
        self.assertEqual(rel, "data/manual/popular-objects/2026-11-01_2026-11-30.csv")
        ss.check_checkout(self.root)

    def test_import_rejects_ip_addresses_and_unknown_reports(self):
        src = self.root.parent / "bad.csv"
        try:
            for text in ("Referrer,Requests\n203.0.113.9,4\n", "Referrer,Requests\n2001:db8:0:0:0:0:0:1,4\n"):
                src.write_text(text, encoding="utf-8")
                with self.assertRaises(ss.StatsError):
                    ss.import_csv(self.root, "top-referrers", "2026-11-01", "2026-11-30", src)
            src.write_text("a,b\n1,2\n", encoding="utf-8")
            with self.assertRaises(ss.StatsError):
                ss.import_csv(self.root, "visitors", "2026-11-01", "2026-11-30", src)
        finally:
            src.unlink()


if __name__ == "__main__":
    unittest.main()
