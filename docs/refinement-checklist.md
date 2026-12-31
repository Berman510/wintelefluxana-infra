# Website refinement, second phase: checklist and decisions

State file for branch `refine/website-phase-2`. The first phase is in [redesign-checklist.md](redesign-checklist.md).

## Status

| Item | Status | Evidence |
|---|---|---|
| Hero: facts that wrap one by one, Canvas picture higher | done | starts at 480 px instead of 570 at 1348×926 |
| Shorter "It all runs on your own PC" | done | four benefits; details on download, compatibility, get-started, how-it-works; old anchors kept |
| Incident wording checked against the data | done | `tests/test_demo.py` checks the numbers |
| 1.x resource figures off the homepage | done | kept, labelled 1.x, in how-it-works, configuration, FAQ, benchmarking, comparison |
| `/demo.html` | done | tests, Edge and Firefox interaction runs |
| Overhead tool and test method | done | `tools/overhead/` |
| About: why it was built | done | |
| Undervolt case study | waiting for new Steel Nomad runs (stock and three undervolts, frame capture on) | see below |
| Benchmark table picture on `/benchmarking.html` | replace with the new runs | it shows "no capture" in every exact column |
| Passive overhead run | stopped early for the benchmarks; run it again | |
| Fact-check and persona reviews | stopped for the benchmarks; start again | |
| Independent reviews, Lighthouse, both browsers | in progress | |

## Data found

| Session | Resolution | Usable for |
|---|---|---|
| Red Dead Redemption 2, 5 December 2026, 18:50 to 20:30, two driver failures | 1 s, complete except three single seconds; frame rate only while the game draws | the demo |
| 3DMark Steel Nomad, 17 and 27 December 2026, four tagged runs of 100 to 512 s | sampled only | nothing published: no stock run, no score, no frame capture, settings not recorded |

## Decisions

- **The original one-second data still exists**, so the demo uses it. Nothing was read from screenshots.
- **The data is a script file**, because the site's security policy allows no data requests and stays as it is.
- **No chart library.** Reasons in `tools/telemetry-demo/README.md`.
- **Corrected claims.** Video memory does not fall "in the same moment" as the clocks but 14 seconds later. "Overheating and the power limit are not
  the explanation" became a statement about what the readings show.
- **New finding:** the memory clock ran at 1,775 MHz until 19:31:57 and at 1,750 MHz afterwards. The second failure came after that step. The cause of the step is unknown.

## Missing for an undervolt case study

The claimed result (+250 MHz, flat at 950 mV, Steel Nomad 14,671) is in no file or recording found. Needed: at least three stock and three tuned
runs of the same test, interleaved, with **frame capture on**; the 3DMark result files; the curve and offset written in the run notes; room temperature;
the same driver; and some days of normal play without driver faults afterwards.

## Follow-ups

- Effect on frame rates: not measured. Method in `tools/overhead/README.md`; it needs the owner at the PC.
- `prepare.py` with a real 2.x diagnostics export: not tried.
