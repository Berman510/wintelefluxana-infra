"""The recorded session on /demo.html: the preparation tool, the committed data, the page's numbers and the script's logic."""
import copy
import csv
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools" / "telemetry-demo"))
import fetch  # noqa: E402
import prepare  # noqa: E402

DATA = ROOT / "site/assets/demo/rdr2-2026-12-05.js"
PAGE = (ROOT / "site/demo.html").read_text(encoding="utf-8")
SENSOR = "dGPU [#0]: NVIDIA GeForce RTX 5090"


def config():
    return {"id": "test-1", "game": "Red Dead Redemption 2", "gpu": "NVIDIA GeForce RTX 5090", "cpu": "AMD Ryzen 7 9850X3D", "driver": "621.47",
            "start": "2026-12-06T02:50:00Z", "end": "2026-12-06T02:52:00Z", "utc_offset_minutes": -480, "step_s": 1,
            "metrics": [{"id": "clock", "sensor": SENSOR, "reading": "GPU Clock", "label": "GPU clock", "unit": "MHz", "decimals": 0, "axis": [0, 3000], "limits": [0, 4000]}],
            "constant": [{"sensor": SENSOR, "reading": "Performance Limit - Thermal", "value": 0}],
            "events": {"sources": {"nvlddmkm": "NVIDIA display driver"}, "ids": [153], "expected": 1}}


class FetchToken(unittest.TestCase):
    def test_the_token_goes_only_to_the_configured_place(self):
        for a, b, ok in (("http://g.test:3000/", "http://g.test:3000/x/login", True), ("http://g.test/", "https://g.test/", True),
                         ("https://g.test/", "https://sso.test/login", False), ("https://g.test/", "http://g.test/", False),
                         ("http://g.test:3000/", "http://g.test:9000/", False), ("https://g.test/", "https://g.test.evil.test/", False)):
            self.assertEqual(fetch.same_place(a, b), ok, (a, b))

    def test_a_redirected_query_is_an_error_and_is_not_followed(self):
        import http.server
        import threading
        import urllib.error
        import urllib.request
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.path)
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            def do_GET(self):
                seen.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api", data=b"{}", headers={"Authorization": "Bearer test"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            fetch.DIRECT.open(req, timeout=5)
        caught.exception.close()
        self.assertEqual(seen, ["/api"])


    def test_two_pcs_in_the_window_stop_the_run_without_naming_them(self):
        hosts = set()
        fetch.one_pc(["Time", "host"], [[1, 2], ["PC-A", "PC-A"]], hosts)
        fetch.one_pc(["Time"], [[1]], hosts)
        with self.assertRaises(SystemExit) as caught:
            fetch.one_pc(["Time", "host"], [[3], ["PC-B"]], hosts)
        self.assertNotIn("PC-", str(caught.exception))


class Prepare(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raw = Path(self.tmp.name)
        at = lambda s, zone="Z": f"2026-12-06T02:{50 + s // 60}:{s % 60:02d}.250{zone}"
        self.rows = [[at(s), "PRIVATE-PC", SENSOR, "GPU Clock", 2700 + s] for s in range(120)]
        self.rows += [[at(s), "PRIVATE-PC", SENSOR, "Performance Limit - Thermal", 0] for s in range(120)]
        self.rows += [[at(5), "PRIVATE-PC", "PresentMon [Private.exe]", "Framerate Presented (avg)", 60]]
        self.events = [[at(30), "PRIVATE-PC", 153, "Error", "nvlddmkm"], [at(31), "PRIVATE-PC", 7000, "Error", "Private service"]]

    def build(self, cfg=None):
        for name, head, rows in (("hwinfo", ["time", "host", "sensorName", "readingName", "value"], self.rows),
                                 ("win_eventlog", ["time", "host", "EventID", "LevelText", "Source"], self.events)):
            with (self.raw / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows([head, *rows])
        return prepare.build(cfg or config(), self.raw)

    def test_only_listed_data_comes_out(self):
        text = prepare.render(self.build())
        self.assertNotIn("PRIVATE", text.upper())
        self.assertNotIn("7000", text)
        self.assertEqual([e["at"] for e in self.build()["events"]], [30])

    def test_a_missing_second_stays_missing(self):
        del self.rows[40:43]
        values = prepare.undelta(self.build()["metrics"][0]["values"])
        self.assertEqual(values[39:44], [2739, None, None, None, 2743])

    def test_offsets_are_understood_and_a_time_without_a_zone_is_refused(self):
        self.assertEqual(prepare.parse_time("2026-12-05T18:50:00-08:00"), prepare.parse_time("2026-12-06T02:50:00Z"))
        for bad in ("2026-12-06T02:50:00", "yesterday", ""):
            with self.assertRaises(prepare.DataError):
                prepare.parse_time(bad)

    def test_input_that_is_not_as_expected_stops_the_run(self):
        def spike(): self.rows[3][4] = 99999
        def words(): self.rows[3][4] = "nan"
        def limited(): self.rows[125][4] = 1
        def no_events(): self.events.clear()
        def empty(): self.rows.clear()
        def sparse(): del self.rows[10:60]
        def two_pcs(): self.rows.extend([r[:] for r in self.rows[:120]])
        rows, events = copy.deepcopy(self.rows), copy.deepcopy(self.events)
        for change in (spike, words, limited, no_events, empty, sparse, two_pcs):
            self.rows, self.events = copy.deepcopy(rows), copy.deepcopy(events)
            change()
            with self.subTest(change.__name__), self.assertRaises(prepare.DataError):
                self.build()

    def test_the_raw_data_must_be_outside_the_repository(self):
        for tool, extra in (("prepare.py", ["--raw", str(ROOT / "x")]), ("fetch.py", ["--token-file", "none", "--datasource", "x", "--out", str(ROOT / "x")])):
            r = subprocess.run([sys.executable, str(ROOT / "tools/telemetry-demo" / tool), str(ROOT / "tools/telemetry-demo/rdr2-2026-12-05.json"), *extra],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("outside the repository", r.stderr)

    def test_validation_refuses_anything_unknown(self):
        good = self.build()
        changes = {
            "extra key": lambda d: d.update(host="PC"), "extra metric key": lambda d: d["metrics"][0].update(sensor="x"),
            "name in a label": lambda d: d["metrics"][0].update(label="GAMERIG clock"), "name in the game": lambda d: d.update(game="C:\\Users\\someone"),
            "name in the id": lambda d: d.update(id="someone-1"), "unknown metric": lambda d: d["metrics"][0].update(id="someone"),
            "event source": lambda d: d["events"][0].update(source="Private service"), "event text": lambda d: d["events"][0].update(text="Device 000000c5"),
            "text as a value": lambda d: d["metrics"][0]["values"].__setitem__(3, "x"), "too short": lambda d: d["metrics"][0]["values"].pop(),
            "event outside": lambda d: d["events"][0].update(at=500), "beyond the axis": lambda d: d["metrics"][0].update(axis=[0, 2000]),
            "all empty": lambda d: d["metrics"][0].update(values=[None] * 120), "no metrics": lambda d: d.update(metrics=[])}
        prepare.validate(good)
        for name, change in changes.items():
            bad = copy.deepcopy(good)
            change(bad)
            with self.subTest(name), self.assertRaises(prepare.DataError):
                prepare.validate(bad)


class CommittedRecording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = prepare.load(DATA)
        cls.values = {m["id"]: [None if v is None else v / 10 ** m["decimals"] for v in prepare.undelta(m["values"])] for m in cls.data["metrics"]}

    def second(self, clock):
        h, m, s = map(int, clock.split(":"))
        return h * 3600 + m * 60 + s - (18 * 3600 + 50 * 60)

    def test_events_are_the_four_driver_errors(self):
        self.assertEqual([e["at"] for e in self.data["events"]], [self.second(t) for t in ("19:21:26", "19:21:27", "20:10:36", "20:10:38")])

    def test_numbers_in_the_comparison_match_the_data(self):
        marked = re.findall(r"<!-- v:(\w+):([\d:]+) -->([\d.]+)", PAGE)
        self.assertEqual(len(marked), 10)
        for metric, clock, text in marked:
            self.assertEqual(self.values[metric][self.second(clock)], float(text), f"{metric} at {clock}")

    def test_claims_in_the_text_match_the_data(self):
        v, at = self.values, self.second
        window = lambda k, a, b: [x for x in v[k][at(a):at(b)] if x is not None]
        self.assertEqual(sorted(window("fps", "19:16:26", "19:21:26"))[150], 157)
        self.assertEqual(max(window("hot", "18:50:00", "19:21:26")), 81.5)
        self.assertEqual(max(window("hot", "20:06:32", "20:10:36")), 66.6)
        self.assertEqual(max(window("power", "18:50:00", "20:29:59")), 423)
        self.assertEqual([v["power"][at(t)] for t in ("19:21:25", "19:21:26", "19:21:27")], [353, 275, 144])
        self.assertEqual((min(window("v12", "18:50:00", "20:29:59")), max(window("v12", "18:50:00", "20:29:59"))), (11.95, 12.14))
        for last, back in (("19:21:30", "19:23:01"), ("20:10:40", "20:16:47")):
            self.assertIsNotNone(v["fps"][at(last)])
            self.assertEqual(set(v["fps"][at(last) + 1:at(back)]), {None})
            self.assertIsNotNone(v["fps"][at(back)])
        for released in ("19:21:40", "20:10:50"):
            self.assertGreater(v["vram"][at(released) - 1] - v["vram"][at(released)], 3)
        for a, b in (("18:50:00", "19:21:44"), ("20:00:00", "20:10:56")):
            self.assertEqual(set(window("pcie", a, b)), {32})
        missing = lambda a, b: sum(x is None for x in v["fps"][at(a):at(b)]) / (at(b) - at(a))
        self.assertLess(missing("19:23:01", "19:26:35"), 0.1)
        self.assertGreater(missing("19:26:36", "20:06:00"), 0.5)
        self.assertEqual(set(v["fps"][at("20:26:34"):]), {312})
        self.assertEqual((v["memclock"][at("19:31:56")], v["memclock"][at("19:31:57")]), (1775, 1750))
        self.assertEqual(max(window("memclock", "19:31:57", "20:29:59")), 1750)

    def test_guided_steps_are_valid_views(self):
        steps = re.findall(r'<li data-from="([\d:]+)" data-to="([\d:]+)" data-at="([\d:]+)"(?: data-show="([\w ]+)")?>', PAGE)
        self.assertEqual(len(steps), 8)
        for start, end, at, show in steps:
            self.assertTrue(0 <= self.second(start) <= self.second(at) < self.second(end) <= self.data["seconds"], (start, end, at))
            self.assertLessEqual(set(show.split()), set(self.values))

    def test_links_to_a_moment_are_inside_the_recording(self):
        for page in (ROOT / "site").glob("*.html"):
            for query in re.findall(r'href="/demo\.html\?([^"#]+)', page.read_text(encoding="utf-8")):
                for key, clock in re.findall(r"(from|to|at)=([\d:]+)", html.unescape(query)):
                    self.assertTrue(0 <= self.second(clock) <= self.data["seconds"], (page.name, key, clock))

    def test_only_the_demo_page_loads_the_demo(self):
        for page in (ROOT / "site").glob("*.html"):
            loads = re.findall(r'(?:src|href)="/assets/demo/[^"]+\.(?:js|css)"', page.read_text(encoding="utf-8"))
            self.assertEqual(bool(loads), page.name == "demo.html", page.name)


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class DemoScript(unittest.TestCase):
    def node(self, body):
        code = f"""
const d = require({json.dumps((ROOT / 'site/assets/demo/demo.js').as_posix())});
const assert = require('assert');
let data; globalThis.window = {{ wtfaRecording: (x) => {{ data = x; }} }};
require({json.dumps(DATA.as_posix())});
const n = data.seconds;
{body}"""
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)

    @staticmethod
    def env():
        import os
        return {**os.environ, "TZ": "Asia/Tokyo"}  # the visitor's time zone must not matter

    def test_times_are_the_pcs_own_in_any_time_zone(self):
        self.node("""
assert.equal(d.clockText(data, 0), '18:50:00');
assert.equal(d.clockText(data, 1886), '19:21:26');
for (const i of [0, 1, 1886, 5999]) assert.equal(d.parseClock(data, d.clockText(data, i)), i);
for (const bad of ['', null, '25:00:00', '19:61:00', '12:00:00', 'x', '19:21:26x', '20:30:01']) assert.equal(d.parseClock(data, bad), null, bad);
""")

    def test_zoom_and_pan_stay_inside(self):
        self.node("""
assert.deepEqual(d.clampRange(-50, 50, n), [0, 100]);
assert.deepEqual(d.clampRange(5990, 6100, n), [5890, 6000]);
assert.deepEqual(d.clampRange(100, 101, n), [100, 130]);
assert.deepEqual(d.clampRange(-9e9, 9e9, n), [0, n]);
assert.deepEqual(d.zoom(0, n, 1886, 2, n), [0, n]);
for (const at of [0, 1886, 5999]) { const [a, b] = d.around(at, 60, n); assert.equal(b - a, 60); assert(a <= at && at < b); }
""")

    def test_address_round_trip_and_nonsense(self):
        self.node("""
const std = ['fps', 'load', 'clock', 'power', 'hot'];
const s = { from: 1856, to: 1916, at: 1886, show: ['clock', 'vram'], step: 2 };
assert.deepEqual(d.parseState(d.formatState(data, s, std), data, std), s);
const plain = { from: 0, to: n, at: 0, show: std, step: 0 };
assert.equal(d.formatState(data, plain, std), '');
for (const q of ['', '?from=x&to=y', '?from=20:00:00&to=19:00:00', '?show=__proto__,nope', '?at=99:99:99', '?step=-1', '?step=1e9', '?span=60', '?from=<script>'])
  assert.deepEqual(d.parseState(q, data, std), plain, q);
assert.deepEqual(d.parseState('?at=20:30:00&span=60', data, std).at, 5999);
""")

    def test_events_and_gaps(self):
        self.node("""
assert.equal(d.nextEvent(data.events, 0, 1), 1886);
assert.equal(d.nextEvent(data.events, 1886, 1), 1887);
assert.equal(d.nextEvent(data.events, 4838, 1), null);
assert.equal(d.nextEvent(data.events, 4836, -1), 1887);
assert.equal(d.nextEvent([], 5, 1), null);
assert.deepEqual(d.incidents(data.events).map((f) => f.length), [2, 2]);
const fps = d.decode(data.metrics.find((m) => m.id === 'fps'));
assert.deepEqual(d.emptyRuns(fps, 1880, 1960), [[1891, 1960]]);
assert.deepEqual(d.emptyRuns([1, null, 2, null, null], 0, 5), [[1, 2], [3, 5]]);
assert.deepEqual(d.extent([null, 3, 1, null], 0, 4), [1, 3]);
assert.equal(d.extent([null, null], 0, 2), null);
const clock = d.decode(data.metrics.find((m) => m.id === 'clock'));
assert.equal(clock[1886], 457);
""")

    def test_an_empty_or_broken_recording_is_not_used(self):
        self.node("""
assert(d.usable(data));
for (const bad of [null, undefined, {}, { seconds: 0, metrics: [] }, { ...data, metrics: [] }, { ...data, seconds: 10 }]) assert.equal(d.usable(bad), false);
""")

    def test_reading_everything_is_quick(self):
        self.node("""
const t = performance.now();
for (const m of data.metrics) { const v = d.decode(m); d.emptyRuns(v, 0, n); d.extent(v, 0, n); }
assert(performance.now() - t < 500);
""")


if __name__ == "__main__":
    unittest.main()
