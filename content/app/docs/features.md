# Features

[Back to the README](../README.md) · [Download the latest release](https://github.com/Berman510/wintelefluxana/releases/latest) · [Installation guide](installation.md)

wintelefluxana is self-hosted observability for Windows gaming PCs. It records hardware telemetry, game performance, Windows events and configuration changes so you can investigate problems after they happen, compare hardware or software changes, and monitor your PC in everyday use.

This catalog describes the functionality in 2.0. An install that stays on the 1.x HWiNFO plugin has no choice of sensors and panels, and keeps the 1.x dashboard. Hardware-specific features depend on the readings your hardware exposes through the sensor source, Windows and, for NVIDIA-specific metrics, `nvidia-smi`. Features marked optional require additional configuration or tools. See [Operations](operations.md#what-has-been-verified-and-how) for validation evidence and limitations, and the [roadmap](roadmap.md) for work not yet released.

## Contents

- [Hardware discovery and telemetry](#hardware-discovery-and-telemetry)
- [Dashboards and visualization](#dashboards-and-visualization)
- [Gaming performance and benchmarking](#gaming-performance-and-benchmarking)
- [Crash investigation and incident reports](#crash-investigation-and-incident-reports)
- [Configuration change tracking](#configuration-change-tracking)
- [PCIe diagnostics](#pcie-diagnostics)
- [GPU power connector monitoring](#gpu-power-connector-monitoring)
- [Collector health and data durability](#collector-health-and-data-durability)
- [Alerting](#alerting)
- [Case displays and kiosk mode](#case-displays-and-kiosk-mode)
- [Windows notification-area application](#windows-notification-area-application)
- [Multi-PC and multi-GPU monitoring](#multi-pc-and-multi-gpu-monitoring)
- [Installation and deployment](#installation-and-deployment)
- [Maintenance and recovery](#maintenance-and-recovery)
- [Security and privacy](#security-and-privacy)
- [Customization and automation](#customization-and-automation)
- [Compatibility and resource use](#compatibility-and-resource-use)
- [Release engineering and validation](#release-engineering-and-validation)

## Hardware discovery and telemetry

- Two sensor sources, one per PC, read by the project's own collector ([the two compared](installation.md#the-collector)):
  - **HWiNFO64** (default) through its shared memory: the most readings.
  - **LibreHardwareMonitor**, built in, for a PC without HWiNFO: fewer readings, no time limit, and the optional PawnIO driver for the CPU, motherboard, fan and memory module sensors.
- Discovers the hardware and sensor readings the source gives rather than relying on a fixed sensor list for one PC model.
- Generates a reusable hardware profile and hardware-aware Telegraf configuration and Grafana dashboards. Profiles can also be supplied from earlier discovery or reconstructed from recently collected InfluxDB data.
- Collects every reading the source gives, including those without a dashboard panel of their own; with HWiNFO, while its shared memory is available.
- Any sensor can be [turned off](installation.md#choosing-sensors-and-panels): it is then not stored at all.
- Lists the kinds of important readings this PC has no value for, with the reason, in the installer's summary and the tray.
- Collects Windows counters independently of the sensor source, including CPU, memory, swap/page file, uptime, disk, disk I/O, network and selected Windows service status.
- Collects NVIDIA driver telemetry through `nvidia-smi` when supported; omits this input on systems without it. The collector does not require an NVIDIA GPU.
- Collects selected Windows System and Application events, including crashes, hangs, hardware and GPU faults, and boot/shutdown events.
- One collection interval for sensors and Windows counters (default 10 seconds, `-Interval`). With HWiNFO the readings are as recent as its own polling. (The 1.x plugin: every second, `-HwinfoInterval`.)
- Preserves timestamps and host identity in the database for historical analysis rather than only presenting current readings.

### Hardware and system coverage

The following metrics are collected or visualized when the corresponding sensors are available. Not every GPU, motherboard, DIMM or drive exposes every reading.

| Subsystem | Metrics and diagnostics |
|---|---|
| CPU | Package/die/control and core temperatures; package and rail power; aggregate and busiest-thread utilization; average and per-core effective clocks; frequency limits; AMD PPT/TDC/EDC and thermal-limit utilization; AMD HTC/PROCHOT and Intel thermal throttling/critical-temperature flags; P-core/E-core readings where exposed. |
| GPU | Core, hotspot, memory-junction and per-module temperatures; board/rail power; enforced power limit and TDP percentage where available; core and memory clocks; voltage; core, memory-controller, PCIe bus and D3D utilization; dedicated VRAM usage and capacity; boost/limiter reasons, including applicable AMD throttle reasons. |
| GPU PCIe | NVIDIA link generation/width, link speed, traffic, recovery and error counters; classification of recovery events on the 1.x plugin (see below). |
| System RAM | Physical memory load, committed memory, commit limit and headroom, page-file usage, memory clock and primary timings, memory-controller and fabric clocks when exposed. |
| DIMMs | DDR4/DDR5 temperature sensors, DDR5 PMIC output voltages and overtemperature/overvoltage/undervoltage flags where available. |
| Motherboard and PSU | Board, socket, chipset and VRM temperatures; reported 12 V, 5 V and 3.3 V rails; CPU, SoC and memory-controller voltages. |
| Cooling | Reported motherboard, GPU, controller fan and pump RPM; historical behavior and changes alongside load and temperatures. |
| Storage | NVMe/SATA drive temperatures, available SMART health/life/spare/warning readings, Windows system-drive read/write throughput; additional disk and I/O counters stored in InfluxDB. |
| Network | Per-physical-adapter receive/transmit throughput, peak rates, packet errors/discards and negotiated link speed; virtual/VPN and inactive adapters filtered from the dashboard as applicable. |
| Windows | Uptime, selected service status, resource counters, and selected System/Application event records. |
| GPU connector | Optional Thermal Grizzly WireView Pro II readings (see below). |
| Game performance | FPS (HWiNFO's PresentMon support, or with LibreHardwareMonitor the PresentMon the collector runs), frame time, pacing and CPU/GPU busy/wait statistics by application. |

Software sensor readings are diagnostic evidence, not a replacement for electrical test equipment, hardware protections or model-specific operating limits.

See [Dashboard guide](dashboard.md), [Customization](customization.md) and [Installation](installation.md).

## Dashboards and visualization

- Automatically generated **PC Health & Performance** dashboard, using available sensor families to omit unsupported panels and queries.
- Overview of the selected time range: sampled FPS and lows, fault counts, best PCIe link, peak power and temperatures, time spent limited/throttling, peak VRAM/RAM/commit charge and other available limit gauges.
- Dedicated collector/pipeline, gaming, GPU, optional GPU connector, CPU, memory/DRAM, power/board/cooling, storage, network and Windows event/configuration sections.
- Historical time range selection, time-series charts, stats, gauges, peak bars, state timelines and tables; per-panel descriptions explain units, normal behavior and limitations.
- Peak or minimum aggregation for relevant sensor families (for example temperature peaks and voltage minima) rather than averaging all transients away. Events shorter than the sampling window can still be missed.
- Host, GPU and datasource selectors; support for monitoring multiple PCs from one generated dashboard.
- Timeline annotations for crash-relevant events, configuration changes/manual notes, benchmark sessions and collection pauses, plus event/change/session tables. A collapsed **Legend & help** row at the top explains the markers on the dashboard itself, with a short how-to and links to the guides. **Version note:** in Grafana 13 the markers are drawn from v1.4.3 on; v1.4.0–1.4.2 recorded them (and filled the tables) but Grafana 13 did not draw them.
- Optional separate compact case-display dashboard (see below).
- [Canvas overview](canvas-dashboard.md): the PC drawn as a picture with live values, a state for each part, and a status card that names the most important problem. It opens first; [the full dashboard can instead](canvas-dashboard.md#opening-first).
- Panels and single sensors can be [hidden](dashboard.md#choosing-what-it-shows-20) from the dashboard and shown again with their history.
- An upgraded PC keeps its 1.x dashboard as history, next to the new one.
- Dashboard JSON export, manual import, Grafana API import or local provisioning; customizable titles, UIDs and datasource selection.
- Grafana checked before installing (address behind a proxy such as Home Assistant, token or password, permissions, datasource); a dashboard edited in Grafana is kept, added next to the new one, or replaced on request, on a remote server and locally.

![Overview row over ten minutes with Overwatch: 153 FPS average and 115 FPS 1% low (sampled), no GPU driver faults, hardware errors or crashes, PCIe Gen 5 x16, peak temperatures up to 70 degrees, 0% of the time limited or throttling, peak power 381 W for the GPU and 91.8 W for the CPU, gauges for VRAM, commit charge, RAM and CPU limits, 5.43 A peak pin current](images/dashboard-overview.png)

See [Dashboard guide](dashboard.md) and [Customization](customization.md).

## Gaming performance and benchmarking

### Continuous game-performance history

When the sensor source gives game readings (HWiNFO with its PresentMon support on, or the collector's own PresentMon with LibreHardwareMonitor), as far as it has them:

- Per-game presented and displayed FPS, including the distinction relevant to frame generation and display behavior.
- Sampled average FPS, 1% and 0.1% lows over short recent windows.
- Frame-time and pacing graphs, including slow-frame statistics and animation error where reported.
- CPU Busy, GPU Busy and wait-time analysis to help distinguish CPU-bound, GPU-bound and pacing-related performance issues.
- Correlation with CPU/GPU clocks, utilization, temperatures, power, memory pressure and other telemetry on the same historical time range.
- Exclusion of common desktop processes, browsers and launchers from game statistics; customizable process exclusions.
- Optional `-PresentMon` to retain gaming panels before a game has been observed. HWiNFO's PresentMon support must be configured separately as needed. With LibreHardwareMonitor the game readings and their panels are on by default, and `-PresentMon:$false` turns them off.

![Gaming row over ten minutes: Overwatch with 153 FPS average and 115 FPS 1% low, up to 330 FPS while playing and 60 FPS in the menus; frame time and CPU-bound vs GPU-bound over time, with a 30-second benchmark as a purple region](images/gaming.png)

### Repeatable benchmark sessions

- Named timed or open-ended sessions, optional start delay, game selection and notes.
- Start/end times and configuration snapshots to record the hardware/software conditions of each run.
- Default sampled statistics from the PC's game readings, plus telemetry from InfluxDB for the time the measured program was drawing, or for the whole session without exact capture (GPU temperature/hotspot, power, clock, load; CPU temperature/power and peak memory use as available).
- Optional exact frame-time analysis with Intel's PresentMon console app: set up by the installer (`-FrameCapture`, off by default; a copy already on the PC is found and used, otherwise the pinned, SHA-256- and signature-verified version is downloaded) into an admin-only folder, and then used by every benchmark, from the CLI or the tray; or Intel's signed copy with `-PresentMonPath` (each session runs its own checked copy from an admin-only folder). Every program is captured and the game found by the frames it drew, also a test that opens its own program later (3DMark); another recorded program can be measured afterwards, from the tray or with `Stop-Benchmark.ps1 -App`. Raw frame CSV retained. The dashboard's exact columns are generated only with frame capture.
- Average FPS from frame count/total frame time, percentile-based 1% and 0.1% lows, frame-time percentiles and stutter counts in exact mode. These definitions are documented and may differ from other benchmark tools.
- Configurable long-frame exclusion, reporting excluded and invalid frames; separate capture duration and wall-clock session duration.
- Explicit GPU selection or selection of the busiest GPU with ambiguity flagged; one application selected for sampled FPS, rather than averaging unrelated applications together.
- Occupied-interval coverage calculation, largest telemetry gap, incomplete-data warnings and failed-query reporting.
- Local atomic session records, in an admin-only folder per account for benchmarks with administrator rights (the tray's) and in the profile for others, optional local-only sessions, InfluxDB session markers/results, and resynchronization of unsent results without intentional duplicate points.
- Interrupted-session handling after Windows restarts (verified across a real full shutdown), recovery of available PresentMon capture, and process identity checks before stopping a capture process.
- List sessions, inspect detailed results/configuration, and export CSV/JSON.
- Compare baseline and candidate sessions with absolute/relative metric changes, better/worse/within-noise classification, configurable noise threshold, configuration differences and comparability warnings. Export comparison as Markdown, CSV or JSON.

Sampled FPS statistics are **not** exact whole-session frame percentiles. Exact capture is tested with fixtures, a synthetic capture through the whole pipeline in CI, and real frames on a real PC (GitHub's runners present none): see [Operations](operations.md#what-has-been-verified-and-how). Sessions can also be started and stopped from the tray icon (exact values too, with frame capture set up).

See [Benchmarks](benchmarks.md) for commands, statistical definitions and interpretation.

## Crash investigation and incident reports

- Historical correlation of game crashes, hangs, driver timeouts, black screens, unexpected reboots, thermal behavior and hardware errors.
- Collection of selected Windows event categories, including GPU driver faults/TDRs, WHEA, application errors/hangs, unexpected shutdowns and planned boot/shutdown events.
- Event log backfill for selected events logged while Telegraf was not running, including early boot events; subject to retained Windows logs and delivery limits.
- Overview fault counts, uptime, peak temperatures/power, throttling, memory pressure and PCIe diagnostics for the selected period.
- On-demand `Get-IncidentReport.ps1` for a custom time range or a window before/after an incident.
- Coverage and gaps assessed independently for Windows and sensor data; missing/failed queries and truncated results explicitly identified.
- Per-GPU attribution of readings; driver thresholds/power limits paired only when hardware identity matches unambiguously.
- Context including configuration changes from the preceding seven days and relevant Windows events, thermals, voltage minima, commit/VRAM pressure, PCIe and optional WireView readings.
- Conservative rule-based findings separating **evidence**, **inference** and **next steps** rather than claiming to establish the root cause automatically.
- Markdown and JSON reports; optional ZIP diagnostic bundle with event CSV and a contents manifest with SHA-256 hashes.
- Optional redaction of identifiable information across report formats, with a pre-write leakage check. Review reports before sharing; third-party event text can contain unexpected sensitive information.

No kernel-dump analysis, automatic repair or guaranteed root-cause identification is claimed. Full reports require an elevated shell or explicitly supplied database credentials. See [Incidents](incidents.md).

## Configuration change tracking

Automatic configuration snapshots are compared every ten minutes by default; the first snapshot establishes a baseline without generating changes.

| Category | Automatically tracked |
|---|---|
| GPU drivers | Driver versions for detected GPUs (NVIDIA through `nvidia-smi`, others through Windows). |
| Firmware | BIOS version/date and NVIDIA VBIOS. |
| Hardware | CPU, motherboard and GPU models. |
| Memory | DIMM count, total capacity and configured memory speed. |
| GPU power | NVIDIA power limit. |
| Windows | Windows build, hardware-accelerated GPU scheduling and active power plan. |
| Monitoring software | HWiNFO and Telegraf versions. |
| Updates | Windows updates and Microsoft Store app updates, at the time Windows installed them; Microsoft Defender definitions in the table only. |
| Programs | Programs installed, updated or removed, as in Windows' installed apps. |

- Detected changes stored as timestamped annotations with old/new values.
- Manual timestamped annotations with titles, descriptions and categories for changes that software cannot detect (overclocks, undervolts, cables, cooling, reseating hardware, game patches, etc.).
- Change history table and timeline annotation support; configuration snapshots also accompany benchmark sessions and incident reports.
- Read-only snapshot inspection and configurable change-watch disabling (`-NoConfigWatch`).
- No automatic claim to detect every BIOS setting, curve optimizer value, fan curve or game setting; use manual notes for these.

See [Change tracking](annotations.md).

## PCIe diagnostics

The classification below needs the 1.x plugin: the 2.0 dashboard shows the link's speed and traffic, but [does not classify recoveries yet](dashboard.md#the-20-dashboard).

For supported GPU recovery counters, particularly NVIDIA GPUs:

- Historical PCIe link speed, best observed generation/width and recovery/error counter changes.
- Telegraf Starlark classifier processes recovery increments separately per GPU using fresh load and link-speed evidence.
- Categories distinguish suspected recoveries under load at a steady reference speed, link-speed change/reset activity, low-load recoveries and unclassified events.
- Configurable GPU load threshold (default 50%).
- Handles initial baselines, counter resets, missing/stale samples, out-of-order points and data gaps conservatively.
- Dashboard charts and overview counts, incident-report integration and optional alert rule.

![PCIe link health](images/pcie-health.png)

A recovery classification is an investigation lead, not proof of an unstable link or faulty hardware. See [PCIe recoveries](dashboard.md#pcie-recoveries).

## GPU power connector monitoring

Optional hardware integration for the **Thermal Grizzly WireView Pro II**, when HWiNFO exposes compatible sensors:

- Current on the six 12V-2x6 power pins and peak per-pin current.
- Highest-to-lowest pin current spread, using grouped readings as an approximation of simultaneous imbalance.
- Total connector current and power, with the advertised cable power rating where available.
- Connector input/output and external probe temperatures when connected.
- Per-pin voltage minima.
- WireView fault/alarm flags including temperature, total/single-wire overcurrent, overpower and current imbalance where available.
- Fan header duty.
- Optional pin-current alert; `-WireView` retains panels before a device is detected.

Checked with a real WireView Pro II on HWiNFO 8.61: it is found with no flag, its data is collected as soon as HWiNFO sees it, and every one of its readings has a panel. Only one application can access the device's COM port at a time. Monitoring is informational, not an electrical safety guarantee or a substitute for the device's own protection.

See [Customization](customization.md#thermal-grizzly-wireview-pro-ii), [Dashboard guide](dashboard.md) and [Alerting](alerting.md).

## Collector health and data durability

- Telegraf runs independently as a dedicated Windows service, with boot startup and service recovery settings.
- Internal health metrics track gathered, written and dropped metrics, input/output errors and buffer utilization.
- Pipeline status, per-source last-seen timestamps, selected-range coverage, uptime, throughput and HWiNFO sample count panels distinguish missing data from an absence of recorded events.
- InfluxDB output health is filtered separately from the optional local tray-status file output.
- Reset-aware counter handling so normal collector restarts do not automatically appear as dropped data.
- Hardware-profile-based estimated metric rate used to size the output buffer for a configurable outage duration (default five minutes, subject to configured bounds and actual data rate).
- Optional disk-backed output buffer survives collector restarts; both memory and disk buffers are bounded and can lose old metrics when full.
- Batched delivery and automatic retry through Telegraf; visible backlog and write failures during outages.
- Event log backfill every two minutes, per-log record checkpoints, bounded catch-up and deduplication-compatible tags/timestamps. Recovery cannot include events that have already rotated out; checkpointing does not establish exactly-once durable delivery.
- Read-only `Get-HwinfoStatus.ps1` distinguishes missing installation, stopped process, waiting for login, shared memory disabled/unavailable/possibly expired/stale, healthy readings and PresentMon availability.
- An optional credential-free local status stream supports tray health even when InfluxDB cannot be reached.
- Collection paused from the tray is drawn on the dashboard as a grey **Collection paused** region, so an intentional gap is not mistaken for an outage.
- The time the PC was off or asleep is drawn as a **PC off or asleep** region (shutdown, crash or sleep to the next start), and each benchmark session as a purple region from start to end.

![Collector health during a staged outage](images/collector-health.png)

Nothing can collect live sensors while the PC is off, and buffered data may be lost beyond configured capacity. See [Operations](operations.md#durability-and-buffering).

## Alerting

Optional Grafana alert rules, not enabled automatically. Grafana must be running to evaluate them.

| Alert | Condition monitored |
|---|---|
| GPU driver fault or timeout | Selected GPU driver and display-driver events. |
| WHEA hardware error | Hardware error events. |
| Unexpected restart | Kernel-Power 41 or EventLog 6008 events. |
| GPU temperature | Sustained high hotspot or memory-junction readings. |
| CPU temperature | Sustained high CPU control/package readings. |
| 12 V rail | Reported voltage below configured threshold, ignoring zero-value sensor gaps. |
| PCIe recoveries | Suspected recoveries under load. |
| Telemetry dropped | Reset-aware increase in InfluxDB output drop counters. |
| Input failing | Excessive errors from an individual Telegraf input. |
| HWiNFO stopped | HWiNFO input ceases delivering readings. |
| Collector offline (opt-in) | Expected-online hosts with no recent metrics; limited to the configured lookback (currently 24 hours). |
| WireView pin current (opt-in) | Current above the configured pin threshold. |

- Per-host rules, host regex filters, optional excluded rules and configurable temperature/voltage/current thresholds.
- One set of rules for 1.x and 2.0 PCs on the same server; PCIe recoveries are watched on 1.x PCs only.
- API installation or provisioning-file generation; uses Grafana notification policies and configured contact points.
- Ordinary no-data state defaults to OK for PCs that are switched off; explicit expected-online monitoring available for hosts intended to remain running.
- Query errors remain visible, and threshold guidance must be adapted to the actual hardware.
- HWiNFO Free expiration can trigger a data-stopped rule as expected; mute or exclude this rule for session-only monitoring if desired.

See [Alerting](alerting.md) for evaluation windows, provisioning and notification setup.

## Case displays and kiosk mode

- Separate compact **Case Display** dashboard with large, readable live tiles and sparklines.
- Available CPU/GPU temperatures, CPU/GPU load, CPU/GPU power and game FPS (with a no-game state).
- Hardware-aware tile selection; configurable tile selection/order and custom UID when generating variants.
- Wide, Tall and Small layouts for bar displays, portrait screens, small case monitors and tablets; can disable generation with `-CaseDisplay None`.
- Five-second dashboard refresh and short recent history; Grafana kiosk/autofit URL options for full-screen display.
- Kiosk link made by the installer: the case display fixed to this PC, shared as a Grafana public dashboard, so a kiosk screen needs no sign-in and nothing else in Grafana is exposed; locally and on a Grafana server (Home Assistant included). Anonymous viewing documented as the fallback.
- Optional user-context logon task via `Register-CaseDisplay.ps1` to open Microsoft Edge kiosk mode on a selected Windows monitor (the kiosk link by default); manual position override and unregister option.
- Dashboard shortcut from the tray when a URL is configured.

The kiosk dashboard works on displays Windows recognizes as normal monitors, not every proprietary USB case LCD. Physical second-monitor autostart validation is still outstanding. See [Case display](dashboard.md#case-display).

## Windows notification-area application

Part of the program `wintelefluxana.exe`, together with the setup and settings windows ([the app](installation.md#the-app)). Installed by default (`-Tray:$false` leaves it out).

- At-a-glance collector, sensor and InfluxDB status: a bar-chart icon with a green, amber or red status dot, a grey pause badge or a blue "starting" arrow; a three-line tooltip, descriptive menu lines and warning notifications on transitions.
- **Pause and resume collection** (UAC prompt per action). Local installs stop Telegraf, then the local Grafana and InfluxDB; remote installs stop Telegraf only. HWiNFO is never touched. A pause lasts until you resume, also across restarts (the installer option "Stay paused after a restart", on by default). The paused span is marked on the dashboard.
- Reads bounded, rotated, allowlisted local Telegraf health records and service status, without database credentials or direct database queries.
- Dashboard and case-display shortcuts, double-click to open the main dashboard; **Settings...** opens the [settings window](installation.md#the-settings-window): general, sensors, dashboard, database, Grafana and case display.
- GitHub release checks with cached results, and an update window with a link to the release page. **Update** downloads the signed package, checks it, installs it and upgrades with your settings, after the UAC prompt; nothing is downloaded or installed without a click ([updates](tray.md#updates)).
- Settings and Rescan hardware use normal UAC and checks the recorded setup tree/ancestor permissions before starting the installed installer.
- Runs as a normal signed-in user, not elevated; one configured user per PC, or every user who signs in (`-TrayAllUsers`), with a per-session single-instance mutex.
- [Starts with Windows](tray.md#starting-with-windows) from the PC's startup items (can be turned off), and right after an install; **wintelefluxana** in the Start menu opens it; upgrade restart handling and removal through the installer/uninstaller.
- Suppresses warning balloons and scheduled update checks in detected full-screen/presentation states.
- Exiting the tray does not stop collection or the local stack.
- **Export diagnostics:** this PC's measurements for a window as CSV with the incident report, in one ZIP: shareable (an allowlist of hardware telemetry, checked for this PC's identifiers before it is saved) or full ([how](tray.md#exporting-diagnostics)).
- **Benchmarks:** start (name, game, length, delay, notes), stop or cancel a session; the game is found automatically and can be changed afterwards; a timed session stops itself and its result line appears as a notification. Sessions are files shared with the CLI, so a tray restart, a reboot or a crash loses nothing; a session cut short by a restart is shown and finished as interrupted.

No privileged IPC broker is shipped: pause/resume and benchmark actions run admin-only scripts through a normal UAC prompt, and nothing privileged runs in the background except a timed session waiting for its length. **Export diagnostics** (the last 30 minutes, around a crash event, or a typed range) runs the same way, through UAC, and saves a ZIP in the user's profile. Annotation creation is not a tray feature in this release: it remains a CLI workflow; see [Tray design](tray-design.md) for gated future work. See [Tray guide](tray.md) for installation and usage.

## Multi-PC and multi-GPU monitoring

- Centralized collection from multiple Windows PCs into one InfluxDB instance, with a host tag identifying each PC.
- One reusable dashboard with host, GPU and datasource selectors.
- Merge hardware profiles from multiple PCs or discover profiles from InfluxDB (`Get-ProfileFromInflux.ps1 -AllHosts`).
- Preserve panels needed by other PCs with extra profiles, or use `-NoPrune` when generating a dashboard without a complete inventory.
- Per-GPU queries and identity-aware PCIe processing, benchmark GPU selection and incident attribution.
- Remote Grafana dashboard and optional case-display URLs; local-only deployments also supported.

Mixed-host sampling intervals, system-drive selections and hardware-specific thresholds are not fully individualized in every shared dashboard/alert query. Hardware profile coverage matters; adding a host to InfluxDB does not automatically add all of its panels to an already-pruned dashboard. See [Multiple PCs and GPUs](dashboard.md#multiple-pcs-and-gpus) and [Customization](customization.md).

## Installation and deployment

### Choose where to store and visualize telemetry

| Deployment | What is included |
|---|---|
| Local (`-Local`, recommended for a first install) | Automated installation of InfluxDB 1.13.2 and Grafana 13.4.1 on the PC, authenticated database, provisioned datasource and dashboards, boot-start scheduled tasks running at below-normal CPU priority. |
| Existing server (if you already run InfluxDB and Grafana elsewhere) | Connect the Windows collector to an existing InfluxDB and use an existing Grafana. History and dashboard remain accessible when the gaming PC is off, provided the server stays running. |
| Docker Compose server | Separate examples for InfluxDB 1.x, 2.x and 3 Core with Grafana, pinned container images, persistent volumes, environment configuration and provisioning folders. |
| Existing home server/NAS | Works with a compatible reachable InfluxDB and Grafana, including an existing Home Assistant InfluxDB add-on. No special Home Assistant integration is required or supplied. |

All deployments still require the Windows PC to be running to collect live telemetry. Local history should be backed up before reinstalling Windows. Local InfluxDB listens on loopback only; Grafana defaults to loopback, with optional private-network access (`-GrafanaLan`). Optional anonymous Grafana viewing (`-GrafanaAnonymous`) requires an informed choice: it exposes datasource reads, not just the displayed dashboard panels. The local Grafana datasource is read-only.

### Guided or automated setup

- Downloadable versioned release ZIP and stable latest-release URL; optional one-line PowerShell bootstrapper with version-specific ZIP hash verification.
- Manual download, checksum and provenance verification alternative; source checkout also supported.
- [Setup window](installation.md#the-setup-window) with checks on the way, a summary, a dry run, progress and log; the same questions in a console for those who prefer it.
- Signed Windows Installer package (MSI) that brings the setup files and opens setup.
- Noninteractive flags for automated deployments; missing required inputs produce actionable errors instead of prompting indefinitely.
- Optional PawnIO driver install for LibreHardwareMonitor, through WinGet and only after agreeing.
- Optional HWiNFO setup assistance:
  - Detects installed, running and portable HWiNFO copies; explicit path override for portable/nonstandard installations.
  - Offers installation through the official WinGet package with consent, or directs users to the official download page.
  - Checks shared-memory availability and freshness, HWiNFO executable signature before launching, and intended interactive user identity.
  - Offers targeted configuration changes while HWiNFO is closed: shared memory, sensors-only mode, autostart, minimize at startup and minimize instead of closing. Backs up configuration and verifies settings; leaves unrelated settings and licensing alone.
  - Checks for autostart problems including disabled entries, incorrect paths/accounts and unsuitable task time limits.
  - Provides guidance for enabling HWiNFO PresentMon support separately.
  - Never bundles HWiNFO, automatically upgrades a compatible installation or circumvents its licensing limits. It is removed only on request (`uninstall.ps1 -RemoveHWiNFO`), only when the installer itself installed it and that install is unchanged, through HWiNFO's own uninstaller.
- InfluxDB version detection and credential validation via a test write (except generation-only mode).
- `setup-influxdb.ps1` provisions supported database/bucket settings and credentials/tokens on an existing server, including InfluxDB 2.x's database-to-bucket mapping for InfluxQL. Supported scopes differ by server version.
- Configurable database/bucket, organization, service name, directories, dashboard title/UID/datasource, collection intervals, buffer size, optional inputs and local retention.
- Generates hardware profile, Telegraf config and dashboard JSON; optional Grafana API import or local provisioning.
- Stages and verifies downloads, validates generated config with actual Telegraf input checks, and verifies startup/delivery after installation. A missing read credential may limit delivery verification; the installer reports that distinction.

See [Installation](installation.md) and [Docker Compose deployment](../deploy/README.md).

## Maintenance and recovery

- Upgrade and repair modes reuse recorded settings and installed credentials where applicable; explicit options allow changing supported settings.
- `-WhatIf` for planning; `-GenerateOnly` for generating configuration and dashboards without deployment or database test writes; `-Validate` for preflight and validation without installing the collector. See the installation guide for the precise side effects of each mode.
- Dedicated service name and managed program/data paths, ownership manifest and checks for conflicting existing services/tasks.
- Staged installation, protected backup copies, transactional service/configuration replacement, verification and automatic rollback on covered failure paths.
- Local stack transaction support restores prior task definitions and running states and restores managed program/configuration state when possible. Does not guarantee rollback across incompatible database-format migrations.
- Protected installation journal and recovery information for failed/interrupted installs; recovery guidance in the installation documentation.
- Bounded backup retention: latest three managed backups by default, with program files retained in the newest; older backups retain configuration/profile/scripts as documented.
- Documented credential rotation, backup/restore and retention procedures. Local retention defaults to 30 days and can be set to another duration or indefinite history; remote retention depends on the server configuration.
- Legacy service migration support (`-MigrateLegacy`), explicit keep/force choices and ownership checks. Legacy migration was exercised on a real PC (2026-12-10): see [Operations](operations.md#what-has-been-verified-and-how).
- Selective, manifest-guided uninstall: wintelefluxana itself always goes; frame capture, the local InfluxDB and Grafana, their history, reports, HWiNFO and the PawnIO driver are listed with a choice each (history, HWiNFO and PawnIO kept by default), and what is kept is recorded for a later uninstall or install. A resource is removed only with evidence that this install made it (the program a service runs, the script a task starts, a firewall rule's program, HWiNFO's own uninstall entry); names or paths alone are not enough, and anything uncertain is kept with the reason. Only files and folders wintelefluxana creates are deleted from its data folder; anything else in it is kept. A record or manifest a non-administrator could have changed is refused before anything changes. HWiNFO's license and settings are never touched. Coexistence with an unrelated Telegraf instance is intended, but the full second-service uninstall scenario remains an outstanding validation item.
- Structured installer exit codes distinguishing verified success, unverified success and failure/recovery categories; documented for automated deployments.

See [Installation](installation.md), [Operations](operations.md) and [Troubleshooting](troubleshooting.md).

## Security and privacy

- Standard collection is handled by the dedicated LocalSystem Telegraf service; the tray runs without elevation. No privileged tray broker is included; tray actions that need administrator rights (Settings, pause/resume) go through UAC.
- Installed collector configuration and credentials are restricted to SYSTEM/Administrators; generated Telegraf config uses placeholders, and the ownership manifest is designed not to contain credentials.
- Protected configuration/backup creation, credential escaping for TOML and Telegraf environment expansion, SecureString handling and scrubbing of sensitive values in relevant error messages.
- Credentials in InfluxDB URLs rejected; HTTPS with private CA support and certificate validation retained. Plain HTTP to a remote endpoint is supported but warned against because it is unencrypted.
- Local InfluxDB authentication, distinct local Telegraf read/write and Grafana read-only accounts, and protected administrator credentials. Remote credential permissions depend on the InfluxDB version and administrator configuration; InfluxDB 3 Core tokens are administrative.
- Optional local Grafana LAN access limited by the configured private-network firewall rule; anonymous viewing explicitly affects the telemetry read-access boundary.
- The app and the collector are signed and checked file by file before and after they are copied. Pinned dependency versions and SHA-256 verification; Authenticode verification for Telegraf and HWiNFO executable launch where applicable. HWiNFO is independently installed through WinGet and remains separately licensed.
- Release ZIP checksums, CycloneDX SBOM and GitHub build provenance attestations; manual verification available with the GitHub CLI. The convenience `irm | iex` command does not itself verify the bootstrapper's attestation before execution.
- Bootstrapper verifies and extracts the ZIP from the same protected open handle, rejects archive path escapes, validates protected destination permissions and stages replacements with recovery; launches Windows PowerShell by absolute path.
- Checks owner/ACLs and rejects unsafe links in managed privileged trees; the installer stops when a folder above them would let a non-administrator replace them. Only SYSTEM, Administrators and TrustedInstaller count, not a single account. See [Security](security.md) for the exact boundary and remaining limitations.
- Tray status and settings files expose a deliberately limited set of non-secret values; health data is explicitly allowlisted and tested against the pinned Telegraf binary.
- Hardware and performance data stays in the chosen InfluxDB deployment. Telemetry can include PC names, device identifiers, hardware serials and Windows event messages; use profile/report redaction and review outputs before sharing.
- Local Grafana is configured with usage reporting and update checking disabled. The tray performs GitHub release checks; installation/downloads use external package sources. This is self-hosted software, not a claim that the entire stack makes no outbound requests.
- HWiNFO is proprietary and not redistributed. Assisted installation/configuration was confirmed permissible by the HWiNFO developer; users remain responsible for their licensing.

See [Security](security.md), [Installation](installation.md) and [vulnerability reporting](../.github/SECURITY.md).

## Customization and automation

- Reuse, edit and regenerate schema-versioned hardware profiles; discover profiles from InfluxDB, including multiple hosts; redaction options for sharing profiles.
- Hardware-aware panel pruning, `-NoPrune` generation and explicit `-PresentMon` / `-WireView` overrides for optional sensors.
- Reusable dashboard generation helpers (`DashboardKit.psm1`) for custom selectors, queries, statistics, time series, gauges, state timelines, tables, thresholds and mappings.
- Custom dashboard titles, UIDs, datasource names, and case-display tile selections/layouts. Use distinct UIDs for variants; regeneration of the same UID may overwrite manual Grafana edits.
- Configurable monitoring intervals, buffer/retention settings, selected Windows services and PCIe classifier load threshold. Some options are available directly in the generator rather than the top-level installer.
- Optional automatic configuration watcher and customizable PresentMon application exclusions.
- Separate CLI scripts for database setup, configuration generation, dashboard import, annotations, benchmark sessions/comparisons, incident reports, alerts, HWiNFO status and case-display registration.
- Documented noninteractive install and exit codes for scripting; examples and Docker Compose configurations included in release archives.

See [Customization](customization.md), [Development](development.md), and [Installation](installation.md).

## Compatibility and resource use

| Component | Current support / evidence |
|---|---|
| Windows | Windows 10/11 x64; Windows PowerShell 5.1 is the installer baseline; PowerShell 7 script tests also run in CI. English performance-counter names are used, so localized Windows remains a limitation. |
| HWiNFO (default source, optional) | Supported 64-bit shared-memory interface; installed/portable discovery. Free is suitable for troubleshooting sessions up to 12 hours of shared-memory availability; Pro for continuous collection beyond that limit. |
| LibreHardwareMonitor (the source without HWiNFO) | Included. Fewer readings than HWiNFO; PawnIO driver optional but needed for CPU, motherboard, fan and memory module sensors. |
| CPU/GPU hardware | Hardware-aware AMD/Intel CPU and NVIDIA/AMD/Intel GPU readings as exposed by the sensor source. NVIDIA-specific driver and PCIe data depends on compatible counters. Physical and synthetic validation are different; see Operations for the hardware matrix. |
| InfluxDB | 1.x, 2.x and 3.x through InfluxQL for reads; integration tested against 1.13.2, 2.10.3 and 3.12.4 Core. Enterprise is a supported target in documentation, not the same as a separately tested Enterprise deployment. |
| Grafana | Classic JSON dashboards, documented for Grafana 10+; current integration version 13.4.1. See the marker-rendering version note above. |
| Telegraf | Pinned version 1.40.4; explicit override for other versions with signature checks, without implying equivalent integration coverage. |
| Local stack | InfluxDB 1.13.2 and Grafana 13.4.1; tray (on by default), kiosk display and server-side Grafana alerts. |

Performance is a design goal, not a universal guarantee. A documented 3.5-hour local-stack measurement of 1.x on a Ryzen 9850X3D / RTX 5090 system recorded approximately 0.08% of whole-CPU utilization for Telegraf, InfluxDB and Grafana combined, excluding HWiNFO and its collector plugin. Their combined median working sets were approximately 460 MB. The 2.0 tray measured about 55 MB working set in one short idle test (the PowerShell tray: about 140 MB). These measurements are machine- and workload-specific, and are not proof of zero gaming FPS or frame-time impact.

See [Performance](performance.md), [Supported setups](operations.md#supported-setups) and [Known limitations](operations.md#known-limitations).

## Release engineering and validation

These are distribution and maintenance features, not additional monitoring capabilities.

- Semantic-versioned GitHub releases from merged, validated changes to `src/VERSION`; stable and version-specific download names, release notes, checksums, bootstrapper and SBOM.
- Reproducible installation ZIP for identical Git trees and versions; automated comparison against the CI-tested ZIP hash before publication.
- Fast release path uses a successful same-repository PR CI run only when the merged tree matches the tested tree and required checks pass; fallback to successful master CI.
- Draft publication, asset verification, partial-release recovery and latest-release selection based on commit ancestry.
- GitHub build provenance attestations for release ZIPs, bootstrapper and SBOM.
- Windows PowerShell 5.1 and PowerShell 7 Pester tests, PSScriptAnalyzer, real Telegraf checks, InfluxDB 1/2/3 and Grafana integration, install/upgrade/rollback/uninstall lifecycle, real local stack testing, Compose checks, secret scanning and release-package/README quick-start testing.
- Hardware-profile fixtures (real captured/sanitized profiles and synthetic profiles), PCIe classifier scenarios, security and lifecycle regression tests; maintained dependency manifests and Dependabot configuration.
- User guides, troubleshooting, contribution and vulnerability-reporting documentation, and a tracked roadmap with implementation and validation status.

Every release is published only after its full PR CI run passes. Passing CI is not evidence that every hardware combination has been exercised. See [Development](development.md), [Operations](operations.md#what-has-been-verified-and-how), and the [release history](https://github.com/Berman510/wintelefluxana/releases).
