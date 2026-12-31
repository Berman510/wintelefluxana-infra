"""The undervolt comparison on /guide-gpu-undervolt.html must say what docs/evidence/steel-nomad-2026-12-31.json holds."""
import html
import json
import re
import statistics
import unittest

from helpers import ROOT

RUNS = json.loads((ROOT / "docs/evidence/steel-nomad-2026-12-31.json").read_text(encoding="utf-8"))["runs"]
PAGE = (ROOT / "site/guide-gpu-undervolt.html").read_text(encoding="utf-8")
SECTION = PAGE[PAGE.index('<h2 id="example"'):PAGE.index('<h2 id="stability"')]


def table(text):
    return [[html.unescape(re.sub(r"<[^>]+>", "", c)) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row)]
            for row in re.findall(r"<tr>(.*?)</tr>", text.split("<tbody>")[1], re.S)]


def volts(values):
    return f"{min(values):.3f} to {max(values):.3f} V"


class UndervoltExample(unittest.TestCase):
    def setUp(self):
        self.average, self.every = [table(t) for t in re.findall(r"<table.*?</table>", SECTION, re.S)]
        self.counted = lambda s: [r for r in RUNS if r["setting"] == s and not r["left_out"]]

    def test_averages_are_of_three_complete_runs(self):
        self.assertEqual([r[0] for r in self.average], ["Stock", "+225 MHz, 950 mV", "+100 MHz, 900 mV"])
        for setting, *cells in self.average:
            runs = self.counted(setting)
            self.assertEqual(sorted(r["round"] for r in runs), [1, 2, 3])
            self.assertTrue(all(r["scene_s"] == 60 and r["sensor_readings"] >= 5 for r in runs))
            mean = lambda k: statistics.mean(r[k] for r in runs)
            self.assertEqual(cells, [f"{mean('score'):,.0f}", f"{mean('fps'):.1f}", f"{mean('fps_1pct_low'):.1f}", f"{mean('power_w'):.0f} W",
                                     volts([v for r in runs for v in r["voltage_v"]]), f"{mean('hot_spot_max_c'):.1f} °C"])

    def test_every_benchmark_run_is_listed_and_a_dropped_one_says_why(self):
        runs = [r for r in RUNS if r["scene_s"] == 60]
        self.assertEqual(len(runs), 12)
        self.assertEqual(self.every, [[r["setting"], str(r["round"]), f"{r['score']:,}", f"{r['fps']:.1f}", f"{r['power_w']:.0f} W", volts(r["voltage_v"]),
                                       "no" if r["left_out"] else self.over(r)] for r in runs])
        self.assertEqual({r["setting"] for r in runs if r["left_out"]}, {"+150 MHz, 950 mV"})

    @staticmethod
    def over(run):
        cap = re.search(r"(\d+) mV", run["setting"])
        above = round(max(run["voltage_v"]) * 1000) - int(cap[1]) if cap else 0
        return f"yes, up to {above} mV over" if above > 0 else "yes"

    def test_the_setting_left_out_did_not_repeat(self):
        runs = [r for r in RUNS if r["setting"] == "+150 MHz, 950 mV"]
        self.assertEqual([r["voltage_v"][1] for r in runs], [0.935, 0.995, 0.975])
        stock = statistics.mean(r["effective_clock_mhz"] for r in self.counted("Stock"))
        self.assertAlmostEqual(runs[1]["effective_clock_mhz"] - stock, 130, delta=5)
        self.assertEqual({r["memory_clock_mhz"] for r in RUNS}, {1750})

    def test_the_conclusions_follow_from_the_runs(self):
        fps = lambda s: {r["round"]: r["fps"] for r in self.counted(s)}
        stock, fast, cool = fps("Stock"), fps("+225 MHz, 950 mV"), fps("+100 MHz, 900 mV")
        change = lambda a: (statistics.mean(a.values()) / statistics.mean(stock.values()) - 1) * 100
        spread = lambda a: (max(a.values()) / min(a.values()) - 1) * 100
        hot = lambda s: statistics.mean(r["hot_spot_max_c"] for r in self.counted(s))
        self.assertAlmostEqual(hot("Stock") - hot("+100 MHz, 900 mV"), 8, delta=0.5)
        watts = lambda s: statistics.mean(r["power_w"] for r in self.counted(s))
        self.assertTrue(all(fast[i] > stock[i] for i in stock))
        self.assertAlmostEqual(change(fast), 1.7, delta=0.05)
        self.assertAlmostEqual(change(cool), -6, delta=0.1)
        self.assertLess(max(spread(stock), spread(fast)), 0.5)
        self.assertAlmostEqual(spread(cool), 2.6, delta=0.05)
        self.assertAlmostEqual(watts("Stock") - watts("+225 MHz, 950 mV"), 44, delta=0.5)
        self.assertAlmostEqual(watts("Stock") - watts("+100 MHz, 900 mV"), 123, delta=0.5)


if __name__ == "__main__":
    unittest.main()
