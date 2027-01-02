# Tray icon

An icon in the Windows notification area: whether collection is working, links to the dashboards,
pause and resume, benchmarks, settings, and a notice when a new release is out. A new install adds it
by default (since 1.8.1) for whoever is signed in at the console. It is a convenience: everything it shows or
does has a way without it (below), and closing it changes nothing about collection.

Design, security reasoning and the phases after this one: [tray-design.md](tray-design.md).

The tray is part of the program `wintelefluxana.exe` ([the app](installation.md#the-app)), new in 2.0. An install without that program, such as one
from a source checkout, uses the PowerShell tray of 1.x. It has the same menu, wording and rules, so this page holds for both. What differs is
under [Limits](#limits) and [Security](#security).

## Turning it on and off

A new install adds it unless you pass `-Tray:$false` or untick it in setup. With nobody signed
in at the console (a remote or scripted install), it is left out and the installer says how to add
it, unless the install asks for [the tray for every user](#for-every-user). To add it to an existing install, or remove it, from an elevated PowerShell:

```powershell
.\install.ps1 -Upgrade -Tray                      # for whoever is signed in at the console
.\install.ps1 -Upgrade -Tray -TrayUser alice      # for another account on this PC
.\install.ps1 -Upgrade -TrayAllUsers              # for every account that signs in to this PC
.\install.ps1 -Upgrade -TrayAllUsers:$false       # back to one account (the one signed in, or -TrayUser)
.\install.ps1 -Upgrade -Tray:$false               # remove it
```

Run these in `C:\Program Files\wintelefluxana\setup`, or the same through the one-line installer:
`& ([scriptblock]::Create((irm https://github.com/Berman510/wintelefluxana/releases/latest/download/get.ps1))) -Upgrade -Tray`.
The [settings window](installation.md#the-settings-window) has it on the **General** tab. Upgrades keep the choice:
an install without the tray does not get it by an upgrade.
It starts at that user's sign-in, and right after installing if they are signed in.
`uninstall.ps1` removes it.

### Starting with Windows

The tray is one of the PC's startup items, `wintelefluxana` (Settings > Apps > Startup, or Task Manager >
**Startup apps**), and needs no scheduled task. **wintelefluxana** in the Start menu starts it when it is not running, and opens its settings.

```powershell
.\install.ps1 -Upgrade -TrayStartup:$false        # do not start it with Windows
.\install.ps1 -Upgrade -TrayStartup               # start it with Windows
```

- The settings window has the same as **Start with Windows**. Upgrades keep the choice.
- Turned off in Windows' own list, it stays off through upgrades, until `-TrayStartup` or the settings window turns it on.
- Windows starts the item for everyone who signs in. For an account the tray is not for, it ends at once, without a
  window or an icon. One you start from the Start menu runs for any account.
- An upgrade from a version with a scheduled task removes that task. If the task was turned off, the tray stays off.
- After an install the installer starts the tray for whoever had one running and whoever it is for, waits a few seconds
  and looks whether it still runs. If it does not, it tries once more and then says so.

The PowerShell tray (an install without the app) keeps its scheduled task; `-TrayStartup:$false` needs the app.

### For every user

With `-TrayAllUsers` (**Tray icon for every user** in setup and the settings), the tray starts at each person's
own sign-in, in their own session, not elevated, from the [startup item](#starting-with-windows)
(the PowerShell tray: from a scheduled task for the **Users** group). Everything in it works for each of them: health, links, pausing, benchmarks
and diagnostics exports. Each action that needs administrator rights still asks Windows for them,
and acts for the account whose tray asked: an export can be read by that person only, and a
benchmark is kept for that person. A standard (non-administrator) account gets the same actions:
someone types an administrator's password at the prompt (see [below](#benchmarks) for where its
benchmarks are kept). It needs nobody signed in at install time, so it also suits remote or
scripted installs. Upgrades keep the choice.

## What it shows

The icon is a small bar chart with a status badge: the worst of three lines in its menu.

![The tray icon's menu: collector, HWiNFO and InfluxDB healthy; open the dashboard or the case display, pause, start a benchmark, export diagnostics, check for updates, settings, rescan hardware and exit](images/tray-menu.png)

| Line | Green dot | Amber dot | Red dot | Blue arrow ("starting") |
|---|---|---|---|---|
| **Collector** (the Telegraf service) | running and reporting | | stopped, missing, or no report for 3 intervals (at least 45 s) | not reported yet |
| **HWiNFO** | readings arriving | the count stopped increasing: HWiNFO closed, or the Free version's 12-hour limit; or a game's frames are recorded under another program's name (below) | | not configured, or not enough samples yet |
| **InfluxDB** | data written | write errors, data dropped, or the buffer filling | | nothing to write yet, or Telegraf just restarted |

A grey pause badge means collection is paused on purpose (below). The blue arrow means "not known
yet", never "fine". A balloon appears when the state goes from green to amber or
red, not while a game or presentation runs full screen (Windows' quiet mode).

**With the 2.0 collector** the second line follows the collector's own report. It is called **HWiNFO**, or **Sensors** on a
PC that uses LibreHardwareMonitor instead. It turns amber when:

- two gathers in a row gave no readings: HWiNFO is closed (or the Free version's 12 hours are over), LibreHardwareMonitor
  could not read the sensors, or no sensors were found;
- readings were read but could not be stored, or came with errors;
- the collector stopped reporting while Telegraf goes on (said after 45 seconds, or ten intervals when they are shorter).

When the status cannot be read at all, the compiled tray says so in the first line and in the tooltip, and calls the other two
unknown: it never leaves the last known state there.

**Not measured: ...** appears below the three lines when the last hardware scan found no value for some kinds of
readings, such as CPU temperatures, with the reason: for example that the PawnIO driver is not installed. Choose it for the
full list and what to do. It does not change the icon: a PC can be healthy without them.

**A game under the wrong name.** HWiNFO can record a game's frames under another program's name (seen with 8.70: hours of
a game under `powershell.exe`). The **Gaming** panels leave desktop programs out, so they are empty although everything
seems to work. Once a minute the tray compares the program HWiNFO names with the one in front: when that one keeps the GPU
busy and the named one does not use it, three times in a row, the HWiNFO line turns amber and a balloon says so once you
leave the full-screen game. Restart HWiNFO: from then on the game has its own name. What was recorded before keeps the
wrong one.

The menu also has **Open dashboard**, **Open case display** (its [kiosk link](dashboard.md#kiosk-mode-setup) when the installer made one, also for a Grafana server; otherwise the local case display), **Pause collection** /
**Resume collection**, **Start benchmark** / **Stop benchmark**, **Change the game of the last benchmark** (when there is a choice), **Export diagnostics**, **Check for updates**, **Settings...**, **Rescan hardware...** and **Exit**. Double-click
opens the dashboard. Hovering shows the three lines.

**Rescan hardware...** is for after you add, remove or change hardware (a GPU, a WireView Pro II,
a fan controller, a drive): it asks first, then runs `rescan-hardware.ps1` as administrator (a UAC
prompt) from the setup folder. That reads the sensors again, lists the devices that came or
went, and rebuilds this PC's dashboards with the install's settings: the panels of every device
found, with no flag for any of them (one no panel is made for appears in **All other sensors**; on a 1.x dashboard, under **Other devices**). The
service is not touched: it already sends every sensor that is not turned off. A local install's Grafana gets the
new dashboards straight away; with your own Grafana they are sent there when the install has a
saved token (given once with `-GrafanaToken`), otherwise the window says which files to import
([how](installation.md#4-import-the-dashboard)).

The PowerShell window that **Rescan hardware...** opens (with the PowerShell tray, **Settings...** too) closes by itself 15 seconds after
the work is done (any key closes it sooner). It stays open until you press Enter when something
failed, or when it ends with something for you to do, such as files to import.

## Pausing collection

**Pause collection...** stops collecting until you resume (Windows asks for administrator rights):

| Install | Paused | Never touched |
|---|---|---|
| Local (`-Local`) | Telegraf, then the local Grafana and InfluxDB | HWiNFO |
| Remote InfluxDB/Grafana | Telegraf only | HWiNFO, your InfluxDB and Grafana |

The icon shows the grey pause badge. **Resume collection...** starts everything again (InfluxDB
first). A pause lasts until you resume it, **also across restarts**: the service and the local
tasks are set not to start at boot until you resume, which puts back how they started. To have a
restart end a pause instead (everything starts at boot as usual), untick **Stay paused after a
restart** in **Settings...** (the installer option `-ResumeAfterRestart`).

The paused span appears on the dashboard as a grey **Collection paused** region (written by
Telegraf once it runs again, so the gap does not look like an outage). An upgrade or repair also
ends a pause.

Without the tray, from an elevated PowerShell:
`& 'C:\Program Files\wintelefluxana\tray\Set-Collection.ps1' -Action Pause` (`-KeepAfterRestart:$false` or `:$true` overrides the install's choice for that pause),
and `-Action Resume`.

## Benchmarks

**Start benchmark...** asks for:

| Field | What for |
|---|---|
| **Name** | use the same name before and after a change, to [compare](benchmarks.md#listing-and-comparing) the runs |
| **Game** | **Detect automatically** (the default) finds the game by the frames it draws, also a game or test that opens later, as [in 3DMark](benchmarks.md#3dmark-and-other-tests-that-open-their-own-program). Or pick an open program from the list, or type a name: the program's name, not the game's title (a window title typed in full is recognised). The program of the last benchmark is chosen again while it is running. Without [frame capture](benchmarks.md#setting-up-frame-capture) the tray asks before it starts for a program that is not running, because that one has FPS only if it starts in time |
| **Length** | seconds; 0 runs until you choose **Stop benchmark** |
| **Delay** | seconds to switch to the game before the session starts |
| **Notes** | what is being tested, for example a driver version |

Windows then asks for administrator rights: the session reads the collector's InfluxDB credentials,
as `Start-Benchmark.ps1` does in an elevated PowerShell. Whichever account approves the prompt, the elevated process
writes in no profile: the session is kept in `%ProgramData%\wintelefluxana\users\<your SID>`, which only
administrators can change and you can read. Sessions you started without administrator rights, and those from before 2.0.1, are in your
profile. The tray, `Get-Benchmark.ps1` and `Compare-Benchmark.ps1` list sessions from both places, but the tray
stops only those in the first one; for the others it [says what to do](benchmarks.md#interrupted-sessions). Uninstalling keeps that folder
unless all local data is removed (`-RemoveData`). With the tray for every user,
the session is for the account whose tray started it.

While it runs, the menu shows **Stop benchmark: name (elapsed)...** and **Cancel benchmark** (kept,
marked aborted), and the tooltip says a benchmark is running. If its frames cannot be captured although
[frame capture](benchmarks.md#setting-up-frame-capture) is set up, it goes on without exact FPS, and a notification says why. A session with a length stops by
itself. When it ends, a notification shows the result line (FPS, GPU temperature, length), unless a
game is full screen.

**Which one was the game?** With frame capture every program's frames are recorded. When more than one drew for a while, the
tray shows them after the benchmark, with their frames, for how long they drew and their average FPS, once nothing fills the screen any more. The
[likely one](benchmarks.md#which-program-is-measured) is measured already: **Keep this result**, or closing the window,
needs nothing more. If you pick another one, Windows asks for administrator rights once more, and its result replaces the
session's. **Change the game of the last benchmark...** in the menu shows the same choice again. The choice is in the compiled
tray; the PowerShell tray shows the result, and `Stop-Benchmark.ps1 -App` changes it.

The session appears on the dashboard as a purple region, and its results in
`Get-Benchmark.ps1` / `Compare-Benchmark.ps1`.

**Restarts and crashes:** the session is a file in `%ProgramData%\wintelefluxana\users\<your SID>\benchmarks`
(shared with the scripts), so the tray always shows what is on disk: exiting or restarting the tray
loses nothing. If Windows restarted or crashed during a session, the tray says so when it starts
and offers **Finish benchmark cut short by a restart...**, which records it as `interrupted` with
the restart time ([details](benchmarks.md#interrupted-sessions)). The Fast Startup caveat there
applies: a plain **Shut down** keeps Windows' boot time, so that session looks still running; stop
it normally.

You cannot start a benchmark while collection is paused, or pause collection while a benchmark
runs: the session would have no data. With [frame capture](benchmarks.md#setting-up-frame-capture)
set up (`-FrameCapture`), sessions from the tray capture every frame too (the tray runs them
elevated), and the temperatures, power and load are those of the time the game was drawing.

## Exporting diagnostics

**Export diagnostics** saves this PC's data for a time window as one ZIP, to look at elsewhere or to
send to a vendor or a forum:

- **Last 30 minutes...**
- **Around a crash:** the crash events of the last 24 hours, newest first: GPU driver faults and
  timeouts, WHEA hardware errors, restarts without a shutdown, application crashes and hangs (the
  sources of the dashboard's red markers, read from Windows' own logs). One exports 10 minutes
  before it to 2 minutes after.
- **Custom range...:** type the start and end as you would say them: `30 minutes ago`, `now`,
  `yesterday at 10pm`, `last monday 22:30`, `noon`, `3 days ago`, or a date such as
  `2026-12-08 21:14`. A time of day alone is the most recent one (`10pm` in the morning is last
  night's). The dialog shows the times it understood, in local time, before anything runs.
- **Open exports folder:** `%LOCALAPPDATA%\wintelefluxana\exports`.

Each opens the same dialog, filled in, with a choice of two kinds of export:

- **Shareable** (the default), for a vendor, a forum or a bug report: hardware telemetry, event
  sources and IDs, marker kinds. No names, serial numbers, messages or notes.
- **Full**, for your own analysis: everything recorded for this PC in the window, including its
  name, event messages and serial numbers. Do not post it.

Reading InfluxDB needs the collector's credentials, so **Export (administrator)** asks through UAC
and opens a window that shows the progress; it closes by itself when the export is done. The export
is made and checked in an admin-only folder; the tray then copies the finished ZIP into your exports
folder, checks that the copy is identical (SHA-256), and offers to show it in File Explorer.
Collection goes on meanwhile. Nothing is uploaded anywhere.

The ZIP holds:

| File | What |
|---|---|
| `report.md`, `report.json`, `events.csv` | the [incident report](incidents.md) for the window: findings, Windows events, configuration changes, data coverage |
| `metrics\<measurement>.csv` | the measurements of the export schema (below), for this PC only: time in UTC, then tags, then fields |
| `manifest.json` | the export schema version, the privacy mode, the window, per measurement its status, resolution, rows, first and last time and the limits reached, and the SHA-256 of every file |
| `README.txt` | how to read the files, and what was cut short, failed or had no data |

A measurement's status is `ok`, `empty` (no data in the window), `truncated` (a limit cut it short:
the manifest says which limit and the last time it reaches), `failed` (the query failed: the
manifest gives the kind of failure, never the error text) or `absent` (InfluxDB has no such
measurement). A privacy problem is never one of these: it stops the export, and nothing is saved.

### What a shareable export holds, and what it does not

The export schema (version 1) names every measurement exported and, for a shareable export, every
tag and text field it keeps. Numeric fields are always kept. Everything else is never queried.

| Measurement | Tags kept | Text kept |
|---|---|---|
| `hwinfo` (1.x) | sensorName, sensorInst, readingName, unit, sensorType | - |
| `wtf_sensor` (2.0) | component, sensor, reading, unit, source and the tags that tell instances apart (GPU, core, rail, drive, process...); not the adapter name | - |
| `wtf_collector_health` (2.0) | source | state |
| `nvidia_smi` | name (GPU model), index, arch, compute_mode, pstate | driver_version, cuda_version, vbios_version, display_active |
| `gpu_pcie_health` | gpu | classification |
| `win_cpu`, `win_net` | instance, objectname | - |
| `cpu` / `win_system` / `diskio` | cpu / objectname / name | - |
| `internal_agent`, `internal_write` | version, go_version, wtf_collector (and output) | - |
| `win_eventlog` | Source, EventID, Level, LevelText, Channel | - (no message, no event data) |
| `wtf_annotation`, `wtf_downtime`, `wtf_collection_pause` | category, kind, scope | - (no titles or notes) |
| `wtf_benchmark`, `wtf_benchmark_span` | session, status | coverage_source, gpu_selection, sampled_fps_note (no benchmark name, notes or game) |

Left out of a shareable export: the PC's host name, user and domain names, event messages and event
data, the titles and text of notes, changes and benchmarks, GPU UUIDs and serial numbers. Drive
serial numbers inside HWiNFO drive names (`Drive: <model> (<serial>)`) are replaced with
`(serial removed)`, and any value equal to one of this PC's identifiers is replaced with
`<removed>`. In 2.0 data a network adapter's name (which you can choose in Windows) is left out and its
sensor is numbered (`nic[adapter 1]`). The incident report leaves out event messages and the titles and text of changes, and
replaces names.

**Checked before it is saved.** The finished ZIP, every file in it and every file name, is then
read once more and refused if it holds any of:

- this PC's actual identifiers, collected for the check (never written): its names (NetBIOS, DNS,
  domain), user names and account SIDs, the profile folder, MAC and network addresses, serial
  numbers and UUIDs from Windows, HWiNFO and nvidia-smi, and the addresses of the InfluxDB and
  Grafana servers and the InfluxDB user name;
- the install's credentials (InfluxDB password or token, Grafana token), checked in a full export
  as well;
- generic formats: e-mail addresses, IPv6 and MAC addresses, account SIDs, network paths, user
  profile paths, GPU UUIDs, tokens and `password=`-style text.

**What it still holds, and limits of the check.** Hardware models and driver, firmware and Windows
versions; sensor and reading names; game process names in the PresentMon readings; the
times of events and markers (the incident report shows them in this PC's local time); a benchmark
session id (random). Any combination of hardware and times can still be distinctive. IPv4 addresses
are checked as this PC's and its servers' own addresses, not as a pattern (a version number such as
`10.0.26100.1` looks like one). Generic account names (`admin`, `telegraf`, `grafana`...) are not
treated as identifiers: they identify nobody and are words an export holds anyway. The check is exact: if it ever refuses an export for something that
is not personal (a user name that is also a word in a sensor name), make a full export and share
only what you choose.

### Limits

Sensor readings (hundreds a second in 1.x, hundreds each interval in 2.0) follow the window's length: every sample up to 15 minutes; the
mean and the max of each reading per 10 seconds up to 1 hour, per minute up to 6 hours, per 5 minutes
up to 24 hours (the longest window). Everything else is exported as recorded. An export stops at:
a million rows per measurement, 3000 sensor series per measurement (InfluxDB 1.x and 2.x; 3.x cannot limit series, so there the other limits bound it), 600 MB from InfluxDB per measurement and 2 GB
in all, 10 minutes per query, 45 minutes in all, and 3 GB free disk (1 GB while it runs). One export
runs at a time. On a PC with about 450 HWiNFO readings and InfluxDB 1.x on a Home Assistant box,
a shareable export took about 20 seconds and used about 240 MB of memory for each of these
windows: 10 minutes (266,000 HWiNFO rows, 27 MB from InfluxDB, 3.5 MB ZIP), 1 hour (163,000 rows of
10 s means and maxima, 2.3 MB ZIP) and 6 hours (140,000 rows of 1-minute means and maxima, 3.9 MB
ZIP). The work folder holds at most one measurement's download at a time.

### Where it is kept

The export works in `%ProgramData%\wintelefluxana\diagnostics` (admin-only, checked like the
benchmark capture folders before each use): `work\` while it runs (raw downloads never leave it,
and what an interrupted export left is deleted by the next one), `exports\` for the newest 10
finished ZIPs, `tray\` for the outcome the tray reads. The ZIP is written under a temporary name,
checked, then renamed into `exports\`: a ZIP there is complete. The tray's account (only it) gets
read access to its own ZIP and outcome, and copies the ZIP to `%LOCALAPPDATA%\wintelefluxana\exports`
itself, not elevated. Uninstalling removes the diagnostics folder; your copies stay.

The same from an elevated PowerShell in the setup folder (any window, other options):

```powershell
.\scripts\Export-Diagnostics.ps1 -Start '2026-12-08 21:00' -End '2026-12-08 21:20'
.\scripts\Export-Diagnostics.ps1 -Start '2026-12-08 21:00' -End '2026-12-08 21:20' -Privacy Full -OutDir C:\Temp
```

## Where the numbers come from

The Telegraf service writes its own counters (readings gathered, written, dropped, errors, buffer
size) every interval to `C:\ProgramData\wintelefluxana\status\collector.json`, kept under 256 KB
plus one older file. Only those counters and the names of the Telegraf plugins are written: no
host name, database name, address, credential or sensor value (an allow-list in the config, tested
against the real Telegraf binary). The tray reads the end of that file every 15 seconds; it never
reads `telegraf.conf` or any credential, and it never queries InfluxDB or Grafana itself.

With the 2.0 collector the file also has the collector's health line (`wtf_collector_health`): which source it reads, how many
readings it read and wrote, its errors, how long it took, and one word for the outcome. The kinds of readings the PC does not
give are in `tray.json` (`sensorSource` and `missingReadings`), written by the installer and by **Rescan hardware...**: names
from a fixed list, no values and no device names. Whether PawnIO is installed is looked up in Windows' list of installed apps.

The dashboard's **Dropped metrics**, **Write errors** and throughput panels, and the
telemetry-dropped alert, count only the InfluxDB output, so this extra output does not change them.

## Updates

About two minutes after sign-in, and then at most once a day, it asks GitHub for the latest release
(`api.github.com`, 15-second timeout; nothing about your PC is sent beyond what any web request
reveals). The answer is remembered in `%LOCALAPPDATA%\wintelefluxana\tray-state.json`. A newer
version changes the menu item to **Update available: *version*...**, and a balloon says so. After a restart
of the tray a remembered update is back in the menu at once, but the tray asks
GitHub again before the balloon, because a newer release may be out by then.

The tray installs nothing by itself. **Check for updates**, **Update available** and a click on the balloon open the
update window, which asks GitHub again and then says one of these:

- **You have the latest release**, with its version.
- **Version ... is available**, with the installed and the new version, a link to the release page, and the buttons **Update** and **Cancel**.
- **Version ... is not set up yet**: its package is on this PC already. **Finish the update** opens its setup.
- **Could not check for updates**, why, and **Try again**.

**Update** asks for administrator rights with the normal UAC prompt; No returns to the window. Then a window of its own:

1. downloads the release's Windows Installer package from GitHub, with its progress (**Cancel** stops here and leaves nothing behind);
2. checks its SHA-256, its signature and publisher, and its version ([how](security.md#updates-from-the-tray));
3. installs the package, without a restart;
4. opens the new version's setup window, which upgrades with your settings right away. It stops for a question only when
   there is one, such as which sensors to use on a PC that still has 1.x, or HWiNFO being closed.

When something fails, the window says why and which version still runs, and offers **Try again**. If the package was installed but setup
did not finish, **Finish the update** is in the menu. A failed upgrade puts the previous version back, as
[every upgrade](installation.md#upgrade-repair-and-rollback) does. When Windows wants a restart first, the window says so: restart the
PC, then choose **Finish the update**.

The PowerShell tray, and a tray of 2.1.0 or older, cannot do this: there the menu item opens the release page, and you
[install the package yourself](installation.md#with-the-windows-installer-package).

**Finish the update to *version*...** appears when the installed Windows Installer package is newer
than the collector: the package brings the setup files, and the collector is updated by setup
([why](installation.md#with-the-windows-installer-package)). It opens that setup, with the normal UAC
prompt, and a balloon says so once each time the tray starts. It is gone once setup has finished. The
tray is updated by setup too, so a tray from before 1.14.0 does not have this item.

## Settings

**Settings...** opens the [settings window](installation.md#the-settings-window): tabs with every setting of the install at once,
filled with what is installed now, with one UAC prompt. Applying them runs the installer with what you changed. It opens only after
checking that its folder and every file in it can be changed only by
administrators and that no link or junction leads there. If the check fails it says why, and you
can run the installer yourself from an elevated PowerShell.

The PowerShell tray opens the installer's questions in a console instead (`install.ps1 -ChangeSettings`), after the same check.

## Without the tray

| Instead of | Use |
|---|---|
| the status dot | the dashboard's **Collector & pipeline health** row, or `Get-Service wintelefluxana-telegraf` |
| Open dashboard | `http://127.0.0.1:3000/d/wintelefluxana-gaming2` (local install; on the 1.x plugin `wintelefluxana-gaming`), or your Grafana. A remote install links only to the address you give it (**Settings...** or `-DashboardLink`); without one the item reads **Dashboard: open it in your Grafana**, greyed out |
| Check for updates | the [releases page](https://github.com/Berman510/wintelefluxana/releases), and [the package](installation.md#with-the-windows-installer-package) from there |
| Finish the update | **wintelefluxana setup** in the Start menu |
| Pause / resume | `Set-Collection.ps1 -Action Pause` / `-Action Resume` from an elevated PowerShell (above) |
| Start / stop benchmark | `Start-Benchmark.ps1` / `Stop-Benchmark.ps1` ([benchmarks](benchmarks.md)) |
| Change the game of the last benchmark | `Stop-Benchmark.ps1 -Id latest -App <program>` from an elevated PowerShell |
| Settings | **wintelefluxana** in the Start menu, or `.\install.ps1 -ChangeSettings` (or `-Interactive`) from an elevated PowerShell in the setup folder |
| Rescan hardware | `.\rescan-hardware.ps1` from an elevated PowerShell in the setup folder |
| Export diagnostics | `.\scripts\Export-Diagnostics.ps1 -Start ... -End ...` (add `-Privacy Full` for everything) from an elevated PowerShell in the setup folder |

## Security

- Runs as the signed-in user, not elevated (it refuses to run as administrator), one copy per
  Windows session. With `-TrayAllUsers`, it starts for every member of the Users group: still one copy
  per session, each as that session's user, never elevated. There is no privileged helper in this phase.
- No console window: the PowerShell tray's sign-in task starts Windows PowerShell through Windows' own
  `conhost.exe --headless` (Windows 10 2004 and later), because `-WindowStyle Hidden` is ignored
  when Windows Terminal is the default terminal.
- Its program files (`C:\Program Files\wintelefluxana\tray`) and the status folder can be read by
  users and changed only by administrators; the installer checks this and rolls back otherwise.
- It opens only `http` and `https` links, without user names or passwords in them.
- Memory: about 140 MB working set (a Windows PowerShell process with Windows Forms); CPU at idle
  under 0.01 % of a 16-thread machine (measured over 60 s).
- The compiled tray needs no console host and no PowerShell while it waits: about 55 MB working set, of which 14 MB is its
  own, and 0.2 s of CPU time in two minutes (one measurement over 125 s, without a game). It starts Windows PowerShell, by
  its full path, only for the actions above.

## Limits

- One account per PC by default. Fast user switching to another account shows no icon there, unless
  you add [the tray for every user](#for-every-user).
- An uninstall or upgrade ends the running tray abruptly; its icon stays until the pointer passes
  over it (a Windows behaviour).
- The coloured dots of the menu's three lines are drawn grey by the PowerShell tray; the compiled one shows the colours. The
  icon has the right colour in both.
- Each pause, resume, benchmark start and stop asks for administrator rights (UAC). The privileged
  helper of [phase 2](tray-design.md#phase-2-security-proof-of-concept) could remove the prompts later.
- Annotations and incident reports are not in the tray: use `Add-Annotation.ps1` and
  `Get-IncidentReport.ps1`.
