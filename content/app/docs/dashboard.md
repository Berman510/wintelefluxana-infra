# Dashboard guide

[Back to the README](../README.md)

- [Layout](#layout)
- [Case display](#case-display)
- [Collector health: can I trust what I see?](#collector-health-can-i-trust-what-i-see)
- [Investigating a crash, stutter or reboot](#investigating-a-crash-stutter-or-reboot)
- [Gaming, GPU, CPU, memory and power connector rows](#gaming-gpu-cpu-memory-and-power-connector-rows)
- [PCIe recoveries](#pcie-recoveries)
- [Sampled statistics](#sampled-statistics)
- [Multiple PCs and GPUs](#multiple-pcs-and-gpus)
- [Data reference](#data-reference)

> [!NOTE]
> The pictures in this guide show the 1.x dashboard. The 2.0 dashboard ("PC Health & Performance: *PC name*") has the same rows, built from the
> readings of the 2.0 collector, with the differences listed under [the 2.0 dashboard](#the-20-dashboard).

The dashboard (**PC Health & Performance**) is for everyday monitoring and for working out,
afterwards, what happened. Every panel has an **(i)** tooltip saying how to read it and what "bad"
looks like.

Variables at the top: **InfluxDB** (the Grafana datasource), **Host** (the PC) and **GPU** (for PCs
with more than one).

Markers on every graph: **red** = crash-relevant Windows events (GPU driver faults, TDRs, WHEA,
Kernel-Power, unexpected shutdowns, app crashes), **blue** = configuration changes and notes.
Shaded regions run from start to end: **purple** = a benchmark session, **slate** = the PC was off
or asleep (from the shutdown, crash or sleep to the next start), **grey** = collection paused on
purpose from the [tray](tray.md). Only those are shaded: a gap without shading means the data was
not collected or not delivered, and [Collector health](#collector-health-can-i-trust-what-i-see) shows why. Each kind has a
toggle at the top of the dashboard, and shows only the PC chosen in **Host**. **Benchmark start and
stop** (off by default) shows the older start and end lines, with the results; sessions recorded
before 1.7.0 have only those.

How the off-or-asleep regions are found: the collector checks once a minute. A sleep or hibernation
(including a Fast Startup shutdown) comes from the times Windows logs. A shutdown starts at the
shutdown Windows logged; after a crash or power loss nothing is logged, so the region starts when
the collector last ran, up to a minute early. The first region appears after the first restart or
sleep following the install or upgrade.

![GPU temperature and power from 17:40 to 19:20, with a shaded region from about 18:04 to 18:52 bounded by dashed lines, where the PC was off after an unexpected shutdown; the lines are drawn straight across the gap](images/pc-off-region.png)

The shaded band is the time the PC was off: from the last reading before an unexpected shutdown to
the restart. This picture is from 1.12.1, where the lines were drawn straight across the gap. From
1.12.3 a line breaks wherever nothing was collected for more than three collection intervals (at least
2 minutes): the PC off or asleep, collection paused, the collector stopped, or an outage longer than
the buffer. A shorter hole, such as a missed sample, is still bridged, and a zero reading is drawn
as zero. Dashboards from earlier versions keep the old behaviour until the next upgrade or
`rescan-hardware.ps1`.

The first row, **Legend & help** (collapsed: click it to open), explains these markers on the
dashboard itself, with a short how-to and links to these guides.

## Layout

![Overview row over ten minutes with Overwatch: 153 FPS average and 115 FPS 1% low (sampled), no GPU driver faults, hardware errors or crashes, PCIe Gen 5 x16, peak temperatures up to 70 degrees, 0% of the time limited or throttling, peak power 381 W for the GPU and 91.8 W for the CPU, gauges for VRAM, commit charge, RAM and CPU limits, 5.43 A peak pin current](images/dashboard-overview.png)

The screenshots in this guide are from a real gaming PC (Ryzen, DDR5, an RTX 5090 with a WireView Pro II).

| Row | What's in it |
|---|---|
| **Legend & help** (collapsed) | What each marker means, how to use the dashboard, links to the docs and the project. |
| **Overview** | Game FPS / 1% low (sampled), both for the game played longest in the range (named under the value; every game is in **Games in this range**); counts of GPU driver faults, WHEA hardware errors, app crashes / power loss; suspected PCIe recoveries under load; best PCIe link per GPU; peak power with the GPU power limit. Peak-temperature and "% of time limited or throttling" bars. Gauges for peak VRAM, commit charge, RAM, CPU limit use, peak WireView pin current. |
| **Collector & pipeline health** | See [below](#collector-health-can-i-trust-what-i-see). |
| **Gaming** | **Games in this range**: every game played, longest first, with time played (estimated from the number of HWiNFO samples), average FPS and 1% low; FPS and frame time **per game**; **CPU-bound vs GPU-bound** from PresentMon busy/wait times. |
| **GPU** | Temperatures with the driver's slowdown threshold, power with the enforced power limit, clocks and core voltage, utilization, VRAM against the card's total, VRAM module temps, a **limit-reason timeline**, and **PCIe link health**. |
| **GPU power connector (WireView)** | Only with a Thermal Grizzly WireView Pro II: per-pin current and power, pin imbalance, total power and current against the cable's advertised rating, all temperature sensors, pin voltages, fault flags (imbalance, over-current per wire and in total, over-power, chip and probe over-temperature) and fan duty. Informational only: it does not replace the WireView's own protection. |
| **CPU** | Temperatures, power, PPT/TDC/EDC headroom, total CPU vs busiest thread, effective clocks against the frequency limit, a throttling timeline. |
| **System memory & DRAM** | Memory pressure, **commit charge vs commit limit**, DIMM temps and voltages, DDR5 PMIC fault flags, memory clock/timing tiles (they show if the BIOS reset or EXPO/XMP switched off). |
| **Power delivery, motherboard & cooling** | 12 V / 5 V / 3.3 V rails (lowest value per interval, so dips show), CPU and SoC voltages, VRM and board temps, every fan and pump. |
| **Storage** | Drive temperatures, system-drive I/O, SMART health. |
| **Other devices (found by HWiNFO)** | Any device HWiNFO reports that no row above is made for (a fan or pump controller, a flow meter, VRM or chipset sensors, an embedded controller, a battery, an add-on nobody has written panels for): one panel per device and kind of reading (temperatures, power, voltages, currents, clocks, load, other), straight from the hardware scan. A new device shows up here after **Rescan hardware...**, with no flag. Fans are in **Fans & pumps**. |
| **Network** | Throughput per physical adapter (received up, sent down; virtual and VPN adapters hidden), peak rate, packet errors and discards, and the negotiated link speed. Answers "was it lag or the PC?": a stutter with a quiet line is not a download competing with the game. |
| **Windows Event Log & configuration changes** | Errors and criticals, GPU driver / Display / WHEA / Kernel-Power warnings, boot and shutdown events; the change log written by `Add-Annotation.ps1` and `Watch-ConfigChanges.ps1`. |

### The 2.0 dashboard

A PC with the 2.0 collector gets a dashboard of its own, next to a 1.x one it may have had:

- **1.x history**, a menu at the top, opens the PC's 1.x dashboard: it keeps the data up to the upgrade.
- Its panels are made from the scan of this PC's sensors. A reading no panel is made for is in the collapsed row **All other sensors**, by part and unit.
- It has no classification of [PCIe recoveries](#pcie-recoveries) yet: no panel for it and no count in the overview. The link's speed and traffic, and the WHEA errors, are there.
- The readings arrive every 10 seconds by default (1.x: every second).
- What each panel reads: [data model](data-model.md#the-20-dashboard).

### Choosing what it shows (2.0)

With the 2.0 collector, panels and single sensors can be left out, in the settings window or with `install.ps1`
([sensor choices](sensor-choices.md)):

- **A hidden panel** is gone, and so is a row without panels; the others in its line get wider. Its sensors stay in the
  other panels they are in. A sensor that was only in that panel does not move to **All other sensors**.
- **A hidden sensor**, or one that is not collected, is in no panel, legend or list. The other lines of its panels stay as
  they are, with the same names. A panel goes when nothing is left in it, or only a limit line from the GPU driver.
- Where a panel shows the best of several readings (CPU power in **Peak power**), it takes the next one for a hidden one.
- **Hidden is not off:** a hidden sensor is still collected, and has its history when it is shown again.
- The case display ignores what is hidden here, and has no tile for what is not collected.

## Case display

A second, small dashboard for a screen inside the PC case, a bar monitor, a wall tablet or a kiosk:
**Case Display** (uid `wintelefluxana-case`). Large live tiles with a short sparkline,
readable from a distance, refreshed every 5 seconds over the last 5 minutes: CPU and GPU temperature,
game FPS (`no game` when none runs), CPU and GPU load, GPU and CPU power. Tiles a PC has no readings
for are left out.

![The Wide case display during a game: CPU temperature 60 degrees, GPU temperature 57 degrees, 330 FPS, CPU load 19%, GPU load 75%, GPU power 369 W and CPU power 84 W, each with a small graph](images/case-display.png)

The installer generates and provisions it next to the full dashboard (`-CaseDisplay`, default
`Wide`; kept by `-Upgrade`):

| `-CaseDisplay` | Arrangement | For |
|---|---|---|
| `Wide` | one row of tiles | bar screens such as 1920x480 or 1280x400 |
| `Tall` | one column | the same screens mounted upright (480x1920) |
| `Small` | two rows | 800x480, 1024x600 and similar panels, tablets |
| `None` | not generated (a provisioned copy is removed) | |

Signed in, open it as `<Grafana>/d/wintelefluxana-case?kiosk&autofitpanels`: `kiosk` hides
Grafana's menus and `autofitpanels` stretches the tiles to the screen, whatever its resolution. Add
`&var-host=<PC>` when several PCs report to the same Grafana. A screen that nobody signs in on uses
the kiosk link below.

A PC with the 2.0 collector has a case display of its own on a shared Grafana, uid
`wintelefluxana-case2-<name>`, because the shared one reads 1.x data: open it as
`<Grafana>/d/wintelefluxana-case2-<name>?kiosk&autofitpanels` (the installer prints the uid), and give
`Register-CaseDisplay.ps1` the address with `-Url` if you do not use the kiosk link. A local install
keeps `wintelefluxana-case`.

### Kiosk mode setup

A kiosk screen (a monitor in the case, a wall tablet) shows the case display without anyone signing
in. The installer sets this up by itself; the only manual step is choosing the screen.

1. **The kiosk link (automatic).** The installer saves a copy of the case display for this PC
   ("*title* (kiosk): *PC name*", uid `wintelefluxana-kiosk-<pc>`) with the PC, its GPU and the
   datasource written in, and shares that copy as a Grafana **public dashboard**: a secret link that
   opens it without an account. Nothing else in Grafana becomes visible, and the rest of Grafana
   still needs a sign-in. It does this:
   - **Local install:** with the install's own Grafana token (service account `wintelefluxana`,
     kept in an admin-only file in `<DataRoot>\grafana`). An install made before 1.8.0 that asked
     for a Grafana password gets the token after one run with `-GrafanaAdminPassword`.
   - **Your Grafana server:** with the token or user name and password you give the installer to
     send the dashboard (`-GrafanaToken` / `-GrafanaCredential`, or "Send it to my Grafana now").
     Sharing a dashboard as a public link needs an organization **Admin** account (permission
     `dashboards.public:write`); an Editor may send the dashboards but not share them. With an
     Editor, the installer says so and the install goes on without a link. So that this Admin
     role does not cover your own dashboards, give wintelefluxana
     [an organization of its own](installation.md#accounts-wintelefluxana-uses-on-your-servers)
     and a service account that is Admin there only.
   The installer prints the link and records it: upgrades keep it, and the tray's
   **Open case display** opens it. `-NoKioskLink` skips all this (recorded, kept by upgrades).
2. **The screen (one command).** As the user who signs in on this PC:

   ```powershell
   .\scripts\Register-CaseDisplay.ps1               # lists the screens
   .\scripts\Register-CaseDisplay.ps1 -Screen 2     # Edge full-screen on screen 2 at logon, and now
   .\scripts\Register-CaseDisplay.ps1 -Screen 2 -Url <link>   # another address, as given
   .\scripts\Register-CaseDisplay.ps1 -Unregister
   ```

   It opens the kiosk link (taken from the tray's settings; without the tray, pass `-Url` with the
   link the installer printed). This registers a logon task for **your** account (normal rights,
   never SYSTEM) that opens Microsoft Edge in kiosk mode with a profile of its own. Close it with
   Alt+F4 on that screen. If it opens on the wrong screen (possible with different display scaling
   per screen), pass `-Position x,y`. Only screens Windows sees as a normal monitor work: vendor
   LCDs driven by their own software cannot show a browser. With HWiNFO's free version the tiles
   stop updating when its 12-hour shared-memory limit ends.

**What the link shows:** this PC's case display tiles (temperatures, loads, power, FPS), to anyone
who has the link and can reach your Grafana. Treat it like a password for those readings. To take
it back: in Grafana, **Dashboards > Shared dashboards** (or **Public dashboards**), revoke it;
delete the kiosk copy too if you like. The next install or upgrade shares it again unless you
pass `-NoKioskLink`.

**Grafana in Home Assistant:** public dashboards are on in the Grafana add-on (checked with 13.3).
The link uses the add-on's direct port (`https://<home-assistant-host>:3000/api/hassio_ingress/...`),
which is fine for a kiosk browser: it never signs in. In a browser where you are signed in to
Grafana on that port, Grafana refuses the page ("origin not allowed"); see
[installation](installation.md#4-import-the-dashboard).

**When public dashboards are turned off on your Grafana** (`[public_dashboards] enabled = false`,
or a Grafana older than 10), the installer says so. Two ways remain:
- **Turn them on** (Grafana server setting `[public_dashboards] enabled = true`, or the environment
  variable `GF_PUBLIC_DASHBOARDS_ENABLED=true`; restart Grafana), then run the installer again.
- **Anonymous viewing:** every dashboard of the organization becomes readable without signing in.
  On your server: `[auth.anonymous] enabled = true` and `org_role = Viewer` in `grafana.ini` (or
  `GF_AUTH_ANONYMOUS_ENABLED=true` and `GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer`; in the Home Assistant
  add-on, under **Configuration > env_vars**), then restart Grafana. Locally: `install.ps1 -Local
  -GrafanaAnonymous`. Then register the screen with
  `Register-CaseDisplay.ps1 -Screen <n> -GrafanaUrl <Grafana> -HostName <PC>`. Anyone who can
  reach Grafana can then read everything the collector records (process names, event messages,
  hardware details) and send read queries to the datasource: see
  [security](security.md#credentials).

Other tiles or order: `scripts\New-CaseDisplayDashboard.ps1 -Tiles GpuTemp,Fps,GpuPower` writes a
variant (`-Uid` for a separate one); import it like the main dashboard.

## Collector health: can I trust what I see?

An empty panel can mean "nothing happened" or "no data was collected". This row tells them apart.

![Collector health across a 3-minute InfluxDB outage: write errors, the output buffer filling and draining, no gap in the HWiNFO samples](images/collector-health.png)

Above, InfluxDB was stopped for 3 minutes at 15:25:
- Telegraf kept the readings in its buffer, and the buffer fill rose to about 60%.
- The failed attempts show as write errors.
- Once InfluxDB was back, the buffer was written in one burst: the spike in "Written /s".

No samples are missing: the HWiNFO bars have no gap, and coverage stays near 100%.

| Panel | Healthy | What else it can say |
|---|---|---|
| **Pipeline status (last 3 min)** | OK for HWiNFO sensors, Telegraf collector and Windows counters | **NO RECENT DATA** for one source: Telegraf fresh + HWiNFO stale = HWiNFO closed or its shared memory expired; everything stale = Telegraf, the PC or the network is down. |
| **Last seen** | a few seconds ago | How long ago each source last reported (up to 30 days back). Windows events are naturally sparse. |
| **Telemetry coverage** | ~100% | Share of the selected range with data. Below 100% = gaps: PC off or asleep, collector stopped, or an outage longer than the buffer. Counts in other panels only cover the covered part. |
| **Dropped / failed writes** | 0 | Metrics lost because the buffer overflowed, failed writes, failed collections. "not collected" = this PC's collector predates self-monitoring: run `install.ps1 -Upgrade`. |
| **PC uptime** | | A reset you did not cause = an unexpected reboot. |
| **Collector throughput** | gathered ≈ written | Written dropping to 0 while gathered continues = InfluxDB or network problem; data is buffered until the buffer is full. |
| **Output buffer fill** | near 0% | Rises during an outage. At 100% the oldest metrics are dropped. |
| **HWiNFO samples per interval** | steady bars | Zero = a gap in HWiNFO data. |

With HWiNFO Free, HWiNFO goes stale when its session ends (up to 12 hours) while Telegraf and
Windows counters stay fresh: expected, see
[HWiNFO Free or Pro](installation.md#hwinfo-free-or-pro-two-ways-to-use-wintelefluxana).

How long an outage the buffer covers, and the optional disk buffer, are described in
[operations](operations.md#durability-and-buffering).

## Investigating a crash, stutter or reboot

1. Check **Collector health** for the time of the problem: if there was no data, the dashboard cannot tell you what happened then.
2. Set the time picker to the few minutes around it. The red markers show when it happened.
3. **Overview:** any non-zero error tile tells you where to look first.
   - **GPU driver faults** (`nvlddmkm` / `amdkmdag` / Display): the GPU hung. With a GPU overclock or undervolt, go back to stock and test again. At stock, **at the same spot in a game every time**, it is most likely a game or driver bug.
   - **WHEA errors:** CPU, RAM or Infinity Fabric instability (EXPO/XMP, PBO/Curve Optimizer, FCLK) are common causes; a single corrected error is not proof.
   - **Kernel-Power 41 with nothing else logged:** an instant power loss, a hard hang, or a forced power-off; the event alone does not say which. Check the 12 V rails and GPU power transients.
   - **Suspected PCIe recoveries under load:** a lead worth checking (seating, riser, PCIe generation), not proof of a hardware fault.
4. **Peak temperatures** and **time limited/throttling:** was anything hot or throttling?
5. **Commit charge** near 100% is consistent with an out-of-memory crash, not proof of one: check the game's own error message or crash log first. If it was out of memory, enlarge the page file or close background apps.
6. Check the subsystem rows for the exact moment: clocks collapsing, voltages dipping, fans stopping.
7. Check the blue markers: did something change just before the problem started?

`scripts/Get-IncidentReport.ps1` collects all of this into a report for a time window, separating
evidence (what was measured) from inference (what it might mean). See [incidents](incidents.md).

### A real example: two GPU driver faults during a game

![Overview row from 18:50 to 20:30: RDR2 at 142 FPS average, GPU driver faults 4 in red; hardware errors, app crashes and suspected PCIe recoveries 0; no throttling](images/incident-overview.png)

The **GPU driver faults** tile shows 4 (step 3), and nothing else is out of line: no WHEA errors,
no app crashes, no suspected PCIe recoveries, no throttling.

![Windows Event Log table: four Error rows from source nvlddmkm, event ID 153, two at 19:21 and two at 20:10](images/incident-events.png)

The **Windows Event Log** row has them: `nvlddmkm` event 153, twice at 19:21 and twice at 20:10.
The **GPU** row below shows the same two moments as red dashed lines: the clocks, power and VRAM
use drop to near idle while the driver resets the GPU, the PCIe link drops speed, and everything
recovers. The temperatures were moderate (under 82 degrees), the GPU was not throttling, and no
recovery counts as suspected. The screenshots show what happened and rule out heat and throttling;
they do not show the cause. With a GPU overclock or undervolt, going back to stock is the first
test; at stock, a fault at the same spot in the game every time points at the game or the driver.

## Gaming, GPU, CPU, memory and power connector rows

![Gaming row over ten minutes: Overwatch with 153 FPS average and 115 FPS 1% low, up to 330 FPS while playing and 60 FPS in the menus; frame time and CPU-bound vs GPU-bound over time, with a 30-second benchmark as a purple region](images/gaming.png)

![GPU row from 18:50 to 20:30: temperatures, power against the limit, clocks and core voltage, utilization, VRAM in use against the card's total, VRAM module temperatures, the limit-reason timeline and PCIe link health; at 19:21 and 20:10, marked by red dashed lines, two GPU driver faults](images/gpu.png)

The 1.x GPU row in the window of the [example above](#a-real-example-two-gpu-driver-faults-during-a-game). The 2.0 row during a game:

![GPU row over the same ten minutes: temperatures up to 70 degrees at the memory junction, power up to 381 W against the 575 W limit, clocks and core voltage, utilization, VRAM in use against the card's total, VRAM module temperatures and the limit reasons](images/gpu-row.png)

![CPU row over the same ten minutes: package temperature up to 64 degrees, power up to 92 W, headroom to the PPT, TDC and EDC limits, total usage against the busiest thread, effective clocks, no throttling](images/cpu.png)

![System memory and DRAM row: RAM up to 80% used while the game runs, commit charge up to 56% of the limit, DIMM temperatures around 36 degrees, DIMM voltages, no PMIC fault flags, and the memory clock and timing tiles](images/memory.png)

Commit charge stayed far below the limit: memory was not under pressure.

![GPU power connector row from a Thermal Grizzly WireView Pro II: per-pin currents up to 5.4 A, connector power up to 374 W, pin current imbalance up to 1.02 A, connector temperatures up to 36 degrees, pin voltages around 12.1 V, no fault flags](images/wireview.png)

![Power delivery, motherboard and cooling row: 12 V, 5 V and 3.3 V rails, CPU and memory-controller voltages, motherboard temperatures, fan and pump speeds in rpm and fan duty](images/cooling.png)

Every reading without a panel of its own is in the last row, **All other sensors**, which is closed until you open it:

![The row All other sensors, by part and unit, opened: graphs for CPU temperatures, power, voltages, currents, clocks, and load and levels](images/other-sensors.png)

## PCIe recoveries

![PCIe link health: the link drops speed to save power at idle and returns to full speed under load; every recovery is classified as low load or a speed change, none as suspected](images/pcie-health.png)

HWiNFO's **PCIe Recovery Count** (NVIDIA GPUs) counts link retrains since boot. It also goes up when
the link changes speed for power saving and when the driver resets the GPU, so a raw count is not a
fault indicator. A Telegraf processor classifies every increase, per GPU, from fresh readings only:

| Category | Meaning |
|---|---|
| **Suspected (under load)** | GPU at or above the load threshold (default 50%) and the link steady at the highest speed seen for that GPU. Worth investigating. |
| **Link speed change / reset** | The link speed changed around the recovery: power saving, or a driver reset. |
| **Low load** | Below the load threshold. Usually power management. |
| **Unclassified** | Not enough fresh evidence: right after a restart, after a data gap, or without a load reading. |

The first value after Telegraf starts is only used as a baseline, a counter that goes down (reboot,
driver reload) is recorded as a reset, not as recoveries, and points arriving out of order are
ignored. The rules are tested with synthetic scenarios in `tests/fixtures/pcie`.

## Sampled statistics

The game FPS on the dashboard are samples. HWiNFO's PresentMon sensor reports values over its own recent window (for example the 1% low FPS of
the last few seconds); with LibreHardwareMonitor each covers the time since the last gather
([game readings](data-model.md#game-readings)). The dashboard averages those samples, so **"1% low (sampled)" is an
approximation, not the true 1% low of the selected range**. Exact session values need every frame:
use a [benchmark session](benchmarks.md) with a PresentMon capture.

"Reliability Voltage" in the GPU limit timeline is reported as active **all the time** by modern
NVIDIA cards, even at idle; it is drawn in blue and is not a problem.

## Multiple PCs and GPUs

Every PC writes with its own `host` tag (the Windows computer name), so data never mixes.

**Your own Grafana (remote installs): one dashboard per PC.** Each install builds its PC's own
dashboard from that PC's hardware ("PC Health & Performance: *PC name*", uid
`wintelefluxana-pc-<name>`): the PC is fixed (no Host dropdown), and every panel is one this PC's
hardware can fill. With different PCs (an NVIDIA, an AMD and an Intel GPU, a WireView on one of
them), each dashboard has the panels for its own hardware, and installing another PC never
removes any. The shared **All PCs** overview (uid `wintelefluxana-overview2`) shows every PC side by side: when each last sent data,
CPU and GPU temperature, load and power, game FPS and crash events, with a list of the PCs'
dashboards. It reads 1.x and 2.0 PCs: each is one row, tile and line, also a PC upgraded from 1.x,
which has its 2.0 dashboard and its kept 1.x one in the list. A 2.0 PC whose collector runs without
writing readings shows **NO RECENT DATA**. The **All PCs**
menu at the top of every one of them opens the others.

They go to a folder of their own in Grafana:

```text
WTFA
  All PCs
  <PC name>
    PC Health & Performance: <PC name>
    Case Display: <PC name>
    Case Display (kiosk): <PC name>
    PC Health & Performance 1.x: <PC name>     (only a PC upgraded from 1.x)
  <another PC>
    ...
```

An upgrade from 2.0.1 or earlier renames the folder `wintelefluxana` and moves the dashboards. Addresses stay the
same, so links, bookmarks and a kiosk screen go on working. A folder that you renamed keeps your name, and a
dashboard that you moved to another folder stays there. Folders in folders need Grafana 11; before that,
everything is in `WTFA`. A local install has one PC, and its dashboards have no folder. After a hardware change, **Rescan hardware...** in the
[tray](tray.md) (or `rescan-hardware.ps1`) rebuilds this PC's dashboard
([sending it](installation.md#4-import-the-dashboard)).

**A local install** (`-Local`, Grafana on the PC) has one dashboard with the **Host** dropdown,
built from that PC.

On PCs with several GPUs, pick the GPU in the **GPU** dropdown.

**Building a dashboard by hand.** A query is kept if any of the profiles it was built from has the
readings it needs. One shared dashboard for several PCs (as before 1.9.0) needs all their profiles:

```powershell
# profiles for every 1.x PC that has sent data in the last 30 minutes, straight from InfluxDB
# (a 2.0 PC makes its own profile and dashboard: it is named and skipped here)
.\scripts\Get-ProfileFromInflux.ps1 -InfluxUrl http://influx:8086 -Username grafana -AllHosts -OutDir .\output\profiles
.\scripts\New-Dashboard.ps1 -ProfilePath (Get-ChildItem .\output\profiles\*.json).FullName -OutFile .\output\dashboard.json
```

Or `-NoPrune` to keep every panel. `.\scripts\New-Dashboard.ps1 -HostName <PC>` makes a PC's own
dashboard, and `.\scripts\New-OverviewDashboard.ps1` the All PCs overview. `-Redact` on the profile
scripts replaces drive serial numbers and computer names, for sharing.

## Data reference

| Measurement | Source | Tags | Fields |
|---|---|---|---|
| `hwinfo` | HWiNFO via plugin (every second) | `host`, `sensorName`, `readingName`, `unit`, `sensorType`, ... | one of `temp`, `volt`, `fan`, `current`, `power`, `clock`, `usage`, `other`, `none` |
| `gpu_pcie_health` | PCIe classifier (only when a counter increases) | `host`, `gpu` | `recoveries`, `recoveries_under_load`, `recoveries_link_transition`, `recoveries_low_load`, `recoveries_unclassified`, `recoveries_other`, `counter_reset`, `classification`, `gpu_load`, `link_speed_gts`, `link_reference_gts` |
| `internal_agent`, `internal_write`, `internal_gather` | Telegraf self-monitoring | `host`, `output`/`input` | gathered/written/dropped counts, errors, buffer size and limit |
| `win_eventlog` | Event Log subscription | `Source`, `EventID`, `Level`, `LevelText`, `Channel`, `host` | `Message`, `Data_*` |
| `nvidia_smi` | nvidia-smi (NVIDIA only) | `name`, `index`, `uuid`, `pstate`, ... | clocks, power and `power_limit`, temps and `temperature_slow_threshold`, `memory_total`, PCIe link, `driver_version`, ... |
| `wtf_annotation` | `Add-Annotation.ps1`, `Watch-ConfigChanges.ps1` | `host`, `kind`, `category` | `title`, `text` |
| `wtf_benchmark` | benchmark scripts | `host`, `benchmark`, `session`, `status` | `text`, [session values](data-model.md#a-benchmarks-result) |
| `cpu`, `mem`, `disk`, `diskio`, `system`, `win_*` | Telegraf / Windows performance counters | | |
| `win_services` | service state | `service_name` | `state`, `startup_mode` |
