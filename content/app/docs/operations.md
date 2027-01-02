# Operations

[Back to the README](../README.md)

- [Durability and buffering](#durability-and-buffering)
- [Collector health](#collector-health)
- [Supported setups](#supported-setups)
- [What has been verified, and how](#what-has-been-verified-and-how)
- [Known limitations](#known-limitations)
- [Releases and versioning](#releases-and-versioning)

Installation, upgrades, repair, rollback, legacy migration, credential rotation, backup/restore,
retention and uninstalling are in [installation](installation.md).

## Durability and buffering

Telegraf collects into an in-memory **output buffer** and writes to InfluxDB in batches. While
InfluxDB or the network is unreachable, the buffer fills; when it is full, the **oldest** metrics
are dropped.

The 2.0 collector sends every reading once per collection interval (`-Interval`, default `10s`). The 1.x HWiNFO plugin sends them **every
second** (`-HwinfoInterval`, default `1s`), whatever `-Interval` is. A typical gaming PC with HWiNFO reports 300-500 readings:
30-50 metrics per second in 2.0, 300-500 with the 1.x plugin. The installer sizes the buffer from the
hardware profile:

```
rate   = readings / sensor interval + (120 + 2 x CPU threads) / Telegraf interval   [metrics/s]
buffer = rate x 60 x OutageMinutes, rounded up to 10 000 (minimum 20 000, maximum 1 000 000)
```

with `OutageMinutes` = 5; the sensor interval is `-Interval`, or `-HwinfoInterval` with the 1.x plugin. On the author's PC the 1.x plugin gives ~437 metrics/s and 140 000 metrics (~5.3 minutes); 2.0 gives a fraction of that, and the minimum of 20 000 covers longer. The generated
`telegraf.conf` states the number and the outage it covers in a comment.

| Situation | Without `-DiskBuffer` | With `-DiskBuffer` |
|---|---|---|
| InfluxDB down < ~5 min | nothing lost | nothing lost |
| InfluxDB down longer | oldest data dropped, shown in **Dropped / failed writes** | kept on disk (bounded by `-BufferLimit` too) |
| Telegraf restarted / PC rebooted during an outage | buffered data lost | kept, sent after the restart |
| PC off / asleep | nothing is collected (shown as a coverage gap) | same |

Options:

- `-BufferLimit <n>`: set the buffer size directly. Memory use grows with it (budget roughly 1 KB per buffered metric when full; [measure it](performance.md) on your PC before raising it a lot).
- `-DiskBuffer`: Telegraf's disk-backed buffer in `C:\ProgramData\wintelefluxana\telegraf\buffer`. Survives restarts; costs some disk writes.
- `-Interval 5s`: twice the resolution for twice the data. With the 1.x plugin, `-HwinfoInterval 2s` halves its data volume.

### Windows events while Telegraf is not running

The event log input subscribes to new events and keeps no position across restarts. Events
logged while Telegraf is not running would therefore be missed: those at boot before the
delayed-start service runs (Kernel-Power 41, EventLog 6008 after a crash) and those while the
service was stopped. `Sync-EventLog.ps1`, run by the service every 2 minutes, sends them:

- It keeps the last event record handled per log in `C:\ProgramData\wintelefluxana\telegraf\eventlog-state.json`.
- It sends collected events (the same selection as the live input) that are newer than that
  record and that were created before the current Telegraf process started.
- The points have the same tags and timestamp as the live input's, verified against Telegraf's
  own output, so an event both saw is stored once. Backfilled points carry `backfill=true`.
- The first run only records the position. After a log is cleared, it starts again from the
  oldest event still in the log.
- At most 2000 events per log and run are sent; any more follow on the next run.

Events that rotated out of the Windows log before Telegraf ran again (a very small or very busy
log, or a PC off for a long time) cannot be recovered.
## Collector health

Telegraf reports on itself (`inputs.internal`): metrics gathered, written and dropped, write errors,
buffer size. Together with "last seen" timestamps, the dashboard's **Collector & pipeline health**
row distinguishes:

| State | How it shows |
|---|---|
| Healthy | Pipeline status OK, coverage ~100%, no drops |
| Stale | NO RECENT DATA for one source while others are fresh (e.g. HWiNFO closed) |
| Missing | Nothing fresh at all; "Last seen" says how long ago |
| Degraded | Drops, write errors, buffer filling |
| Not supported | "not collected": the PC's collector predates self-monitoring |

Details per panel: [dashboard guide](dashboard.md#collector-health-can-i-trust-what-i-see).

On the PC itself, `.\scripts\Get-HwinfoStatus.ps1` (read-only) tells the HWiNFO side apart: missing,
not running, waiting for login, shared memory off, shared memory possibly expired (the free
version's 12-hour limit; never stated as certain), stale, or healthy, plus whether PresentMon
sensors are published. It never restarts HWiNFO or re-enables shared memory.

## Supported setups

| | Supported | Notes |
|---|---|---|
| Windows | 10 and 11, x64 | Windows PowerShell 5.1 (PowerShell 7 works for the scripts; the installer is tested on 5.1). Windows counters are configured with English counter names: see limitations. |
| Sensor source | HWiNFO64 (default) or LibreHardwareMonitor | One per PC ([compared](installation.md#the-collector)). LibreHardwareMonitor exposes fewer sensors; it is included, and PawnIO is an optional separate driver. |
| HWiNFO64 | 7.x / 8.x with shared memory | Only for the HWiNFO source. Pro license for continuous collection. Separate, proprietary software ([licensing](../README.md#hwinfo-licensing)); the installer can install it through WinGet and set it up. Settings keys checked against HWiNFO 8.61. |
| GPUs | NVIDIA (full, incl. nvidia-smi), AMD and Intel (readings of the sensor source only) | PCIe classification: NVIDIA, 1.x plugin only. |
| InfluxDB | 1.x, 2.x, 3.x Core/Enterprise | Tested: 1.13.2, 2.10.3, 3.12.4 Core. |
| Grafana | 10+ | Tested: 13.4.1. Classic JSON dashboard model. |
| Telegraf | 1.40.4 (pinned) | Other versions with `-TelegrafVersion -AllowUnpinnedTelegraf`. |
| Deployment | local stack (recommended for a first install), a server you already run, Docker Compose server ([`deploy/`](../deploy/)) | |

## What has been verified, and how

Each claim in the README's feature list (detailed in [features](features.md)), and what backs it. "Real PC" means a gaming PC with an
AMD Ryzen CPU and an NVIDIA RTX 5090 (and, for discovery, a second PC with an RTX 3080); "CI"
means the GitHub Actions jobs that every change must pass. Checked 2026-12-08 (R2-12.4).

| README claim | Real hardware | Tests (CI) |
|---|---|---|
| **Hardware-aware monitoring:** sensors read from your PC, only what your hardware has | discovery on two PCs; generated config accepted by Telegraf 1.40.4 | profile fixtures, migration tests, every dashboard generated from every fixture |
| One dashboard serves all your PCs | dashboard queries run against a real InfluxDB 1.13 with two hosts | dashboard structure tests (`$host` / `$gpu` filters on every query) |
| **Crash and stability investigation:** events on every graph, incident report | event log collection and markers on the real PC | integration: the incident report finds planted events on InfluxDB 1.x/2.x/3.x |
| Conservative PCIe-recovery classifier | live data on an RTX 5090 | 11 synthetic scenarios through the real Telegraf |
| **Gaming performance and benchmarks:** FPS, frame times, CPU- vs GPU-bound per game | HWiNFO PresentMon data during 3DMark and games (2026-12-08) | dashboard queries with PresentMon fixtures |
| Benchmark sessions with exact statistics and comparisons | sampled statistics on the real PC; exact capture with PresentMon 2.6.1 on a real PC (2026-12-09: a game picked from a capture of every process; a test window measured end to end) | PresentMon CSV parsing, session statistics and coverage in unit tests; the whole elevated pipeline in the lifecycle test with a synthetic capture (automatic attribution over dwm, the busiest stream, exact values). Real frames: `tests\Invoke-FrameCaptureAcceptance.ps1` on a PC with a GPU (run before each release; 2026-12-09: 165 FPS, 1,317 frames, complete). GitHub's hosted runners present no frames (no GPU): the lifecycle test runs that check only where a probe sees frames, and otherwise reports it as not run; benchmark summary in integration |
| **Configuration change tracking:** drivers, BIOS, Windows, hardware, manual notes | the watcher run every 10 minutes by Telegraf 1.40.4 | snapshot comparison and line protocol unit tests |
| **Reliable historical data:** collector health shows fresh / stale / missing | a staged 3-minute InfluxDB outage: no gap, buffer drained ([performance](performance.md)) | coverage panel exact on InfluxDB 1.x/2.x/3.x and through Grafana |
| Outage buffer sized from your PC's real data rate | the same outage: 464 metrics/s with no game running, so the 140,000 limit covers 5.0 minutes (a game adds PresentMon readings: slightly less) | sizing tests: the limit covers 5 minutes at that measured rate; it scales with `-OutageMinutes`, within bounds |
| Optional Grafana alerts | rules pushed to Grafana 13.3.2 and evaluated without errors | every rule query run on InfluxDB 1.x/2.x/3.x; a planted GPU driver event fires its alert; the provisioning file loads and evaluates; "Collector offline" fires for a silent synthetic PC |
| **Flexible self-hosted deployment:** dry run, staged installs with rollback | `-Local` install, upgrades (1.0 to 1.3) and a reboot on the real PC | full lifecycle on a clean Windows runner: install, upgrade, failed upgrade rolled back, uninstall; local stack rollback incl. task definitions |
| Uninstaller removes only what it installed, never another Telegraf | a 2.0 uninstall that keeps the benchmark captures (2026-12-29): HWiNFO and PawnIO left alone | lifecycle test: service, program folder and manifest gone; an install folder holding files it did not create is refused. No test with another Telegraf service installed |
| Protected credentials and verified downloads; TLS with private CAs | ACLs and InfluxDB authentication checked on the real `-Local` install | ACL, download verification and secret escaping tests; gitleaks; CodeQL; release provenance attestation |
| InfluxDB 1.x, 2.x, 3.x, or local | InfluxDB 1.x (Home Assistant add-on) and the local 1.13 | integration against temporary 1.x, 2.x and 3.x servers; Docker Compose examples |
| **Everyday monitoring:** case display, large live tiles for a small screen | every tile checked against live game data, provisioned into the real Grafana | every shape from every fixture; tiles queried on InfluxDB 1.x/2.x/3.x and through Grafana |
| Case display shown full-screen at logon | **no** second screen available: screen listing only | |
| Tray icon: health, dashboard links, update notices | running at sign-in and after upgrades on the real PC, as a standard user with no console window | health from the real Telegraf status file; install, rollback, removal, pause/resume (stopped, start mode restored, one dashboard marker) and a timed benchmark through the elevated script (refused from an unprotected setup folder; saved, two markers) in the lifecycle test; request validation and session state in unit tests. Pausing a `-Local` install: real PC, not CI |
| 2.0: upgrade from 1.x with setup, HWiNFO as the source | one 1.15.0 install upgraded with a development build, 2026-12-29: new readings on the 2.0 dashboard | lifecycle test: 1.x to the collector and back, failed upgrades rolled back, the 1.x profile kept |
| 2.0: LibreHardwareMonitor as the source, without HWiNFO | an install switched from HWiNFO to it and back on the real PC, which has PawnIO (2026-12-29): 270 readings, dashboard complete; game FPS from a small Direct3D 11 test program running at 100 FPS, also during a benchmark. PawnIO installed and removed through setup on a virtual machine (2026-12-29). A physical PC that never had HWiNFO, not yet | lifecycle test: a real install and its uninstall with the real collector on a runner without HWiNFO; delivery verified |
| 2.0: the setup and settings windows | the upgrade above through the setup window; applying changes in the settings window not yet | unit tests of the pages, checks and the parameters passed to the installer |
| 2.0: Start with Windows, the Start menu entry, and the tray running again after an install | entries made and removed, and the tray running after a new install, upgrades and a change of database, 2026-12-29; the start at sign-in not checked separately | lifecycle test: made, kept off, moved from the scheduled task, restored by a failed upgrade, removed; another program's entries left alone. The start itself only where a user is signed in (the step says when nobody was); its retry, and what it reports, in unit tests |
| 2.0: `-Local` from start to finish | InfluxDB and Grafana installed next to a 2.0 collector, dashboard complete, both reachable only from the PC itself and only with a sign-in; then moved to an InfluxDB on another machine, which removed them (2026-12-29) | the local stack test: install, repair, rollback, removal |
| 2.0: sensors that are not collected, panels that are not shown | not yet on a real PC | lifecycle test: in the config, the choices file and the dashboard; kept by an upgrade and a rescan, restored by a failed upgrade; refused with nothing left to collect or an older collector |
| One-line installer | every published release (quick start test) | package smoke test; tampered download refused; arguments passed through |
| Moving an install from before 1.0 (`-MigrateLegacy`) | the second PC, 2026-12-10: its `telegraf` service from a pre-1.0 checkout replaced, the password reused, data arriving | lifecycle: a legacy service replaced, its password reused, its folder removed and config backed up, then uninstalled |
| HWiNFO setup by the installer | WinGet install, settings, Auto Start and a reboot on the real PC | settings, autostart checks and INI write safety in unit tests |
| WireView Pro II panels | **yes** (HWiNFO 8.61, a real device) | found with no flag; a test checks every reading of the real device has a panel |
| Intel CPUs | history of a real Core i9-12900K + RTX 4080 PC (Z690), rebuilt into a sanitized fixture: it showed that Intel reports thermal throttling per core, which the dashboard now counts | hardware tests on that fixture: detection, throttling, E-core clocks, buffer sizing, every tile |
| AMD GPUs | reading names from the AMD iGPU of the real PC (`Throttle Reason - *`, `GPU Memory Usage` in MB); **no** discrete Radeon | synthetic Radeon fixture: limit panels, case display tiles, no nvidia-smi |
| Laptops / integrated graphics only | **no** | synthetic laptop fixture: no GPU, no board chip, no DIMM sensors; everything still generates |
| Interactive installer | numbered fallback | key handling and wizard flows in unit tests |

## Known limitations

- **LibreHardwareMonitor** exposes fewer sensors than HWiNFO, and without the PawnIO driver no CPU, motherboard, fan and memory module sensors. On AMD Zen 4 and Zen 5 the core VID is left out ([why](sensor-mapping.md#core-vid)).
- **HWiNFO free version:** shared memory switches off after 12 hours; collection stops (shown as stale HWiNFO data).
- **Localized Windows:** `inputs.win_perf_counters` uses English counter names; on non-English Windows those panels may be empty. Not tested on a non-English Windows.
- **Sampled PresentMon statistics:** FPS lows cover a short time each (HWiNFO's about a second, the collector's the time since the last gather), not a session ([details](dashboard.md#sampled-statistics)).
- **PCIe classification** is not in the 2.0 collector yet. With the 1.x plugin it is a heuristic based on HWiNFO counters sampled once per second: it flags leads, not faults.
- **Sensor renames** in HWiNFO can hide sensors from the dashboard ([details](customization.md#find-sensor-and-reading-names)).
- **InfluxDB 3 Core** tokens are always admin tokens.
- **1.x and 2.0 readings** are on separate dashboards; only the All PCs overview, the alert rules, incident reports and exports read both.
- **Local stack** stops collecting when the PC is off, and its history is lost with the PC unless backed up.

## Releases and versioning

A merge to `master` that bumps the version and passes the tests produces a GitHub Release automatically:

- Version: [semver](https://semver.org) `MAJOR.MINOR.PATCH` from the `src/VERSION` file (tag `vMAJOR.MINOR.PATCH`): MAJOR for changes that need action from you (parameters, data or dashboard changes that break existing setups), MINOR for new features, PATCH for fixes. Shown by the installer and in generated files.
- Assets: `wintelefluxana-<version>.zip` (only the files needed to run it) and the same file as `wintelefluxana.zip` (for the permanent "latest" download link), each with a `.sha256`; `get.ps1` (the one-line installer); and `wintelefluxana-<version>.sbom.cdx.json`, a CycloneDX SBOM of every third-party component (version, URL, hash, license, and whether every install needs it).
- Provenance: GitHub build attestations for the ZIPs, `get.ps1` and the SBOM; check them with `gh attestation verify` ([security](security.md#checking-where-a-release-came-from)).
- Release notes: the commits since the previous release; for a version that changes how something behaves also written notes ([2.1.2](release-notes-2.1.2.md), [2.1.1](release-notes-2.1.1.md), [2.1.0](release-notes-2.1.0.md), [2.0.1](release-notes-2.0.1.md), [2.0.0](release-notes-2.0.0.md)).

The workflow is described in [development](development.md#releases).
