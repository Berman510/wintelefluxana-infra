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
| Undervolt comparison | done: `/guide-gpu-undervolt.html#example`, three rounds, twelve runs | `docs/evidence/steel-nomad-2026-12-31.json`, `tests/test_undervolt_example.py` |
| Benchmark table picture on `/benchmarking.html` | replaced with the new runs | |
| Passive overhead run | running again since 02:49 on 31 December | |
| Fact-check | done, findings 2 to 20 applied | tests, both browsers |
| Persona and visual review, Lighthouse, both browsers | in progress | |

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

## The undervolt comparison

- Counted: stock, +225 MHz at 950 mV and +100 MHz at 900 mV, three runs each.
- Left out: +150 MHz at 950 mV, because its three runs peaked at different voltages (0.935, 0.995, 0.975 V), and two longer runs that were not the benchmark.
- The seven runs from 01:06 to 01:46 were the trial; they are not used.
- Not shown: stability. It needs weeks of normal play without driver faults.

## Follow-ups

- Effect on frame rates: not measured. Method in `tools/overhead/README.md`; it needs the owner at the PC.
- `fetch.py` and `prepare.py` read 1.x sensor names only; a 2.x recording needs its own reader.
- App: the PC name is stored in two spellings when it has a lowercase letter, so benchmarks go missing on the dashboard. Fix in the app repository, branch `fix/host-name-case`.
