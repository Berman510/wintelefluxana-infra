# Installation, upgrades and removal

[Back to the README](../README.md)

- [Prerequisites](#prerequisites)
- [Where to run InfluxDB and Grafana](#where-to-run-influxdb-and-grafana)
- [InfluxDB versions](#influxdb-versions)
- [HWiNFO64 settings](#hwinfo64-settings)
- [HWiNFO setup by the installer](#hwinfo-setup-by-the-installer)
- [HWiNFO Free or Pro: two ways to use wintelefluxana](#hwinfo-free-or-pro-two-ways-to-use-wintelefluxana)
- [1. Get the files](#1-get-the-files)
- [2. Create the database and credentials (optional)](#2-create-the-database-and-credentials-optional)
- [3. Install](#3-install)
- [4. Import the dashboard](#4-import-the-dashboard)
- [Local install: InfluxDB and Grafana on the PC](#local-install-influxdb-and-grafana-on-the-pc)
- [What the installer does](#what-the-installer-does)
- [Modes, parameters and exit codes](#modes-parameters-and-exit-codes)
- [The setup window](#the-setup-window)
- [The settings window](#the-settings-window)
- [The collector](#the-collector)
- [Choosing sensors and panels](#choosing-sensors-and-panels)
- [The app](#the-app)
- [Upgrade, repair and rollback](#upgrade-repair-and-rollback)
- [Moving an older install (legacy `telegraf` service)](#moving-an-older-install-legacy-telegraf-service)
- [Credential rotation](#credential-rotation)
- [Backup, restore and retention](#backup-restore-and-retention)
- [Uninstall](#uninstall)

## Prerequisites

The sensor readings come from HWiNFO, the default and the most complete source, or from LibreHardwareMonitor on a PC without HWiNFO, which exposes fewer sensors ([the two sources](#the-collector)).
HWiNFO is separate, proprietary software by REALiX and is never included in this project ([HWiNFO licensing](../README.md#hwinfo-licensing)); the installer can install and set it up for you, asking first ([how](#hwinfo-setup-by-the-installer)). For a first install, let
the installer put InfluxDB and Grafana on this PC (`install.ps1 -Local`, the recommended
choice of the setup window); if you already run them on another machine, send the data there instead.

| Component | Requirement |
|---|---|
| **Windows 10/11** | Windows PowerShell 5.1 (built in). Administrator rights to install the service. |
| **[HWiNFO64](https://www.hwinfo.com/download/)** | For the default sensor source: running in sensors mode with Shared Memory Support (see [settings](#hwinfo64-settings)). The installer can install it through WinGet and set it up. The free version publishes shared memory for up to 12 hours per session: enough for troubleshooting, while always-on collection needs **Pro** ([which one?](#hwinfo-free-or-pro-two-ways-to-use-wintelefluxana)). You are responsible for your HWiNFO license. |
| **LibreHardwareMonitor** | Instead of HWiNFO. Its library is part of the collector. For game FPS setup also installs Intel's PresentMon (about 1 MB, checked like every download), unless that is turned off. The CPU, the motherboard, the fans and the memory modules also need the separate, optional [PawnIO](https://pawnio.eu) driver, which the installer offers. |
| **InfluxDB 1.x, 2.x or 3.x** | Reachable from the PC, or installed locally with `-Local`. `setup-influxdb.ps1` can create the database/bucket and credentials. |
| **Grafana 10+** | With an **InfluxDB datasource using InfluxQL** pointing at that database. Name it **`PC Metrics`** and the dashboard selects it automatically. `-Local` sets this up for you. |

## Where to run InfluxDB and Grafana

> [!TIP]
> **First install: put InfluxDB and Grafana on this PC** (`-Local`, the first choice in setup).
> Nothing else to set up, and you can move to a server later.
>
> **Already run InfluxDB and Grafana elsewhere** (NAS, Home Assistant box, home server, Docker host,
> even a Raspberry Pi 4/5)? Send to them instead. The gaming PC then only runs Telegraf, your history survives a Windows
> reinstall or a dead drive, and you can watch the dashboard from another screen while you play.
> The [Home Assistant InfluxDB add-on](https://github.com/hassio-addons/addon-influxdb) plus the
> Grafana add-on is an easy way to get both. Docker Compose examples are in [`deploy/`](../deploy/).

| | **Remote (if you already run a server)** | **Local (`-Local`, recommended for a first install)** |
|---|---|---|
| Runs on the gaming PC | Telegraf only | Telegraf + InfluxDB 1.13 + Grafana 13 |
| Collects while the PC is off | n/a (nothing to collect) - but the **dashboard** stays reachable | no: everything stops with the PC |
| History if the PC is reinstalled | kept | lost, unless you back up `C:\ProgramData\wintelefluxana` |
| View the dashboard from a phone/second PC | yes | only with `-GrafanaLan` |
| Setup | an InfluxDB + Grafana you run yourself | one command |

`-Local` picks the lightest options: InfluxDB **1.x** (a single small process; 2.x and 3.x need
more memory) and Grafana OSS with only the InfluxDB plugin loaded.

## InfluxDB versions

The installer detects the version from the server. The dashboard is the same for every version: it
uses InfluxQL, which InfluxDB 2.x and 3.x still answer.

| | InfluxDB 1.x | InfluxDB 2.x | InfluxDB 3.x (Core / Enterprise) |
|---|---|---|---|
| Examples | Home Assistant InfluxDB add-on, Docker `influxdb:1.11`+ | Docker `influxdb:2` | Docker `influxdb:3-core` |
| Data lives in | database `pcmetrics` | bucket `pcmetrics` | database `pcmetrics` |
| Telegraf writes with | a user with **WRITE** (`-Username`, `-Password`) | an API token with write access to the bucket (`-Token`, `-Organization`) | an API token (`-Token`) |
| Grafana reads with | a user with **READ** | a read token, through the 1.x-compatible InfluxQL API (needs a database-to-bucket mapping, which `setup-influxdb.ps1` creates) | a token |
| Tested with | 1.13.2 | 2.10.3 | 3.12.4 Core |

> [!NOTE]
> **InfluxDB 3 Core only has admin tokens**, so the tokens for Telegraf and Grafana have full
> access to the server. Database-scoped tokens need InfluxDB 3 Enterprise. InfluxDB 3 also creates
> a database automatically the first time something writes to it, so a typo in the database name
> would silently start a new database. The installer checks the name first.

## HWiNFO64 settings

For a PC that reads its sensors with HWiNFO. In HWiNFO64, open **Settings**:

- **Shared Memory Support**: on. This is required.
- **Sensors-only**: on. HWiNFO then opens straight to the sensors window, which is what publishes shared memory.
- **Auto Start**: on. Telegraf can only collect HWiNFO data while HWiNFO is running. The installer warns if it isn't set.
- **Minimize Sensors on Startup**: optional.
- **Polling period** (sensor window settings): 1000-2000 ms is plenty.
- **For the FPS and frame-time panels:** enable HWiNFO's **PresentMon** support (sensor settings). It adds a `PresentMon [game.exe]` sensor per app that draws frames.

## HWiNFO setup by the installer

HWiNFO is proprietary software by REALiX, licensed separately from this project
([HWiNFO licensing](../README.md#hwinfo-licensing)). The HWiNFO developer confirmed that this kind
of assisted install and setup is permissible; that confirmation covers this integration only, and
it is not an endorsement. You remain responsible for your own HWiNFO license.

Not used with LibreHardwareMonitor as the source. Otherwise, in the preflight step, the installer looks for HWiNFO in the uninstall registry, among running
programs and in `Program Files`, plus a portable copy given with `-HWiNFOPath` (the exe or its
folder; the disk is never searched). It then checks that shared memory publishes **fresh**
readings. What happens next depends on what it finds:

| Found | What the installer does |
|---|---|
| Running, fresh readings | Continues; changes nothing. |
| Not installed | Offers: install with WinGet, use a portable copy, open the official download page, or exit. |
| Installed, not running | Offers the settings below (HWiNFO is closed, so its INI can be changed safely), then to start it, then waits for readings. Only an `HWiNFO64.exe` with a valid REALiX signature is started, and only in the console user's session. |
| Running, Shared Memory Support off | Asks you to close HWiNFO (it saves its settings on exit, so it must be closed first), then continues as above. Or you turn the setting on yourself and it checks again. |
| Running, setting on, but no readings | Explains: the free version stops shared memory after 12 hours, or the sensors window was closed. Nothing is restarted or re-enabled; HWiNFO Pro has no limit. |
| Readings not updating | Explains (sensors window closed or HWiNFO not responding) and lets you check again. |
| Nobody logged in at the console | Stops: HWiNFO runs in the gaming user's session, not as a service. |

**Installing** runs `winget install --id REALiX.HWiNFO --exact --source winget --interactive`:
the official package, with HWiNFO's own installer window, so you see and accept its license
yourself. WinGet checks the installer against the hash in its package manifest. An HWiNFO that
is already installed is never upgraded or reinstalled (a newer version may be outside your Pro
license's update period). If WinGet is missing, the installer points to the download page.

**Settings** are only changed after you choose them (all are preselected; Shared Memory Support is
required). They are written to `HWiNFO64.INI` next to `HWiNFO64.exe` (installed and portable
editions alike), only these keys, which HWiNFO itself writes there:

| Setting | INI keys |
|---|---|
| Shared Memory Support (required) | `SensorsSM=1` |
| Sensors-only mode | `SensorsOnly=1` |
| Auto Start at logon, without the welcome dialog | `Autorun=1`, `ShowWelcomeAndProgress=0` |
| Start the sensors window minimized | `MinimalizeSensors=1` |
| Closing the sensors window keeps HWiNFO running ("Minimize Sensors instead of closing") | `MinimalizeSensorsClose=1` |

Every other line of the INI is kept. A backup is written next to it first
(`HWiNFO64.INI.wintelefluxana-<date>-<time>.bak`), and the result is read back to check it.
Auto Start is HWiNFO's own mechanism (HWiNFO registers it when it starts with the setting on); if
it does not appear, the installer keeps warning, and you can turn it on in HWiNFO's settings.
PresentMon support has no documented INI key, so it is only explained, never changed.
License files are never read or touched. What was changed is printed and recorded in the
install manifest (`hwinfoChanges`, `hwinfoSettingsBackup`).

**Without a console** (`-NonInteractive`, scheduled or remote runs) nothing is installed, changed
or started unless you allow it: `-InstallHWiNFO` installs it through WinGet if missing (its
installer window still opens for the license, so someone must be at the PC), and
`-ConfigureHWiNFO` applies all the settings above and starts HWiNFO. `-WhatIf` and
`-GenerateOnly` only report what they find and would do; `-GenerateOnly -ProfilePath` does not
need HWiNFO at all.

Check HWiNFO any time with `.\scripts\Get-HwinfoStatus.ps1` (read-only).

## HWiNFO Free or Pro: two ways to use wintelefluxana

HWiNFO Pro is **not required**, and with LibreHardwareMonitor as the source there is no time limit at all. For a PC that uses HWiNFO, Pro decides how long one session of sensor data can be, and so
which of two ways of working fits. Check [HWiNFO's licensing page](https://www.hwinfo.com/licenses/)
for which license applies to you (for example for commercial use).

**HWiNFO Free: "what just happened?" sessions.** The free version publishes sensor data through
shared memory for up to 12 hours per HWiNFO session: plenty for an evening of gaming or a test
day. Start HWiNFO when you want to look at something:

- **Crash or stutter hunting:** reproduce it, then run an [incident report](incidents.md) for the
  temperatures, clocks, voltages and Windows events around it.
- **Before/after:** a driver, BIOS, undervolt or fan-curve change, measured with
  [benchmark sessions](benchmarks.md).
- **New build or upgrade:** a burn-in day to see that the new GPU or RAM is stable and not throttling.
- **One question:** "does my GPU throttle in this game?", "why does it stutter after an hour?".

What to expect: when the session ends, HWiNFO stops publishing. The dashboard's collector health
shows HWiNFO as stale, and the "HWiNFO data stopped" alert (if installed) fires. That is the
free version working as designed, not a fault. Windows counters, NVIDIA data and the Windows
event log keep being collected, because they do not come from HWiNFO.

**HWiNFO Pro: always-on observability.** No session limit, so the data is there when you did not
know you would need it:

- **Intermittent problems:** "it crashed on Tuesday at 23:10" can be answered afterwards, because
  everything before it was already recorded.
- **Long-term trends:** temperatures creeping up from dust or drying thermal paste, SSD wear, a
  fan getting slower. These only show over weeks.
- **Alerts:** overheating, power-connector and "collector offline" alerts need continuous data.
- **Always-on displays:** a wall tablet, Home Assistant, or a small monitor inside the PC case
  showing live stats ([case display](dashboard.md#case-display)).
- **Several PCs** in one Grafana, compared over time.

## 1. Get the files

**Quickest:** in an elevated PowerShell:

```powershell
irm https://github.com/Berman510/wintelefluxana/releases/latest/download/get.ps1 | iex
```

This downloads the latest release, checks its SHA-256, extracts it to
`C:\Program Files\wintelefluxana\setup` and opens the [setup window](#the-setup-window) (steps 3 and 4 below). With
installer options it runs `install.ps1` in the console instead:
`& ([scriptblock]::Create((irm <same URL>))) -Local -SensorSource hwinfo -GrafanaAnonymous`.

`get.ps1` has a few options of its own:
- `-Uninstall` runs `uninstall.ps1` instead;
- `-DownloadOnly` downloads, checks and extracts, and runs nothing;
- `-Version 1.1.2` gets a specific release.

It stops before downloading anything when a newer version is installed than the one it would get
([going back to an older version](#going-back-to-an-older-version)). `-DownloadOnly` with a
`-Destination` of your own still gets any release.

Every other option goes to `install.ps1`. A mistyped one stops before anything runs, with its name
and the closest real option (`Unknown option '--Usernaame' ... Did you mean -Username?`). A
SecureString or credential (`-Password`, `-GrafanaToken`, `-GrafanaCredential`) is handed to the
installer encrypted for your Windows account, never as text:
`& $get -Upgrade -GrafanaUrl https://grafana.lan:3000 -GrafanaToken (Read-Host -AsSecureString 'Token')`.

The setup folder stays afterwards, for `-Upgrade`, the scripts and the uninstaller. See
[security](security.md#the-one-line-installer-irm-getps1--iex) for what it checks.

**Manually: the latest release.** Every change merged into `master` that passes the tests is
published as a release automatically.

1. Download [wintelefluxana.zip](https://github.com/Berman510/wintelefluxana/releases/latest/download/wintelefluxana.zip)
   and [wintelefluxana.zip.sha256](https://github.com/Berman510/wintelefluxana/releases/latest/download/wintelefluxana.zip.sha256)
   from the [latest release](https://github.com/Berman510/wintelefluxana/releases/latest), into an
   empty folder. The release also has the same ZIP under a versioned name
   (`wintelefluxana-<version>.zip`), for when you need a specific version.
2. Check the download (the two hashes must be identical):

   ```powershell
   (Get-FileHash .\wintelefluxana.zip -Algorithm SHA256).Hash
   Get-Content .\wintelefluxana.zip.sha256
   ```

3. Unblock and extract it. It extracts to a `wintelefluxana` folder:

   ```powershell
   Unblock-File .\wintelefluxana.zip
   Expand-Archive .\wintelefluxana.zip -DestinationPath .
   Set-Location .\wintelefluxana
   ```

   To update later, extract the new ZIP into a new empty folder rather than over the old one,
   so that files removed in the new version don't linger. The README has the same steps as one
   copy-and-paste block.

**Alternative:** `git clone` the repository to get unreleased changes; the scripts are in its `src` folder (`cd src`, then the same commands).

Run everything below from an **elevated** PowerShell in that folder. If script execution is
blocked, allow it for this session only:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
```

## 2. Create the database and credentials (optional)

Skip this if you already have a database (or bucket) and credentials Telegraf can write with.
Run `.\setup-influxdb.ps1` with no arguments to be asked step by step, or pass everything as
flags. `-RetentionDays` is optional (0 = keep forever); add `-WhatIf` to see what would be done.

**InfluxDB 1.x**, using an admin account (or with authentication disabled):

```powershell
.\setup-influxdb.ps1 -InfluxUrl http://192.168.1.10:8086 -AdminUser admin -Database pcmetrics `
                     -TelegrafUser telegraf -GrafanaUser grafana -RetentionDays 365
```

This creates the `pcmetrics` database, a `telegraf` user with WRITE and a `grafana` user with
READ, then sets data retention. It prompts for the passwords.

**InfluxDB 2.x**, using an operator or all-access token:

```powershell
.\setup-influxdb.ps1 -InfluxUrl http://192.168.1.10:8086 -Organization home -RetentionDays 365
```

This creates the `pcmetrics` bucket, maps the `pcmetrics` database name to it for InfluxQL, and
creates a **write** token for Telegraf and a **read** token for Grafana.

**InfluxDB 3.x**, using an admin token:

```powershell
.\setup-influxdb.ps1 -InfluxUrl http://192.168.1.10:8181 -RetentionDays 365
```

This creates the `pcmetrics` database and two named tokens, `wintelefluxana-telegraf` and
`wintelefluxana-grafana`, so you can revoke either one on its own. New tokens are printed **once**.

### Accounts wintelefluxana uses on your servers

A remote install needs up to three accounts. **Create them just for wintelefluxana**, and on a
Grafana that other people or other projects use, **an organization just for wintelefluxana**
too. Then:

- nothing wintelefluxana writes lands among your existing dashboards and settings;
- its accounts can be limited to its own data, and found and revoked on their own;
- changing your own password does not break collection.

Do not give it your own or an admin account.

| What | Needs | Where it is kept |
|---|---|---|
| **Telegraf** writes the metrics | InfluxDB: WRITE on `pcmetrics` (1.x user, or 2.x/3.x write token) | `telegraf.conf`, readable only by administrators and the service |
| **Grafana datasource** reads them | InfluxDB: READ on `pcmetrics` | in Grafana's datasource |
| **Dashboard import** (optional) | Grafana: the **Editor** role, and use of the InfluxDB datasource; the **Admin** role to also share the case display as a [kiosk link](dashboard.md#kiosk-mode-setup). A **service account** and its token is best; a Grafana user and password works too (https only) | nowhere: asked each time |

**InfluxDB:** `setup-influxdb.ps1` (above) creates the first two: a database of its own
(`pcmetrics`), a user that may only write to it and one that may only read it. On 2.x use a bucket
of its own and tokens scoped to that bucket, not an all-access or operator token.

**Grafana: an organization of its own (recommended).** A Grafana organization has its own
dashboards, datasources, service accounts and settings. The kiosk link needs the organization
**Admin** role, and this way that role covers wintelefluxana's organization only, not yours. As a
Grafana server administrator:

1. **Administration > General > Organizations > New org**, named `wintelefluxana`.
2. Switch to it (the organization switcher at the top, or your profile menu).
3. **Connections > Data sources > Add new data source > InfluxDB**, named `PC Metrics`, with the
   read-only InfluxDB account. Datasources belong to one organization, so this one is separate
   from any you already have.
4. **Administration > Users and access > Service accounts > Add service account**, named
   `wintelefluxana`, role **Admin** (**Editor** if you do not want the kiosk link). Then **Add
   service account token** and copy the token: it is shown once.
5. To open the dashboards yourself, add your user to the organization (**Administration > General >
   Organizations > wintelefluxana**, role Viewer or Editor) and switch to it. A kiosk screen needs
   none of this: its link opens without signing in.

Give the installer that token. The connection check says which organization the dashboards go to,
and recommends one of its own when they would go to Grafana's first organization (usually everyone's
**Main Org.**). On Grafana in Home Assistant, the add-on signs you in through Home Assistant; switch
organizations from the profile menu if it offers that, or keep wintelefluxana in the main
organization with an **Editor** service account (no kiosk link).

**Without a separate organization**, use a service account of its own with the **Editor** role
(**Admin** only if you want the kiosk link, which then has Admin in your organization). Revoke
its token when you no longer need it; to send an updated dashboard after an upgrade, create a new
one. A Grafana user just for wintelefluxana works too: the installer and `import-dashboard.ps1`
take a user name and password, but send them only over https (or to Grafana on this PC).

**What wintelefluxana changes in Grafana:** it adds its dashboards (the main one, the case
display and the kiosk copy of it, uids starting with `wintelefluxana`) and, for the kiosk
copy, a public link. It never changes users, datasources, organization settings or anyone's
home dashboard. On a local install it has a Grafana of its own, whose home page is its dashboard.

## 3. Install

The simplest way is the [setup window](#the-setup-window): the one-line installer and the Windows Installer package open it, and in an
extracted ZIP it is `app\wintelefluxana.exe setup`. It asks [the questions below](#the-questions).

The same questions in the console (arrow keys, Enter to accept the suggested value):

```powershell
.\install.ps1
```

> [!NOTE]
> **Installing with flags:** without `-SensorSource` a new install reads HWiNFO. `-SensorSource lhm` reads the sensors without HWiNFO, but can show fewer of them
> ([the collector](#the-collector)).

### The questions

| Step | Asked when | What it sets |
|---|---|---|
| **What do you want to do?** Change the settings of / Upgrade / Repair the existing install (only when one is recorded), install InfluxDB + Grafana on this PC (preselected for a new install unless `-InfluxUrl` is given), send to an existing InfluxDB server, only generate the files | always | the mode (`-Upgrade`, `-Repair`, `-InfluxUrl`, `-Local`, `-GenerateOnly`) |
| Upgrade / Repair **now with the recorded settings?** | upgrade or repair | nothing else is asked |
| **Change the settings**: the steps below except where the data goes, pre-filled with the installed settings | change settings (`-ChangeSettings`, the tray's **Settings...**) | applied as `-Upgrade` with the answers |
| **InfluxDB URL**; the version is detected (asked only if the server cannot be reached); **database** (bucket on 2.x) | existing server, generate only | `-InfluxUrl`, `-InfluxVersion`, `-Database` |
| **User name and password** (1.x), or **organization** (2.x) and **API token** (2.x/3.x); Enter keeps the installed one, for the same server and account | existing server | `-Username`, `-Password`, `-Organization`, `-Token` |
| **Days of history to keep**; **allow phones / other PCs to open Grafana?**; **signing in to Grafana** (open without signing in, or require it; on the network only after a second confirmation) | this PC | `-RetentionDays`, `-GrafanaLan`, `-GrafanaAnonymous` |
| **Options** (checklist): gaming panels, GPU power connector panels, keep unsent data on disk, tray icon, stay paused after a restart (ticked by default), exact benchmark FPS (frame capture; off by default, ticked when PresentMon is already on the PC), tray icon for every user (off by default: only the signed-in user gets the tray) | not for upgrade / repair | `-PresentMon`, `-WireView`, `-DiskBuffer`, `-Tray`, `-ResumeAfterRestart`, `-FrameCapture` and `-TrayAllUsers` (the last two unticked by default) |
| **Sensor source**: HWiNFO (preselected) or LibreHardwareMonitor | a new install, changing settings, and the upgrade of a 1.x install | `-SensorSource` ([the two sources](#the-collector)) |
| **Case display dashboard**: Wide, Tall, Small or None | not for upgrade / repair | `-CaseDisplay` ([case display](dashboard.md#case-display)) |
| **Grafana dashboard**: send it now (URL, a token or a user name and password, datasource name; checked on the spot) or import it later by hand; then the **address you open the dashboard at**, for the tray (optional, used as given) | existing server; the link also when changing settings | `-GrafanaUrl`, `-GrafanaToken` or `-GrafanaCredential`, `-GrafanaDatasource`, `-DashboardLink` |
| **Summary**, then **Ready**: Install (or Generate), only show what would be done (`-WhatIf`), or Cancel | always | nothing is changed before this |

HWiNFO's own questions (install it, which settings to change, start it) come after the wizard,
from the installer itself ([details](#hwinfo-setup-by-the-installer)).

**Keys:** arrow keys move, **Enter** accepts the highlighted or suggested value, **Space** ticks a
checklist item and **A** ticks or clears all of them, a **number** picks that item, **Esc** cancels
(nothing is changed). Secrets are typed hidden. Where the console cannot move the cursor (the
PowerShell ISE, redirected output), the same questions are asked as numbered prompts: type the
number (several separated by commas in a checklist, `-` for none), or press Enter for the
suggested value.

**When it appears:** with no arguments in an interactive console, or with `-Interactive` (then
every flag you pass becomes the suggested answer). It never appears with `-NonInteractive`, or
when input is redirected (CI, scheduled tasks): a missing required value then fails with exit code 2.

Or pass everything as flags (the same flags also pre-fill the questions when you add `-Interactive`):

```powershell
.\install.ps1 -SensorSource hwinfo -InfluxUrl http://192.168.1.10:8086 -Database pcmetrics -Username telegraf   # InfluxDB 1.x
.\install.ps1 -SensorSource hwinfo -InfluxUrl http://192.168.1.10:8086 -Database pcmetrics -Organization home   # InfluxDB 2.x
.\install.ps1 -SensorSource hwinfo -InfluxUrl http://192.168.1.10:8181 -Database pcmetrics                      # InfluxDB 3.x
```

Preview first, without changing anything:

```powershell
.\install.ps1 -InfluxUrl http://192.168.1.10:8086 -WhatIf          # prints every planned action
.\install.ps1 -GenerateOnly -InfluxUrl http://influx:8086 -InfluxVersion 1   # files only, no admin, works offline
```

## 4. Import the dashboard

With your own Grafana (a remote install), each PC has **its own dashboard**, built from its own
hardware: `output\dashboard.json`, named after the PC (uid `wintelefluxana-pc-<name>`), with no
Host dropdown and no panels for hardware it lacks. Next to it, `output\overview.json` is the
shared **All PCs** overview: every PC side by side (when it last sent data,
temperatures, load, power, game FPS, crash events), with links to each PC's dashboard. They go to the
folder `WTFA` in Grafana, a PC's own in a [folder named after it](dashboard.md) (created when missing). Installing another PC adds its own dashboard and never
changes this one. A local install has one PC and its own Grafana: one dashboard, as before.

Pick one:

- **Grafana UI:** Dashboards > New > Import > upload `output\dashboard.json`, then `output\overview.json`.
- **API** (a service-account token or a user with the Editor role):

  ```powershell
  .\import-dashboard.ps1 -GrafanaUrl https://grafana.local -Token (Read-Host -AsSecureString 'Token')
  .\import-dashboard.ps1 -GrafanaUrl https://grafana.local -Credential (Get-Credential)
  ```

  Or pass `-GrafanaUrl` and `-GrafanaToken` (or `-GrafanaCredential`) to `install.ps1`, or answer
  "Send it to my Grafana now" in the questions, so it is sent in the same run.

**After a hardware change** (a new GPU, a WireView, a fan controller), use **Rescan hardware...** in
the [tray](tray.md), or run `.\rescan-hardware.ps1` from an elevated PowerShell in
`C:\Program Files\wintelefluxana\setup`: the sensors are read again, the devices that came or
went are listed, and this PC's dashboards are rebuilt (no flag is needed for any device; the
service is not touched, as it already sends every sensor that is not turned off). The scan uses the installed collector,
checked against the install manifest first; if it fails, nothing changes. (The 1.x plugin: HWiNFO's shared memory is read.) A local install's Grafana gets
them straight away. With your own Grafana, they are sent to
Grafana when the install has a saved token: a token given once with `-GrafanaToken` is kept for
that Grafana (`C:\ProgramData\wintelefluxana\grafana-token.json`, administrators only;
`-ForgetGrafanaToken` deletes it, uninstalling removes it). A user name and password are never kept.
One change needs `.\install.ps1 -Upgrade` instead: an NVIDIA GPU arriving or leaving (the collector's
nvidia-smi input); the rescan says so when it happens.

**Coming from 1.8 or earlier**, where all PCs shared one dashboard (`wintelefluxana-gaming`): the
first upgrade that sends to Grafana keeps that dashboard, with any edits, and adds "(replaced by one
dashboard per PC: see All PCs)" to its title. Delete it when you no longer need it. A tray link to
it is moved to this PC's dashboard. If it is your organization's home dashboard (what Grafana's home
page opens), the home becomes **All PCs**, on every upgrade that finds it still set; so does
a home that is still the 1.x overview. Changing it
needs the token's Admin role; with less, the installer says so, and an admin can choose All PCs in
**Administration > Default preferences > Home dashboard**. A home dashboard set per user or per
team is theirs and is not changed.

**Checked first.** Before anything is installed, the installer checks that Grafana answers, that
it accepts the token or password, that the account may create and change dashboards, and that it
may use the InfluxDB datasource the dashboard opens on (`PC Metrics`, or `-GrafanaDatasource`).
In the questions, a failed check says what is missing and lets you try again or import by hand.
With flags, a failed check is a warning: the install goes on, and its last lines say where the
dashboard is and how to import it. A failed import never fails an otherwise good install.

**A dashboard edited in Grafana is not overwritten without asking.** wintelefluxana compares the
dashboard in Grafana with the version it last sent. Saving another time range or a selected PC
does not count; changing panels does. For an edited dashboard, `-DashboardUpdate` (installer and
`import-dashboard.ps1`) decides:

| `-DashboardUpdate` | The edited dashboard | The new one |
|---|---|---|
| `Ask` (default at a console) | you choose one of the three below | |
| `Copy` (default without a console, such as `-NonInteractive`) | stays as it is | sent as a separate dashboard, "*title* (wintelefluxana *version*)", uid `<uid>-new` (replaced by the next copy) |
| `Keep` | stays as it is | not sent; it is in `output\` |
| `Replace` | replaced; your version stays in Grafana's history (**Dashboard settings > Versions** > Restore) | sent |

An unedited dashboard is replaced without asking. **Local installs** work the same way: Grafana
loads the dashboards from files and would reload a changed file over your edits, so the installer
first compares the dashboard in Grafana with the file it came from, using the install's own
Grafana token (service account `wintelefluxana`, in an admin-only file in `<DataRoot>\grafana`).
`Keep` leaves the file alone; `Copy` sends the new one through Grafana's API, so you can delete it
there. An install made before 1.8.0 that asked for a Grafana password has no token yet: run it once
with `-GrafanaAdminPassword`; until then, upgrades replace the dashboards as before (your edits stay
in Grafana's version history).

**After an upgrade:** the token or password is not kept, so an upgrade cannot send the dashboard
by itself. When the new version changed it, the upgrade says so; send it with
`import-dashboard.ps1` as above (edits are kept as described).

**The tray's Open dashboard** on a remote install opens only the address you give it, as you give
it: `-DashboardLink`, the question after the Grafana dashboard step, or later the tray's
**Settings...** (`-` removes it). Copy it from your browser while the dashboard is open. Without
one, the tray shows a greyed-out **Dashboard: open it in your Grafana**. No link is built from the
Grafana address: whether a browser can use one depends on how your Grafana is set up (proxies,
sign-in), which the installer cannot see.

For Grafana in Home Assistant, use the add-on's panel address, such as
`https://<home-assistant-host>/a0d7b954_grafana` (Home Assistant signs you in there). It opens
Grafana's home page, so make the dashboard Grafana's home dashboard (**Administration > Default
preferences > Home dashboard**). Do not use the add-on's direct port (`:3000`) for a browser:
Grafana refuses a session signed in there ("origin not allowed"), and because browsers share
cookies across ports, that session also breaks the add-on in Home Assistant's sidebar until the
`grafana_session` cookies for your Home Assistant host are deleted.

**Grafana in Home Assistant (the Grafana add-on):** the add-on is opened through Home Assistant
(ingress) and has no network port by default, so nothing else can reach it. To import over the
API, open the add-on's **Configuration > Network**, enter a host port for `80/tcp` (for example
`3000`), save and restart the add-on. If the add-on has `ssl: true`, that port is HTTPS with your
Home Assistant certificate: use the host name the certificate is for. The port redirects to
Grafana's ingress path (`https://<home-assistant-host>:3000/api/hassio_ingress/<long id>`). The
installer and `import-dashboard.ps1` find that path by themselves, so
`https://<home-assistant-host>:3000` is enough. They follow a redirect only on the same scheme, host
and port, or from `http` to `https` on the same host. When Grafana's address leads to another one,
they stop before signing in and name it: give that address instead if it is your Grafana.
Your Home Assistant login does not sign you in there: create the service account in Grafana
itself (open Grafana from the Home Assistant sidebar, then Administration), as above.

**Grafana datasource:** add an **InfluxDB** datasource with **Query language: InfluxQL**, the
InfluxDB URL and **Database** `pcmetrics` (the bucket name on 2.x). Name it `PC Metrics`. Then:

- **1.x:** enter the Grafana user and password.
- **2.x / 3.x:** leave user and password empty and add a **custom HTTP header** `Authorization`
  with the value `Token <your grafana token>`. Newer Grafana versions also offer a **Product**
  choice (for example *InfluxDB 3 Core*) with a token field: either way works.

If your datasource has another name, generate the dashboard with it
(`-GrafanaDatasource 'My InfluxDB'`), or pick it once in the dashboard's **InfluxDB** dropdown and
**Save dashboard** with **Update default variable values** ticked.

## Local install: InfluxDB and Grafana on the PC

```powershell
.\install.ps1 -Local -SensorSource hwinfo      # or lhm
```

Setup asks whether Grafana needs signing in:

- **Open dashboards without signing in** (`-GrafanaAnonymous`): anyone who can reach Grafana
  sees the dashboards read-only (Grafana's Viewer role) and cannot change anything. Read-only
  means all collected telemetry, not only the panels: a viewer can run their own read queries. Good for a
  display that is always on (kiosk, in-case screen) and for not having to remember a password.
  The `admin` account still exists for changes: if you do not pass `-GrafanaAdminPassword`, a
  random password is generated and saved to `C:\ProgramData\wintelefluxana\grafana\admin-password.txt`
  (readable by administrators only).
- **Require signing in**: you choose the password. The user name is **`admin`**.

Then it installs:

| | |
|---|---|
| **InfluxDB 1.13.2** | Program in `C:\Program Files\wintelefluxana\influxdb`, data in `C:\ProgramData\wintelefluxana\influxdb`. Listens on `127.0.0.1:8086` only, with authentication on: generated accounts `telegraf` (read and write on `pcmetrics`) and `grafana` (read-only, used by the datasource, so nothing done in Grafana can change data), in `credentials.json` (administrators only). The scripts that read the data (incident reports, benchmarks) use Telegraf's account, so run them elevated. Keeps **30 days** (`-RetentionDays 90`, or `0` = forever). |
| **Grafana 13.4.1** | **http://localhost:3000** (opens the PC dashboard), with the dashboard and the `PC Metrics` datasource already provisioned. Usage reporting, update checks and every data-source plugin except InfluxDB are off. |
| **How they run** | Two scheduled tasks, `wintelefluxana InfluxDB` and `wintelefluxana Grafana`: start at boot as SYSTEM at **below-normal CPU priority**, restart if they stop. |
| **Downloads** | Pinned versions from [`dependencies.json`](../src/dependencies.json), checked against SHA-256 hashes before anything is stopped or replaced. |

- `-GrafanaLan` lets phones/other PCs open Grafana (Windows Firewall rule for **Private** networks only). InfluxDB stays local. With `-GrafanaAnonymous` too, anyone on that network can view the dashboards (including process and device names) without signing in.
- Switch an existing install: `.\install.ps1 -Upgrade -GrafanaAnonymous` (the admin password you chose stays as it is). `-Upgrade` keeps the choice from then on; `-Upgrade -GrafanaAnonymous:$false` requires signing in again.
- An upgrade keeps a program that is already the pinned version if none of its files was changed. It keeps replaced program folders until the new versions answer; if they don't, the old ones are put back.
- The first upgrade from 2.0.0 or earlier downloads both once more ([why](security.md#the-local-influxdb-and-grafana)).
- `.\scripts\Install-LocalStack.ps1 -ConfigOnly` downloads and writes config files without starting or registering anything.

## What the installer does

| Step | Details |
|---|---|
| Preflight | Admin rights (unless `-GenerateOnly`/`-Validate`/`-WhatIf`), with HWiNFO as the source: HWiNFO found and publishing fresh readings (or, after asking, installed/configured/started: [details](#hwinfo-setup-by-the-installer)), HWiNFO auto-start, and ownership of existing services: a service it did not create is never touched without `-Force`. |
| Check InfluxDB | Detects the version, then writes one test point (measurement `wintelefluxana_install`) to confirm the credentials. On 3.x it first checks that the database exists. Skipped by `-GenerateOnly`. |
| Discover hardware | Scans the sensors with the checked collector and writes `output\hardware-profile.json` (schema-versioned, validated; [the scan](#the-collector)). With the 1.x plugin it reads HWiNFO's shared memory directly. Refuses stale data (HWiNFO hung or window closed). |
| Generate | `output\telegraf.conf` (password/token as a `${INFLUX_PASSWORD}`/`${INFLUX_TOKEN}` placeholder) and `output\dashboard.json`. Panels whose sensors no profile has are dropped. An install makes these files in a new folder that only administrators can change and uses them from there; `output\` (`-OutputDir`) gets copies. Changing a copy changes nothing of the install. |
| Stage | Downloads Telegraf into a restricted staging folder, verifies it (SHA-256 and Authenticode signature), copies and checks the collector there (with the 1.x plugin: downloads that, SHA-256), writes the real config with the credentials (SYSTEM and Administrators only), and validates it with `telegraf --test`: every input that can run before installing is gathered once, and its errors are read per input, because `telegraf --test` succeeds even when inputs fail. A rejected event log query stops the install; other input errors (for example performance counters on a non-English Windows) are shown as warnings. Nothing running is touched yet. |
| Back up | The current install (binaries, config, service settings) goes to `C:\ProgramData\wintelefluxana\telegraf\backups\<time>`. The last 3 are kept; only the newest keeps the program files (about 350 MB), the older ones keep config, profile and scripts. |
| Install | Stops the service, copies to `C:\Program Files\wintelefluxana\telegraf`, registers/updates the `wintelefluxana-telegraf` service (LocalSystem, delayed auto-start, restart on failure) and starts it. |
| Verify | Waits until new sensor data from this PC arrives in InfluxDB and the collector's own health says it wrote readings (with the 1.x plugin: until this service's own statistics, tagged `wtf_collector`, show it gathering), so another Telegraf on the same PC cannot satisfy the check (needs read access: the write user on 1.x usually has none, so pass `-ReadUsername`/`-ReadToken`, or it falls back to checking `telegraf.log`). |
| Roll back | Any failure after the backup restores the previous files, service configuration and state (and an old `telegraf` service it stopped). With `-Local`, the local InfluxDB and Grafana are part of the same rollback: replaced program folders and configs are put back and the old versions restarted, and tasks, folders and the firewall rule this run created are removed. Existing data is never deleted. |
| Record | Writes `C:\ProgramData\wintelefluxana\install-manifest.json`: every path, service, task and firewall rule it created, the versions and settings (never credentials). The uninstaller works from this file. |

## Modes, parameters and exit codes

| Mode | What it does |
|---|---|
| *(no flags, in a console)* | Asks what to do, as the [setup window](#the-setup-window) does: remote / local / generate only, or upgrade / repair when an install exists. |
| `-InfluxUrl ...` | Install (or reinstall) sending to that server. |
| `-Local` | Install InfluxDB + Grafana on this PC too. |
| `-KeepLocalStack` | Moving a `-Local` install to your server: keep the local InfluxDB and Grafana running instead of removing them ([moving](#moving-a-local-install-to-your-server)). |
| `-Upgrade` | Re-install with the settings recorded in the manifest (new release, new hardware). Credentials are re-used from the installed config, for the server and account they were given for. |
| `-Repair` | Like `-Upgrade`, also re-using the installed hardware profile, and reinstalling a local InfluxDB and Grafana (an upgrade keeps them when their pinned version is unchanged). |
| `-GenerateOnly` | Only write the files to `output\`. No admin, no service, no write to InfluxDB; offline with `-InfluxVersion`. An installed copy writes them to a new folder in the temporary folder instead and says where, so that the install stays as it is (`-OutputDir` chooses another folder; one that holds programs, config or data of the install is refused with exit code 2). |
| `-Validate` | Check InfluxDB connectivity and credentials, then stop. |
| `-WhatIf` | Discover, generate (to the same place as `-GenerateOnly`) and print every action an install would take. |
| `-Interactive` / `-NonInteractive` | Always ask / never ask (fail with exit code 2 if something is missing). |
| `-ChangeSettings` | Open the wizard at **Change the settings of this install** (what the tray's **Settings...** runs). |

Other useful parameters:

| Parameter | Purpose |
|---|---|
| `-InfluxVersion` | `1`, `2` or `3` to skip detection. |
| `-Username`/`-Password`, `-Token`, `-Organization` | Write credentials (prompted when missing and someone is at the console). |
| `-ReuseInfluxCredential` | Use the installed InfluxDB password or token also for another server, version, user or organization than it was given for. Without it, a new one is asked for, or a run without a console stops with exit code 2 ([credentials](security.md#credentials)). |
| `-ReadUsername`/`-ReadPassword`, `-ReadToken` | Optional read credentials for the delivery check. |
| `-CaCertificate` | PEM file of a private CA for an `https://` InfluxDB. Certificate validation is never turned off. |
| `-ProfilePath`, `-ExtraProfiles` | Re-use an edited profile; add other PCs' profiles to the shared dashboard. |
| `-HWiNFOPath` | A portable or non-standard `HWiNFO64.exe` (or its folder). |
| `-InstallHWiNFO`, `-ConfigureHWiNFO` | Without a console: allow installing HWiNFO through WinGet, and changing its settings and starting it ([details](#hwinfo-setup-by-the-installer)). |
| `-Interval`, `-HwinfoInterval` | How often everything is collected, the sensors included (10s); and how often the 1.x HWiNFO plugin reads (1s; not used by the 2.0 collector). |
| `-BufferLimit`, `-DiskBuffer` | Output buffer (default: sized for ~5 minutes of InfluxDB outage) and an on-disk buffer that survives restarts. See [operations](operations.md#durability-and-buffering). |
| `-WireView`, `-PresentMon` | Keep those dashboard panels even if not detected right now. With LibreHardwareMonitor, `-PresentMon` is the game FPS and frame times themselves, which the collector gets with Intel's PresentMon: on by default, `-PresentMon:$false` turns them off, and the choice is recorded ([game readings](data-model.md#game-readings)). |
| `-FrameCapture` | Exact benchmark FPS: Intel's PresentMon console app, used if already on the PC (Intel-signed, supported version), else downloaded and verified; adds the exact columns to the benchmark table. Off by default; the choice is recorded (turned off stays off); version, SHA-256 and source are recorded; rolled back with a failed install; `-FrameCapture:$false` removes it ([details](benchmarks.md#setting-up-frame-capture)). |
| `-CaseDisplay Wide\|Tall\|Small\|None` | Layout of the [case display](dashboard.md#case-display) dashboard generated next to the full one (default `Wide`; `None` = not generated). |
| `-FirstDashboard Canvas\|Full` | (2.0) What [opens first](canvas-dashboard.md#opening-first): the Canvas overview (default) or the full dashboard. Upgrades keep the choice. |
| `-NoKioskLink` | Do not share the case display as a public [kiosk link](dashboard.md#kiosk-mode-setup) (recorded; kept by upgrades). |
| `-GrafanaToken` / `-GrafanaCredential`, `-DashboardUpdate Ask\|Keep\|Copy\|Replace` | Send this PC's dashboard and the All PCs overview to your Grafana (checked first), and what happens to [one edited in Grafana](#4-import-the-dashboard). A token is kept (administrators only) for later upgrades and the tray's refresh; a password never. `-ForgetGrafanaToken` deletes the kept token. |
| `-Tray` [`-TrayUser <account>`] | The [tray icon](tray.md) for the account signed in at the console (or the one given). On by default for a new install when someone is signed in; `-Tray:$false` leaves it out or removes it. Upgrades keep the choice. |
| `-TrayAllUsers` | Turns the tray on for [every account that signs in](tray.md#for-every-user) to this PC, with pausing, benchmarks and exports for each (administrator approval each time). Works with nobody signed in; `-TrayAllUsers:$false` goes back to one account. Upgrades keep the choice. |
| `-TrayStartup` | (2.0) Whether the tray starts [with Windows](tray.md#starting-with-windows): on for a new install; `-TrayStartup:$false` leaves it to the Start menu. Upgrades keep the choice; `-TrayStartup` also turns on again what was turned off in Task Manager. |
| `-ResumeAfterRestart` | A pause from the tray ends at the next restart. By default a pause lasts until **Resume**, also across restarts ([pausing](tray.md#pausing-collection)). `-Upgrade -ResumeAfterRestart:$false` goes back to the default. |
| `-ServiceName`, `-InstallDir`, `-DataDir` | Override the service name and folders. |
| `-TelegrafVersion` [`-AllowUnpinnedTelegraf`] | Another Telegraf version; unpinned versions need the explicit switch (the signature is still checked). |
| `-MigrateLegacy` / `-KeepLegacy` | See [legacy install](#moving-an-older-install-legacy-telegraf-service). |
| `-VerifyTimeoutSec`, `-SkipVerify` | Delivery check timeout (default: max(90 s, 6 intervals)), or skip it. |
| `-Force` | Take over an existing service named `-ServiceName` that is not recorded as wintelefluxana's. |
| `-SensorSource` `lhm\|hwinfo` | (2.0) Where the sensor readings come from, through the project's own collector: HWiNFO, or LibreHardwareMonitor (`lhm`), which needs no HWiNFO but exposes fewer sensors. Without it, a new install and the first upgrade from 1.x use the collector with HWiNFO, and later upgrades keep what the PC has. `''` selects the 1.x HWiNFO plugin, as a 1.x `-ProfilePath` does ([details](#the-collector)). |
| `-CollectorDir` | (2.0) The unzipped collector package `-SensorSource` installs. Default: `collector\` next to `install.ps1`, where a release has it. The package must be intact (its manifest and every file's SHA-256) and trusted (pinned or signed, [below](#the-collector)), checked before anything is touched and again on the copy that is installed. |
| `-AllowUntrustedCollector` | (2.0) Installs a `-CollectorDir` package that is neither pinned nor signed, such as a CI or local development build. Prints a warning and is recorded in the manifest; only for packages you built or trust. |
| `-AppDir` | (2.0) The unzipped [app](#the-app) package to install: the compiled tray and setup window. Default: `app\` next to `install.ps1`, when it is there. Checked and trusted like `-CollectorDir`. |
| `-AllowUntrustedApp` | `-AllowUntrustedCollector`, for the app package. |
| `-InstallPawnIO` | (2.0, with `lhm`) Install the PawnIO driver without asking first; its own setup opens. `-InstallPawnIO:$false`: do not install it, and do not ask again ([missing sensors](#the-collector)). |
| `-ExcludeSensor`, `-HideSensor`, `-HidePanel` | (2.0) Sensors that are not collected; sensors and panels that are collected but not on the dashboard ([details](#choosing-sensors-and-panels)). |

**Exit codes:** `0` installed and delivery verified, `10` installed but delivery not verified
(check Grafana), `2` invalid parameters or preflight failed, `3` InfluxDB unreachable or rejected
the credentials, `4` install failed and was rolled back, or a folder it needs cannot be trusted (then before anything is changed), `5` install failed and the rollback was
incomplete (the message says what to fix), `6` conflict with an existing installation (nothing
changed), `7` the installed version is newer than this one (nothing changed), `1` anything else.

## The setup window

`wintelefluxana.exe setup` asks [the questions](#the-questions) in a window, with the
same suggested answers as the console. `install.ps1` still does the work, so the result is the same install, with the same checks and
the same rollback. The flags and the console questions stay.

![The setup window's first question, What do you want to do: install InfluxDB + Grafana on this PC (recommended for a first install, chosen), send to an existing InfluxDB server, or only generate the files](images/setup-start.png)

It asks where the sensor readings come from, with HWiNFO chosen:

![The setup window's question Where should the sensor readings come from: HWiNFO (recommended, the most sensors, chosen) or LibreHardwareMonitor (works without HWiNFO, but can show fewer sensors)](images/setup-sensor-source.png)

then for the options:

![The setup window's options: gaming panels, GPU power connector panels, keep unsent data on disk, tray icon, tray icon for every user, stay paused after a restart, and exact benchmark FPS](images/setup-options.png)

and shows a summary before anything is changed:

![The setup window's summary before a local install, with the choices made, a button that only shows what would be done, and Install](images/setup-summary.png)

More of its pages: [InfluxDB and Grafana on this PC](images/setup-local.png), [PawnIO](images/setup-pawnio.png), [HWiNFO is missing](images/setup-hwinfo.png),
[case display](images/setup-case-display.png), [finished](images/setup-finished.png), [a PC with 1.x](images/setup-upgrade.png).

Ways to open it:

- `app\wintelefluxana.exe setup` in the setup folder;
- the [one-liner](#1-get-the-files) without options;
- **wintelefluxana setup** in the Start menu, with the Windows Installer package.

**Change the settings of this install** opens the [settings window](#the-settings-window).

What it does:

- **Administrator rights:** Windows asks for them after the first page, before you type a password. Only generating the
  files does not need them; it suggests a folder in your documents when the usual one is for administrators only.
- **Checks on the way:** the InfluxDB address, the Grafana address and account, and HWiNFO are checked when you press
  **Next**. A wrong answer is said on the page it belongs to.
- **Sensor source:** HWiNFO is preselected; LibreHardwareMonitor says
  what can be missing. On a PC with 1.x, the page also says what changes with 2.0 ([from 1.x to 2.0](#the-collector)).
  **Repair** keeps the 1.x plugin. With LibreHardwareMonitor,
  setup offers the PawnIO driver and explains what it is. After a no, an upgrade or repair does not ask again;
  the settings window has a box for it.
- **HWiNFO** has a page of its own when it is missing, closed, or does not share its readings. Setup installs, changes
  or starts HWiNFO only if you choose that. HWiNFO's and PawnIO's own installers open their own window, which can be
  behind the wizard: answer them there.
- **Moving from InfluxDB on this PC to a server:** an option keeps the InfluxDB and Grafana here (`-KeepLocalStack`).
  They are removed unless you untick it; their data is kept either way.
- **Unsigned builds:** a release is signed. When the app or the collector in the setup folder is not (a development build), one page names them and asks
  whether to install them. The box is not ticked in advance. It does not ask again for a build this PC has already. When their
  files are damaged, setup says so and installs nothing.
- **Summary:** nothing is changed before you press **Install** there. **Only show what would be done** lists the steps
  and makes the files to look at. It is not there for generating files, which writes them either way, nor while HWiNFO
  still has to be installed or started: setup plans from its readings.
- **While it works** you see the current step and the log. Closing the window asks first. If you stop an install, its
  programs are ended and it cannot be rolled back at that moment: run setup again to complete it.
- **At the end** it says how it went and what is left to do. **Copy the log** copies everything it wrote; passwords and
  tokens are blanked out. After most failures, **Try again** starts it once more with the same answers.
- **Another setup or settings window** that is open can be in the way of the files. Setup then asks you to close it, and has
  changed nothing.

Passwords and tokens you type go to the installer through a private channel (its standard input). They are not in a
command line, an environment variable, a file or the log ([details](security.md#the-20-app-package)).

It works with the keyboard alone (Tab, arrow keys, Space, Enter for **Next**, Esc for **Cancel**), names its fields for
screen readers, and follows Windows' display scaling and contrast themes.

## The settings window

**wintelefluxana** in the Start menu, **Settings...** in the tray, or `app\wintelefluxana.exe settings` in the setup folder, opens one window with every setting
of the install. Windows asks for administrator rights once, when it opens.

![The settings window's General tab: tray icon, tray icon for every user, Start with Windows, stay paused after a restart and keep unsent data on disk](images/settings-general.png)

| Tab | Settings |
|---|---|
| **General** | tray icon, start with Windows, tray icon for every user, stay paused after a restart, keep unsent data on disk |
| **Sensors** | HWiNFO or LibreHardwareMonitor, the PawnIO driver, gaming panels, GPU power connector panels, exact benchmark FPS, and which sensors are collected |
| **Dashboard** | which panels and which sensors the dashboard shows |
| **Database** | your server: address, version, database, account, **Test connection**. InfluxDB on this PC: how many days to keep |
| **Grafana** | your Grafana: whether the dashboard is sent there, address, data source, sign-in, **Test connection**, and the address the tray opens. Grafana on this PC: access from other devices and signing in. Both: what happens to a dashboard you edited |
| **Case display** | Wide, Tall, Small or None |
| **About** | installed version, version of the setup files, folders, and links to the website, the releases and setup |

- **OK** and **Apply** run the installer with what you changed; everything else stays as it is. Collecting restarts briefly.
  When the setup files are newer than the install, it is upgraded too: the line above the buttons says so. **Apply** is off
  until something is changed and nothing is wrong with it.
- **Sensors to collect** lists every sensor of the last scan by device, with a box each. All are on until you turn one off. One that is
  off is not stored any more and is not in the dashboard; what was stored before stays. A new device is collected without asking.
- **Dashboard** hides a panel or a sensor that is still collected: show it again later, and its history is there. The installer builds
  the dashboard again when you apply. When it does not send dashboards to your Grafana, import the changed `dashboard.json` yourself.
- A search in these lists changes nothing by itself. **All shown** and **None shown** change only what the search shows.
- These lists need the 2.0 collector. Right after changing to it they appear with the next upgrade.
- **Passwords and tokens** that are saved are not shown. Leave a field empty to keep the saved one. Another InfluxDB server,
  another user or another Grafana address needs its own.
- A setting that does not apply to this install is greyed out, with the reason under it, or is not there.
- You see the current step and the log while it works, as in setup, and then how it went. **Back to the settings** shows them
  again.
- Moving between InfluxDB on this PC and a server, an upgrade and a repair stay in setup. Links in the window open it.
- Opening it a second time brings the open window to the front.

## The collector

The project's own [collector](data-model.md#the-collector) reads the sensors and hands them to Telegraf. It replaces the HWiNFO
plugin of 1.x. One PC has one sensor source, `-SensorSource`:

| | `hwinfo` (default in setup) | `lhm` (LibreHardwareMonitor) |
|---|---|---|
| Needs | HWiNFO64 running, with Shared Memory Support on | no other sensor program; PresentMon for game FPS (setup installs it); PawnIO for the CPU, the motherboard, the fans and the memory modules |
| Sensors | the most: 422 readings on the reference PC | fewer: 310 on the same PC; what is missing depends on the hardware |
| Time limit | HWiNFO Free: 12 hours per session; Pro: none | none |
| Game FPS on the dashboard | from HWiNFO's PresentMon sensor, when it is turned on | from Intel's PresentMon, which the collector runs |

The release has the collector in the `collector\` folder next to `install.ps1`, signed, so nothing else is needed:

```powershell
.\install.ps1 -Upgrade -SensorSource hwinfo      # or lhm
```

**Which one is used.** Setup's questions ask for it: HWiNFO is first and preselected, a PC keeps the source it has, and choosing
LibreHardwareMonitor says what can be missing before it goes on. With flags, `-SensorSource` names it. Without it a new install and
the first upgrade from 1.x use the collector with HWiNFO, and later upgrades keep what the PC has. `-SensorSource ''` stays on the 1.x plugin, and that is
remembered. So does a 1.x hardware profile given with `-ProfilePath`.

**LibreHardwareMonitor exposes fewer sensors.** Some CPU, GPU and memory temperatures, voltages and power readings are often
missing. The installer says this before it changes anything, and lists the key sensors it did not find at the end.

**The package.** `-SensorSource` takes the package in `collector\`; `-CollectorDir` names another one, such as a
[development build](development.md#the-20-packages). It is a self-contained Windows x64 build with a manifest that lists
every file and its SHA-256. The installer accepts it only when it is both intact and trusted:

- **Intact:** the manifest is well formed (relative file names inside the package only, each listed
  once, `Wtf.Collector.exe` as the program), every listed file has its recorded size and SHA-256,
  and the folder holds nothing else and no links or junctions.
- **Trusted:** the manifest itself cannot vouch for the package, so one of these must hold: the
  SHA-256 of its `collector-manifest.json` is pinned in [`dependencies.json`](../src/dependencies.json)
  (`collector.pinned`), or the package is a single-file build whose `Wtf.Collector.exe` and every
  other program file in it carry a valid Authenticode signature by the publisher and signing identity configured there
  (a package listing `*.runtimeconfig.json` or `*.deps.json` is never accepted as signed), or you
  pass `-AllowUntrustedCollector`. That is for development builds, which are not signed: the installer prints a warning
  and records the opt-in and the package's trust (`untrusted`) in the manifest.

A package that is not accepted stops the install before anything is touched (exit `2`). An accepted
package is copied, file by file as its manifest lists them, into a new administrators-only folder
in `C:\Program Files\wintelefluxana`, and checked again there; that checked copy is what is moved
into place. From there it is the normal transaction: the collector lands in an admin-only
`C:\Program Files\wintelefluxana\telegraf\collector`, the 1.x plugin is removed, and any failure
rolls back: a collector this run added is removed, one it replaced is put back, and after a failed
switch from 1.x the 1.x plugin returns. The choice is recorded in the manifest, so a plain
`-Upgrade` keeps collector mode and the installed collector, which must still match the manifest's
recorded SHA-256; a failed plain upgrade leaves that collector as it was. If an install is
interrupted (power loss, closed window) after it moved the previous collector aside, the next run
puts that copy back, or deletes it once the new one is the recorded one; it never deletes the only
working copy, and refuses (exit `2`) when neither copy can be shown to work. `-GenerateOnly` and
`-Validate` do not resolve the package. With `-SensorSource lhm` the HWiNFO preflight, its setup and
its auto-start check are skipped. [Security](security.md#the-20-collector-package) has the details.

**The sensor scan.** With `-SensorSource` the installer reads the PC's hardware with the collector
itself, so `lhm` needs no HWiNFO; `hwinfo` still needs HWiNFO installed and running. In order:

1. The settings are checked, then the package (above). It is copied into the administrators-only
   folder and checked again there. Without `-CollectorDir`, the installed collector is checked
   against the manifest instead.
2. That checked collector scans the sensors, for about ten seconds and never longer than two
   minutes: then it is stopped, with everything it started.
3. The [2.0 hardware profile](data-model.md#the-20-hardware-profile) is made from the scan, and from
   that the Telegraf config, the dashboard and the case display.
4. From there it is the install described above. The delivery check also requires the collector's own
   health line (`wtf_collector_health`) to say that it wrote readings: a service that runs but reads
   nothing fails the install, which rolls back.

A scan that finds no sensors, crashes or takes too long stops the install before step 3 with exit
`2` and the reason; an existing install keeps running. What the scan runs is only ever a checked
collector:

| Run | The collector | The hardware profile |
|---|---|---|
| install, `-Upgrade` | scans | from the scan, or `-ProfilePath` (then no scan) |
| `-Repair` | no scan | the installed one; a scan if that is still a 1.x one |
| `-WhatIf` | not copied, not run; the scan is listed as a step | `-ProfilePath`, or the installed 2.0 one if it can be read; with neither, no files are generated |
| `-GenerateOnly` | not run | `-ProfilePath` is required |
| `-Validate` | not run | not used |

`-ProfilePath` and `-ExtraProfiles` must be of the same generation: a 1.x profile with
`-SensorSource`, or a 2.0 one without it, is refused (exit `2`) before anything is changed.

**Missing sensors.** LibreHardwareMonitor reads the CPU, the motherboard and the memory modules
through the PawnIO driver. Without it the install works, with fewer readings, and its summary lists
which key readings have no value and whether the driver is there. The installer offers to
install PawnIO when it is missing: it asks first, or `-InstallPawnIO` agrees in advance, and PawnIO's own
setup opens through WinGet. It is separate software by namazso and optional: after a no, or a failed
driver install, the install goes on, and a no (`-InstallPawnIO:$false` says it in advance) is not asked about again. If you install PawnIO yourself,
run `.\rescan-hardware.ps1` for the new panels.

**From 1.x to 2.0.** The two read different data, so the 1.x dashboard stays as it is, with what was
collected until the upgrade, and the PC gets a 2.0 dashboard next to it:

- The 2.0 dashboard has its own uid (`wintelefluxana-pc2-<name>`, local `wintelefluxana-gaming2`) and
  " 2.0" at the end of its title. Its **1.x history** menu lists the 1.x dashboards. With your own Grafana
  the 1.x dashboard's PC menu lists the 2.0 one too; a local install's 1.x dashboard has no link to it.
- The 1.x hardware profile is kept as `hardware-profile-1.x.json` in
  `C:\ProgramData\wintelefluxana\telegraf`, and a 1.x `dashboard.json` in the output folder as
  `dashboard-1.x.json`. The manifest records the upgrade (`settings.upgradedFrom1x`: when, from which
  version, the 1.x dashboard's uid and title, the database).
- The tray's dashboard link moves to the 2.0 dashboard. The case display's kiosk link stays the same
  and shows the 2.0 one once the installer can send it to Grafana; it says so when it could not.
- The All PCs overview and the [alert rules](alerting.md#1x-and-20-pcs) read both: an upgraded PC
  is one row, tile and line, across the upgrade. The overview is a dashboard of its own, **All PCs** (uid `wintelefluxana-overview2`). The 1.x overview (**wintelefluxana: All PCs**, uid `wintelefluxana-overview`)
  stays as it is: PCs still on 1.x keep sending it, and it shows 1.x data only. Delete it once no PC
  runs 1.x. If it was your organization's home dashboard, the new one becomes the home. Alert rules installed before need the script run again.
- Nothing offers to delete the 1.x dashboard yet. `.\install.ps1 -Repair -SensorSource ''` goes back to
  1.x, its dashboard and the kept 1.x hardware profile; HWiNFO is needed again to collect.

One thing changes for the user: lines arrive about every ten seconds (the collection interval)
instead of every second ([data model](data-model.md#the-collector)). The tray's sensor line reads the
collector's own health.

## Choosing sensors and panels

With the 2.0 collector, everything found is collected and shown. The **Sensors** and **Dashboard** tabs of the
[settings window](#the-settings-window) turn off what you do not want.

![The settings window's Sensors tab: the source, HWiNFO, and a list of every sensor by device with a checkbox each; 446 of 446 are collected](images/settings-sensors.png)

![The settings window's Dashboard tab: the dashboard's rows and panels with a checkbox each; 98 of 98 are shown](images/settings-dashboard.png)

`install.ps1` does the same:

```powershell
.\install.ps1 -Upgrade -ExcludeSensor 'Network|nic[ethernet]|nic_rate|BytesPerSecond|nicName=Ethernet|op=upload'   # not collected
.\install.ps1 -Upgrade -HidePanel p301, p404                 # collected, but not on the dashboard
.\install.ps1 -Upgrade -ExcludeSensor @() -HidePanel @()     # everything on again
```

- **Not collected** (`-ExcludeSensor`): the sensor is not written to InfluxDB and not shown. What was already
  written stays. Turned on again, it is recorded from then on.
- **Not shown** (`-HideSensor`, `-HidePanel`): still collected, so it can be shown later with its history.
- **Names.** The ids of the sensors and the keys of the panels of this PC are in `dashboard-catalog.json`, in the
  output folder of an install. One this PC does not have is kept, with a warning: the device may come back.
- **Each switch replaces its whole list**; one that is not given stays as it is. Upgrades, repairs and
  `rescan-hardware.ps1` keep the choices, and a failed install puts the previous ones back.
- **What is refused** (exit `2`, nothing changed): choices that leave nothing to collect, and a collector package from
  before the choices existed. Without the 2.0 collector the three switches are refused too.
- With `-GenerateOnly` only the lists given count, not those of the installed version.
- Run these at a PowerShell prompt. `powershell.exe -File install.ps1` passes a list as one text.

## The app

The app is one Windows program, `wintelefluxana.exe`: the [setup window](#the-setup-window) (`setup`), the
[settings window](#the-settings-window) (`settings`) and the [tray icon](tray.md) (`tray`). Every install or upgrade from a release installs it. It works with
either sensor source, and with the 1.x plugin.

- **Where it comes from.** `-AppDir`, or else `app\` next to `install.ps1`, where a release has it, signed. An unsigned
  [development build](development.md#the-20-packages) needs `-AllowUntrustedApp`. A setup folder without the package, such as a source checkout, installs the PowerShell tray.
- **What is accepted.** The same rules as for the collector: intact, and pinned, signed or allowed with
  `-AllowUntrustedApp` ([security](security.md#the-20-app-package)). A refused package stops the install before anything is touched (exit `2`).
- **What changes.** The app goes to `C:\Program Files\wintelefluxana\app`, which only administrators can
  change. The tray starts [with Windows](tray.md#starting-with-windows) from the PC's startup items, in place of the
  scheduled task an earlier version made, and **wintelefluxana** is in the Start menu of every user: it opens the
  tray and the settings. The manifest records all of it.
- **Names in use.** A startup item called `wintelefluxana` that starts another program stops the install before
  anything is touched (exit `6`), unless `-TrayStartup:$false` leaves the name alone. Another program's Start menu entry
  of that name stays, with a warning, and none is made.
- **If the install fails,** the previous app, startup item, Start menu entry and tray task come back, and what was new
  is removed.
- **While it runs.** A running tray is ended for the change and started again, for each signed-in person who had one. The
  installer then looks whether it runs, and says so if it does not. A setup window that runs from
  a folder the install replaces is yours to close: the installer says so and changes nothing (exit `2`).
- **Later runs.** An upgrade or repair without a package keeps the installed app. If its files are missing or
  changed, the installer warns and the PowerShell tray is used.
- **Uninstalling** ends the app and removes it.

## Upgrade, repair and rollback

```powershell
.\install.ps1 -Upgrade      # after downloading a new release, or after changing hardware
.\install.ps1 -Repair       # service broken or files damaged: same settings, same hardware profile
```

Both read the settings from the manifest; any flag you pass overrides the recorded value. The first `-Upgrade` of a 1.x install
changes it to the 2.0 collector with HWiNFO, unless `-SensorSource` says otherwise ([from 1.x to 2.0](#the-collector); [what changes](release-notes-2.0.0.md#upgrading-from-1x)). The
upgrade follows the same staged path as an install: if the new version fails validation, nothing is
replaced; if it fails after the swap (service won't start, no data arrives), the previous version is
restored automatically and the exit code is `4`. Exit code `5` means the restore itself failed: the
message lists the backup folder to restore from by hand.

The install manifest and the data folder `C:\ProgramData\wintelefluxana` must be changeable by administrators only. A
file or folder that a user account owns does not qualify, also when that account is an administrator; an install from
before 1.1.1 can be like that. The installer then names the path, changes nothing and stops (exit code `6`, or `4`
for a data folder without a manifest). Set its owner to the Administrators group, remove other accounts' right to
change it, and run the installer again ([files and folders](security.md#files-and-folders)).

Run an upgrade from the installed setup folder (`C:\Program Files\wintelefluxana\setup`), or
through the release's `get.ps1`, which refreshes that folder first. An install or upgrade run from a
copy somewhere else (a download, a repository checkout) copies itself into that folder (only
administrators can change it): the tray's Settings, Pause and benchmarks always run the installed
version from there, never from a folder your account can change. Only the files of a release are
copied (not your generated files, a `.env` you made in `deploy`, or anything you added), because
every user of the PC can read that folder. A failed upgrade puts the previous folder back.

### With the Windows Installer package

From 1.14.0 on, each [release](https://github.com/Berman510/wintelefluxana/releases/latest) has
`wintelefluxana-<version>.msi` and its `.sha256`. The package and the PowerShell scripts in it are
signed; the publisher is **Charles Berman**. Windows SmartScreen may still warn about a new release
that few people have downloaded yet: check the publisher, or the [build
provenance](security.md#checking-where-a-release-came-from), before you continue.

It takes over an install made with `get.ps1` or the ZIP when you run its setup, and keeps its settings.

**Installing or upgrading the package does not install or update the collector.** The package puts the
setup files on the PC. The collector (the service that sends the data), the tray and the dashboards are
installed and updated by setup, which can undo its own changes if something fails. Until setup has run:

- a new PC collects nothing;
- a PC that already has wintelefluxana keeps running its old version, although Windows' installed apps
  lists the new one.

**By hand:** leave **Open wintelefluxana setup now** ticked on the installer's last page, or open
**wintelefluxana setup** from the Start menu later. From 1.14.0 on, the tray also offers
**Finish the update to *version*...** ([tray](tray.md#updates)).

**From the tray** (after 2.1.0): **Check for updates**, then **Update**, does both steps: it downloads the new package, checks and installs
it, and opens its setup, which upgrades with your settings ([updates](tray.md#updates)). An install made
with `get.ps1` or the ZIP becomes one with the package that way. From 2.1.0 or older, take the steps by hand once.

**Silently** (`msiexec /qn`) no window opens, so run both steps, elevated:

```powershell
$p = Start-Process msiexec.exe -ArgumentList '/i', '"C:\path\to\wintelefluxana.msi"', '/qn', '/norestart' -Wait -PassThru
if ($p.ExitCode -notin 0, 3010) { throw "The package was not installed (exit code $($p.ExitCode))" }
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$env:ProgramFiles\wintelefluxana-setup\install.ps1" -Upgrade -NonInteractive
```

On a new PC, replace `-Upgrade` with the settings of the install, such as `-Local -SensorSource hwinfo`; a PC with 1.x changes to the 2.0 collector by itself
([parameters](#modes-parameters-and-exit-codes)). Check the second command's
[exit code](#modes-parameters-and-exit-codes) too: it says whether the collector was updated.

### Going back to an older version

`install.ps1` and `get.ps1` refuse to install an older version over a newer one, because it may not
understand the newer one's settings. To go back, [uninstall](#uninstall) first (the local history is
kept by default), then install the older release. A failed upgrade needs none of this: the previous
version is restored automatically.

## Moving a local install to your server

A `-Local` install can move to an InfluxDB on another machine (a NAS, Home Assistant, a home
server) with an upgrade that names it:

```powershell
.\install.ps1 -Upgrade -InfluxUrl http://192.168.1.10:8086 -Username telegraf -Password (Read-Host -AsSecureString)
```

Use an account that may write to the database ([accounts](#accounts-wintelefluxana-uses-on-your-servers)).
The installed password is for the InfluxDB on this PC and is not sent to the server, so give the
server's own. Telegraf then sends to that server, and the InfluxDB and Grafana on this PC are no longer used:

- **Removed by default** once the new install works: their scheduled tasks, firewall rule and
  program folders. The setup wizard asks first (default yes).
- **Their data is kept** in `C:\ProgramData\wintelefluxana` (InfluxDB history, Grafana settings).
  The history is not copied to the server; delete the folder when you no longer need it.
- **`-KeepLocalStack`** keeps them running instead. They stay recorded, so the uninstaller
  still removes them, and a later `.\install.ps1 -Upgrade -KeepLocalStack:$false` removes them.

The dashboard goes to the server's Grafana as for any remote install ([step 4](#4-import-the-dashboard)).

## Moving an older install (legacy `telegraf` service)

Releases before 2026-12 installed a service named `telegraf` in `C:\Program Files\Telegraf`. The
current installer never modifies a service it did not create:

| Situation | What happens |
|---|---|
| `telegraf` service whose config has the wintelefluxana header | Install stops with exit code 6 and explains the choice; add `-MigrateLegacy` to replace it (its config is backed up, the service is removed after the new one works, and its folder is deleted only if it holds nothing but Telegraf files), or `-KeepLegacy` to leave it (both will then report data). |
| `telegraf` service you set up yourself (no header) | Left alone. `-MigrateLegacy -Force` replaces it anyway, with the same backup and rollback. |

## Credential rotation

1. Create the new password/token in InfluxDB (or re-run `setup-influxdb.ps1 -ResetPasswords`).
2. `.\install.ps1 -Upgrade -Password (Read-Host -AsSecureString)` (1.x) or `-Token (...)` (2.x/3.x).
3. Revoke the old one once the installer reports the delivery as verified.

The credential only exists in the installed `telegraf.conf` (SYSTEM and Administrators only) and in
the backups next to it, which have the same permissions.

## Backup, restore and retention

- **Remote InfluxDB:** back it up the way that server recommends (`influxd backup`, the Home Assistant backup, volume snapshots). Nothing on the PC needs backing up except, optionally, `output\hardware-profile.json` if you edited it.
- **Local stack:** stop both scheduled tasks, copy `C:\ProgramData\wintelefluxana` (InfluxDB data and Grafana settings), start them again. Restore = the same in reverse, in an elevated window. If the next upgrade refuses the restored files because they belong to your account, [hand them to Administrators](troubleshooting.md#the-data-of-the-local-influxdb-and-grafana-is-refused).
- **Retention:** `-RetentionDays` on `setup-influxdb.ps1` (remote) or `install.ps1 -Local`. Roughly 0.5-4 GB per month per PC, with the 1.x plugin, which sends every HWiNFO reading every second. The 2.0 collector sends them every 10 seconds by default, so much less.

## Uninstall

Installed with the one-liner? `& ([scriptblock]::Create((irm https://github.com/Berman510/wintelefluxana/releases/latest/download/get.ps1))) -Uninstall`
removes it, along with the setup folder (which stays when you cancel, or keep the files with
`-KeepFiles`). Or, in `C:\Program Files\wintelefluxana\setup` (or
wherever you extracted the ZIP), run `.\uninstall.ps1` with no arguments to see what is installed
and choose, or:

wintelefluxana itself is always removed: the collector service, its program folder, its config (which
holds the InfluxDB credentials), logs and backups, the tray and the installer copy it uses. Each
optional part this install added is listed, checked to be removed or not, with a flag for the same:

| Part | What it is | Default | Flag |
|---|---|---|---|
| Frame capture and game readings | the PresentMon copy in `C:\Program Files\wintelefluxana\presentmon` | removed | `-KeepFrameCapture` |
| Local InfluxDB and Grafana | the programs, their startup tasks and firewall rule (`-Local` installs) | removed | `-KeepLocalStack`: they keep running |
| Local history | their data in `C:\ProgramData\wintelefluxana\influxdb` and `grafana` (history, Grafana settings and dashboards), and the sessions of benchmarks run with administrator rights (`users`) | kept | `-RemoveData` |
| Reports | incident reports, diagnostics exports and raw benchmark captures | removed | `-KeepReports` |
| HWiNFO | only if the installer installed it (through WinGet) and it is still that install: the same uninstall entry, folder and version | kept | `-RemoveHWiNFO` |
| PawnIO driver | the same rule as HWiNFO | kept | `-RemovePawnIO` |

```powershell
.\uninstall.ps1                               # the defaults above
.\uninstall.ps1 -RemoveData                   # ... and the local history
.\uninstall.ps1 -KeepLocalStack               # keep the local InfluxDB and Grafana running, with their data
.\uninstall.ps1 -KeepReports -RemoveHWiNFO    # keep reports; remove the HWiNFO the installer added
.\uninstall.ps1 -KeepFiles                    # remove services and tasks only
.\uninstall.ps1 -NonInteractive               # the defaults, never asking anything (for scripts)
.\uninstall.ps1 -WhatIf                       # show what would be removed
```

The local InfluxDB and Grafana cannot be kept without their data: `-KeepLocalStack -RemoveData`
is refused before anything is changed. Benchmark results stay in the sessions when the raw
captures go.

`-NonInteractive` shows no menu and no confirmation, also when PowerShell is set to ask. The other
flags change what it removes. It cannot be combined with `-Interactive`, `-Confirm`,
`-RemoveHWiNFO` or `-RemovePawnIO`, whose uninstallers open a window.

**Exit codes of `uninstall.ps1`:** `0` done, `1` error (including a requested HWiNFO or PawnIO removal
that did not happen), `2` not elevated, or options that cannot be used (nothing changed), `3` cancelled in the
menu (nothing changed).

What is kept of wintelefluxana's own parts is recorded in
`C:\ProgramData\wintelefluxana\kept-components.json` (administrators only). Running
`.\uninstall.ps1` again offers to remove it (`-RemoveData` included), and installing again takes
it over: a `-Local` install upgrades the kept InfluxDB and Grafana in place with their data; a
remote install keeps them running and records them, so a later uninstall can remove them
(`-KeepLocalStack:$false` removes them during that install).

Only what the manifest (or that record) lists is removed, and only if it can be shown to still be
wintelefluxana's. A name, or a path that merely contains the right folder, is not enough:

- the manifest and the record are used only if administrators alone can change them and their
  folder, and they are not reached through a junction or link. Otherwise the uninstaller stops
  with exit code 1 before changing anything (`-WhatIf` warns and only shows what they list);
- the manifest must name the folder it is in as its data folder, and its other folders, service, tasks
  and firewall rule must be ones an install creates. A damaged manifest, or one that names something else, is not
  used, also not with `-WhatIf`. `install.ps1` (exit code 6) and `rescan-hardware.ps1` follow the same two rules;
- a service is removed only if it runs exactly the recorded program;
- the startup item and the Start menu entry of 2.0 only if they start this install's own program;
- a scheduled task only if every action runs a program (or a PowerShell script) inside that
  part's own folders; a firewall rule only if it allows the local Grafana program and nothing else;
- every folder is checked before it is deleted (no junctions or links, nothing outside the install
  and data folders). A folder that also holds files wintelefluxana did not create keeps them;
- `-RemoveData` removes only what an install creates in `C:\ProgramData\wintelefluxana`; any
  other file or folder there is kept and listed;
- the record of kept parts must name its own data folder, and the kept InfluxDB and Grafana must
  be the `influxdb` and `grafana` folders of the install folder. Otherwise it is not used.

Whatever fails a check is kept, with the reason shown. Anything that was on the PC before the
install (HWiNFO, PawnIO, PresentMon, an InfluxDB or Grafana) is never listed. Data in a remote InfluxDB and
dashboards in a remote Grafana are never touched.

An interrupted uninstall can be run again: what is to be kept is recorded first, and the manifest
is deleted last, so the next run finds the install and finishes. Running it once nothing is left
reports that no installation was found and exits 0.

HWiNFO is kept by default, even when the installer installed it: other programs (fan control,
Rainmeter, RTSS) often use it too. The installer records the uninstall entry that appeared while it
installed HWiNFO. HWiNFO is offered for removal only while that entry, its folder and its version
are unchanged: once HWiNFO was updated, reinstalled or moved, or it was recorded by 1.12.0 or
1.12.1 (which did not record the entry), it is not offered, and the uninstaller says why. With
`-RemoveHWiNFO` (or checked in the list), HWiNFO's own uninstaller opens through WinGet, last,
after everything else; if HWiNFO is still installed afterwards (cancelled or failed), the
uninstaller exits 1 and records it, so running it again with `-RemoveHWiNFO` retries. Without
WinGet, remove it in **Settings > Apps > Installed apps**. Its settings, license and the INI backup are never touched;
the manifest lists any HWiNFO settings the installer changed, so you can change them back in HWiNFO.
