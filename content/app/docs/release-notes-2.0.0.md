# Release notes: 2.0.0

[Back to the README](../README.md)

What changed from 1.15.0 to 2.0.0. These notes are also part of the
[release on GitHub](https://github.com/Berman510/wintelefluxana/releases), which adds the downloads, their checksums
and the list of commits.

### Highlights

- **HWiNFO is no longer required.** wintelefluxana now has a sensor collector of its own. It reads HWiNFO, which stays the
  default and gives the most sensors, or LibreHardwareMonitor on a PC without HWiNFO, which gives fewer.
- **One Windows program.** The setup window, the settings window and the tray icon are now `wintelefluxana.exe`
  instead of PowerShell scripts in a console.
- **You choose what is collected and shown.** Every sensor can be turned off, and every panel and sensor can be hidden from the
  dashboard, with boxes in the settings window.
- **Benchmarks find the game by themselves,** also one that opens after the start, as 3DMark's tests do.
- **A new dashboard, built from the sensors of your PC.** The 1.x dashboard and its history stay next to it.

### User-facing changes

- HWiNFO is optional: LibreHardwareMonitor can supply the sensors instead, with fewer readings.
- Setup and settings open in windows; the settings have tabs for the sensors, the dashboard, the database, Grafana and the case display.
- The tray icon starts with Windows from the startup items instead of a scheduled task, and **wintelefluxana** is in the Start menu.
- Sensors you do not want collected, and panels you do not want to see, can be turned off.
- Benchmarks find the game that drew, also when it opens later, and you can pick another program afterwards.
- A new dashboard built from the PC's own sensors; an upgraded PC keeps its 1.x dashboard as history.
- The **All PCs** overview and the alert rules read 1.x and 2.0 PCs together.
- The uninstaller also lists the PawnIO driver, when setup installed it.

### New

**Sensors**

- A collector of the project's own replaces the third-party HWiNFO plugin for Telegraf. It runs inside the Telegraf service, writes
  when Telegraf collects (every 10 seconds by default), and reports its own health
  ([the collector](installation.md#the-collector)).
- Two sensor sources, one per PC. **HWiNFO** is the default. **LibreHardwareMonitor** needs no HWiNFO, is included, and has no
  12-hour limit, but exposes fewer sensors: on the reference PC 310 readings against 422. Which ones are missing depends
  on the hardware; setup lists the important ones it did not find.
- With LibreHardwareMonitor, game FPS on the dashboard come from Intel's PresentMon, which the collector runs itself. It is on by default and can be turned off.
- Setup can install the **PawnIO** driver, which LibreHardwareMonitor needs for the CPU, the motherboard, the fans and the memory modules. It is
  separate software, optional, and installed only if you agree.
- Data is stored under names that do not depend on the source ([data model](data-model.md)).
- Two different HWiNFO readings that have the same name are both recorded. 1.x stored only one of them.

**Setup, settings and tray**

- A **setup window** asks the questions the console asked, checks each answer when you press **Next**, shows a summary before
  anything changes, and follows the installer's steps and log. `install.ps1` still does the work, with the same checks
  and rollback ([setup window](installation.md#the-setup-window)).
- A **settings window** with the tabs General, Sensors, Dashboard, Database, Grafana, Case display and About. It changes only what you
  changed ([settings window](installation.md#the-settings-window)).
- The tray icon is part of the same program. **Start with Windows** can be turned off in the settings or in Windows' own list
  ([starting with Windows](tray.md#starting-with-windows)).
- **Not measured** in the tray menu lists the kinds of readings this PC has no value for, with the reason.
- The one-line installer without options opens the setup window.
- The app and the collector are signed by the publisher **Charles Berman**, and are in the ZIP and in the Windows Installer package.

**Dashboards**

- **Sensors to collect** and the **Dashboard** tab: turn off single sensors, or hide panels and sensors that are still collected
  ([choosing sensors and panels](installation.md#choosing-sensors-and-panels)).
- The 2.0 dashboard has panels for the sensors this PC has, and a row for the readings no other panel shows. Its **1.x history** menu opens the
  dashboard of an upgraded PC's earlier data.
- **All PCs (1.x and 2.0)**: a new overview in which an upgraded PC is one row and one line across the upgrade.

**Benchmarks**

- **Detect automatically** measures the program that drew during the session, also one that opened later
  ([3DMark and similar tests](benchmarks.md#3dmark-and-other-tests-that-open-their-own-program)).
- **Change the game of the last benchmark...** in the tray, or `Stop-Benchmark.ps1 -App`, measures another program from the same recording. This needs
  [frame capture](benchmarks.md#setting-up-frame-capture).

**For scripts**

- `install.ps1`: `-SensorSource`, `-CollectorDir`, `-AllowUntrustedCollector`, `-AppDir`, `-AllowUntrustedApp`, `-TrayStartup`, `-InstallPawnIO`,
  `-ExcludeSensor`, `-HideSensor` and `-HidePanel` ([parameters](installation.md#modes-parameters-and-exit-codes)).
- `uninstall.ps1`: `-RemovePawnIO`.

### Changed

- Sensor readings arrive every 10 seconds (`-Interval`) instead of every second, which is about a tenth of the sensor data to store. A
  shorter `-Interval` gives more. `-HwinfoInterval` is for the 1.x plugin only.
- Temperatures, power and load of a benchmark with frame capture are those of the time the game was drawing, no longer of the whole
  session with its menus. Without frame capture they still cover the whole session.
- With frame capture every program is recorded except desktop apps, browsers and launchers, also when you name a game.
- The tray's second line is called **Sensors** on a PC that uses LibreHardwareMonitor, and follows the collector's own report.
- After an install, setup looks whether the tray really runs, tries once more if not, and then says so.
- The package has the license texts of the third-party software in the app and the collector.

### Fixed

- A benchmark started for a launcher, such as 3DMark, recorded the launcher instead of the test it opened.
- Reading the results of a long frame capture takes less time.
- When a program still runs from the setup folder, the one-line installer says so, and that nothing was changed.
- A first `-Local -NonInteractive` install without a Grafana password waited for one for ever. It now stops at once and names the options.
- Relative folders and files given to `install.ps1` are taken from the folder you are in, also after `cd`.
- Fan and pump speeds are shown in rpm; the unit read `rd/m`.

### Removed

Nothing is taken away from an install that stays on the 1.x plugin. An install that changes to the 2.0 collector no longer has:

- the HWiNFO plugin for Telegraf;
- the classification of **PCIe link recoveries**, with its panels and its alert. PCIe traffic, the best link and the WHEA errors are
  still there;
- the scheduled task that started the tray: a startup item does it.

### Upgrading from 1.x

Open setup with the one-line command, or install the package and leave **Open wintelefluxana setup now** ticked. Choose
**Upgrade**. Setup keeps your settings and asks where the sensors come from: HWiNFO is chosen already.

On the command line, `-Upgrade` does the same with HWiNFO. To read the sensors without HWiNFO, add `-SensorSource lhm`; to stay on the 1.x
plugin and dashboard, add `-SensorSource ''`.

```powershell
$get = [scriptblock]::Create((irm https://github.com/Berman510/wintelefluxana/releases/latest/download/get.ps1))
& $get -Upgrade
```

- **HWiNFO:** keep it running with **Shared Memory Support** on, as before. The plugin that read it is replaced; HWiNFO itself and its settings are
  not touched. If you change to LibreHardwareMonitor, HWiNFO stays installed: close it, or remove it, yourself.
- **History:** nothing is deleted or converted. The 1.x dashboard keeps everything up to the upgrade and gets no new readings. The
  2.0 dashboard starts at the upgrade; its title ends in " 2.0". Delete the 1.x dashboard yourself when you no longer need it
  ([from 1.x to 2.0](installation.md#the-collector)).
- **With your own Grafana,** setup sends the new dashboards there if it has a token. Otherwise import `dashboard.json` and `overview.json`
  ([how](installation.md#4-import-the-dashboard)).
- **The old All PCs overview** stays for PCs that are still on 1.x. Delete it when none is left.
- **Alert rules:** run `New-GrafanaAlerts.ps1` again, or the rules keep reading 1.x data only ([1.x and 2.0 PCs](alerting.md#1x-and-20-pcs)).
- **Your own panels, queries and alerts** on the measurement `hwinfo` get no new data. The 2.0 readings are in `wtf_sensor`, under other names
  ([data model](data-model.md)).
- **The tray's scheduled task** is replaced by the startup item `wintelefluxana`. If you had turned the task off, the tray stays off.
- **If the upgrade fails,** the previous version is put back by itself.

**Going back**

- To the 1.x plugin and dashboard, keeping the rest of 2.0: `.\install.ps1 -Repair -SensorSource ''`, elevated, in
  `C:\Program Files\wintelefluxana\setup`. It needs HWiNFO.
- To 1.15.0: [uninstall](installation.md#uninstall), which keeps the local history unless you say otherwise, then `& $get -Version 1.15.0`. 1.15.0
  does not show what 2.0 collected.

### Requirements

- Windows 10 or 11, x64, and administrator rights for setup. The app and the collector bring their own .NET; nothing else has to be installed for them.
- One sensor source: HWiNFO64 with Shared Memory Support (the free version shares its readings for up to 12 hours at a time; HWiNFO Pro has no limit),
  or the included LibreHardwareMonitor, best with the PawnIO driver.
- InfluxDB 1.x, 2.x or 3.x and Grafana 10 or later: setup installs both on this PC, or sends to yours.

### Known limitations

- LibreHardwareMonitor exposes fewer sensors than HWiNFO. Without PawnIO there are no CPU, motherboard, fan and memory module sensors. On AMD Zen 4 and
  Zen 5 the core VID is left out, because LibreHardwareMonitor misreads it.
- There is no classification of PCIe link recoveries with the 2.0 collector yet.
- The choice of sensors and panels needs the 2.0 collector.
- Graphs do not join 1.x and 2.0 readings: a range across the upgrade is in two dashboards. The All PCs overview is the exception.
- Windows SmartScreen can warn about a new release that few people have downloaded.
- What was tried on real hardware, and what only automatic tests cover, is listed in [what has been verified](operations.md#what-has-been-verified-and-how).
