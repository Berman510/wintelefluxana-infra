# Security model

[Back to the README](../README.md) · Reporting a vulnerability: [SECURITY.md](../.github/SECURITY.md)

## What runs with which privileges

| Component | Runs as | Why |
|---|---|---|
| `install.ps1`, `uninstall.ps1` | Administrator (elevated) | Register services, write to Program Files and ProgramData, set ACLs. `-GenerateOnly`, `-Validate` and `-WhatIf` run without elevation. |
| Telegraf service (`wintelefluxana-telegraf`) | LocalSystem | Reads HWiNFO's global shared memory, Windows performance counters, the System event log and nvidia-smi without per-user setup. Runs only the pinned Telegraf and plugin binaries, or the checked collector and its PresentMon, from admin-only folders. |
| Tray icon (`-Tray`, optional) | the signed-in user, not elevated (refuses to run elevated); with `-TrayAllUsers`, each user who signs in, in their own session | Reads only public files (Telegraf's allow-listed counters, `tray.json`, the pause state) and, in the compiled tray with HWiNFO as the source, HWiNFO's shared memory, to warn when a game is recorded under another program's name; never a credential. Opens http(s) links; checks GitHub for a newer release, and installs one only when asked, through [an elevated program](#updates-from-the-tray) that it tells nothing but the version; starts the installed `install.ps1` (the compiled tray: the installed setup window), `Set-Collection.ps1` (pause/resume, action only: no paths or other input) and `Invoke-TrayBenchmark.ps1` (the action and one validated request: name, notes, game process name, length, delay; or, to measure another recorded program afterwards, a session id and a program name that must be in that session's capture; the benchmark scripts come from the admin-only setup folder; sessions and their outcome are kept in the account's admin-only store under `%ProgramData%\wintelefluxana\users`, whoever approves the prompt, never written into a profile), through the normal UAC prompt after checking that only administrators can change them. No privileged helper runs in the background. See [tray](tray.md). |
| hwinfo-telegraf-plugin | child of Telegraf (LocalSystem) | Reads HWiNFO shared memory; no network access of its own. |
| PresentMon (`-FrameCapture`, optional) | Administrator, only during a benchmark (started by `Start-Benchmark.ps1`, elevated from the tray through UAC) | Records frame events (ETW), which needs administrator rights. Each session copies the installed copy (or Intel's signed `-PresentMonPath` copy) into its own admin-only folder, `%ProgramData%\wintelefluxana\captures\<session id>`, checks it there (Intel's signature, admin-only permissions, no links, supported version) and runs it from there; the capture CSV is written and read there too. `Stop-Benchmark.ps1` finds the program, the CSV and the capture's record (process id, start time, clock, game, how the session ended) from the session id alone (validated: never a path) and trusts only that record, never the session file. Before using that folder it checks it, its contents and every folder above it (administrators only, no links) and fails closed. PresentMon runs in a job that ends it when its watcher, which enforces the size and free-space limits, ends. It is ended by process id, start time and path together, never by an id alone. Session files that elevated scripts act on are in the account's admin-only store; their id, times, state and results are checked first, and nothing from them decides what runs elevated or which file is read elevated. |
| PresentMon for game readings (2.0 with LibreHardwareMonitor; `-PresentMon:$false` turns it off) | child of the collector (LocalSystem), with every privilege removed except `SeDebugPrivilege` and `SeChangeNotifyPrivilege` | Frame events need LocalSystem or an administrator, and without `SeDebugPrivilege` other accounts' programs have no name. The collector starts only the installed copy, after checking it each time (Intel's signature, administrators-only file and folders, no links), with a fixed command line. A job ends it with the collector, limits its memory and lets it start no other program. What it writes is read as untrusted text with fixed limits ([game readings](data-model.md#game-readings)). |
| Local InfluxDB / Grafana (`-Local`) | SYSTEM scheduled tasks, below-normal priority | Start at boot without a logged-on user. InfluxDB listens on 127.0.0.1 only, with authentication on (since 1.1.0; `-Upgrade` turns it on for older installs): Grafana's datasource uses a READ-only account, so a Grafana user or anonymous viewer cannot create, drop or delete anything; Grafana on 127.0.0.1 unless `-GrafanaLan` (then Private networks only). `-GrafanaAnonymous` lets whoever can reach Grafana view dashboards read-only (Viewer role) without signing in; the generated admin password is in an admin-only file. |

LocalSystem was kept rather than a virtual service account because the HWiNFO shared memory and
some performance counters are not reliably readable from a restricted account; this is a candidate
for future hardening (see the [roadmap](roadmap.md)).

## Credentials

- The InfluxDB password or token is only written to the **installed** `telegraf.conf` in `C:\ProgramData\wintelefluxana\telegraf`, which gets an ACL allowing **only SYSTEM and Administrators** at creation (no window where it is readable by others), and to backups in the same protected folder.
- Generated files in `output\` contain the placeholder `${INFLUX_PASSWORD}` / `${INFLUX_TOKEN}`, never the value.
- Values are escaped for TOML **and** for Telegraf's environment-variable expansion (a `$` becomes `$$`), tested through Telegraf's own parser.
- SecureStrings are converted only at the point of use and the unmanaged copy is zeroed (`ZeroFreeBSTR`).
- Error messages are scrubbed of the secret before printing; the install manifest refuses credential fields.
- URLs with embedded credentials (`http://user:pw@host`) are rejected.
- The installed InfluxDB password or token is used again only for what it was given for: the same address (scheme, host, port and path), InfluxDB version, and user or organization. A trailing slash, the default port and the case of the host name make no difference; `http` instead of `https`, and `localhost` instead of `127.0.0.1`, do. For anything else the installer asks for a new one, or stops with exit code 2 before anything is sent (`-ReuseInfluxCredential` allows it). The incident, benchmark, annotation and diagnostics scripts follow the same rule: pass `-Username`/`-Password` or `-Token` with another `-InfluxUrl`.
- Redirects: the installer and the scripts follow none from InfluxDB. That includes the diagnostics export's data download. Grafana's address is looked up without signing in, and only redirects to the same scheme, host and port, or from `http` to `https` on the same host, are followed; one that leads anywhere else stops with a message that names both addresses.
- The local Grafana admin password is written to `grafana.ini` (admin-only ACL) for the first start, then removed from it. With `-GrafanaAnonymous` and no password given, a generated one is kept in `grafana\admin-password.txt` (admin-only).
- A Grafana token given with `-GrafanaToken` (your own Grafana) is kept with the Grafana address it was given for, in `grafana-token.json` (admin-only), so upgrades and the tray's **Rescan hardware...** (`rescan-hardware.ps1`) can send this PC's dashboard. It is used only for that address, never read by the tray (which runs the installer or the rescan elevated), deleted by `-ForgetGrafanaToken` and by uninstalling. Give a service-account token with the Editor role: it can be revoked in Grafana and does nothing else. A user name and password (`-GrafanaCredential`) are never kept.
- **Grafana's datasource account limits what every Grafana user can do with InfluxDB**, not only what the panels show: any user who can query (an anonymous viewer too) can send their own InfluxQL through it. The `-Local` datasource therefore uses a READ-only InfluxDB account (generated, in `influxdb\credentials.json`, admin-only). For your own Grafana, connect the datasource with a read-only account as well (`setup-influxdb.ps1` offers one), never with Telegraf's write account or an admin.

## Network

- Plain `http://` to a non-local InfluxDB works but prints a warning: credentials and metrics cross the network unencrypted. Prefer `https://`.
- Private certificate authorities: `-CaCertificate ca.pem` (copied next to the config, used as `tls_ca`). Certificate validation is **never** disabled by these scripts.

## Downloads and supply chain

All third-party components are listed in [`dependencies.json`](../src/dependencies.json) with version,
URL, SHA-256 and license. Downloads fail closed:

| Component | Verification |
|---|---|
| Telegraf | SHA-256 of the zip **and** a valid InfluxData Authenticode signature on `telegraf.exe` |
| hwinfo-telegraf-plugin (only for installs on the 1.x plugin) | SHA-256 (the binary is unsigned) |
| Wtf.Collector (`-SensorSource`) | Built by this project, not downloaded, so not in `dependencies`; a release that has it lists it, and the libraries in it, in its SBOM; see [the 2.0 collector package](#the-20-collector-package) |
| wintelefluxana.exe | Built by this project, not downloaded; see [the 2.0 app package](#the-20-app-package) |
| PresentMon console app (`-FrameCapture`, optional; and for game readings with LibreHardwareMonitor) | SHA-256 **and** a valid Intel Corporation Authenticode signature. A copy already on the PC is accepted only with that signature and a supported version, and is copied into an admin-only folder before benchmarks run it elevated; the manifest records the version, SHA-256 and source of the installed copy |
| InfluxDB, Grafana (`-Local`) | SHA-256 of the download, which stays locked until it is unpacked, in a folder only administrators can change; then the SHA-256 of every installed file at each upgrade ([details](#the-local-influxdb-and-grafana)) |
| HWiNFO (optional, only after you agree or with `-InstallHWiNFO`) | Not a download of this project and not in `dependencies.json` or the SBOM: WinGet installs the official package `REALiX.HWiNFO` (`--exact --source winget --interactive`) and checks its installer against the hash in the package manifest. Before the installer starts an `HWiNFO64.exe`, it requires a valid Authenticode signature by REALiX. |
| PawnIO driver (2.0 on LibreHardwareMonitor; optional, only after you agree or with `-InstallPawnIO`) | Like HWiNFO: WinGet installs the package `namazso.PawnIO` (`--exact --source winget --interactive`) and checks its installer against the hash in the package manifest. Afterwards the installer checks that PawnIO's library carries a valid signature by `namazso.eu`, and warns if not. An existing PawnIO is never upgraded or replaced. |

HWiNFO is proprietary software by REALiX ([licensing](../README.md#hwinfo-licensing)). This
project never bundles or redistributes it, its installers or license keys; never reads or changes
its license files; never upgrades it; and never works around the free version's 12-hour
shared-memory limit. The uninstaller removes HWiNFO only when asked (`-RemoveHWiNFO`), and only
the copy the installer itself installed, while its uninstall entry, folder and version are unchanged
([uninstall](installation.md#uninstall)); HWiNFO's own uninstaller then opens. The only third-party settings it can change are the HWiNFO64.INI keys
listed in [installation](installation.md#hwinfo-setup-by-the-installer), after asking (backup first).

Updating a dependency is a reviewed change to `dependencies.json` ([process](development.md#updating-a-dependency)).
Every pinned component is checked weekly for published vulnerabilities, its download compared with
the pinned SHA-256 again, and the Go programs scanned for what is compiled into them
([security scanning](security-scanning.md)).

### The 2.0 collector package

The 2.0 collector (`install.ps1 -SensorSource -CollectorDir`, [installation](installation.md#the-collector))
is a folder: `Wtf.Collector.exe`, the files it needs and `collector-manifest.json`, which lists
every file with its size and SHA-256. The Telegraf service runs it as LocalSystem, and the elevated
installer and `rescan-hardware.ps1` run it once to scan the sensors: only from an administrators-only
folder, after these checks (the files are checked again right before it starts), with a time limit
and without the caller's `DOTNET_*` and profiler environment variables. The installer checks two
separate things:

- **Integrity** (the files are the ones the manifest lists): every entry is a relative path that
  stays inside the package (no drive, `:`, `..`, empty segment, device or short 8.3 name, no path
  listed twice ignoring case), at most 4096 entries, the program is `Wtf.Collector.exe` and is
  listed, every file has its recorded size and SHA-256, and the folder holds no other file and no
  link or junction.
- **Provenance** (who made it): a manifest inside the package proves nothing about who built it, so
  the evidence must come from outside it. A package is trusted when the SHA-256 of its
  `collector-manifest.json` is pinned in `dependencies.json` (`collector.pinned`, a reviewed change
  like any pin), or when `Wtf.Collector.exe` carries a valid Authenticode signature by the publisher
  configured there (`collector.signature.publisher`, matched exactly, case included, against the
  certificate's CN or O, and `collector.signature.publisherEku`, the ID of the project's own signing
  identity: names are not unique, so someone else with the same name is refused) and every other `.exe` and `.dll` in it carries a valid signature by that
  publisher or one of `collector.signature.otherPublishers`; `Wtf.Collector.dll`, the project's own
  code, only by the publisher itself, never by one of the others. A signed executable alone is not
  enough: it loads the package's other program files, which anyone writing a manifest could swap.
  **Signed mode requires a single-file build.** Authenticode covers program files only, and the
  .NET host also reads `*.runtimeconfig.json` and `*.deps.json` to decide what is loaded (the
  runtimeconfig's `configProperties` can name startup hooks: code outside the package, run as
  SYSTEM). Those files cannot be signed and the manifest that lists them is vouched for by nothing
  outside the package, so a package that lists any of them is never accepted as signed: the
  signing workflow publishes a single-file executable (`PublishSingleFile`: the signed program,
  license texts and `collector-manifest.json`). A normal multi-file publish needs a pin
  or `-AllowUntrustedCollector`. Otherwise the package installs only with
  `-AllowUntrustedCollector`, for development builds: the installer warns, and the manifest records
  the opt-in and the collector's trust (`untrusted`). A pinned entry in `dependencies.json` whose
  `manifestSha256` is not 64 hexadecimal digits pins nothing: the installer warns, naming the
  entry, and ignores it.

Nothing is pinned: the package in a release is signed by the configured publisher. Every other
one, CI's `wtf-collector` artifact included, is a development build that needs
`-AllowUntrustedCollector`. The signed executable contains third-party libraries (LibreHardwareMonitorLib
and others) unmodified; `THIRD-PARTY-NOTICES.txt` in the package names them, their licenses and sources. The same file covers
everything else the project ships or downloads, and is in the release ZIP, the Windows Installer package and the installed setup folder.

The checks run on the bytes that are installed: the package is copied from the folder you name,
one listed file at a time (never a wildcard copy, never more than the recorded size), into a new
administrators-only folder with an unpredictable name in the install root, and checked there; that
folder is then moved (renamed) into `<install folder>\collector` and checked once more. A package
that fails any check stops the install before the service or any installed file is touched; only
the staging folder is deleted (and staging folders an unfinished install left, which the message
then mentions; one that cannot be deleted is left with a warning). A copy that fails for a file
system reason (disk full, a locked file) is reported as that, not as a refused package. An upgrade
that keeps the installed collector checks it again and requires the SHA-256 of its manifest to match
the one the install manifest recorded.

Replacing the collector is part of the install transaction: the previous folder is moved aside to
`collector.previous` and deleted only after the commit; a rollback puts it back (and reports it, as
an incomplete rollback, when the previous folder is no longer there or cannot be moved back),
removes a collector the failed run added, and leaves a reused one alone. After an interrupted run, the next
run decides from the folders' contents and the committed install manifest: it puts a working
`collector.previous` back, deletes it only when the collector in place is the recorded one, and
otherwise deletes nothing and says what to do. Only `<install folder>\collector`,
`collector.previous` and staging folders named `collector.staging-<random>` in the install root
are ever moved or deleted, and never through a link or junction.

### The 2.0 app package

The 2.0 app (`install.ps1 -AppDir`, or `app\` of the setup folder; [installation](installation.md#the-app))
is a folder too: `wintelefluxana.exe`, the license texts and `app-manifest.json`. The installer applies
the collector's rules to it with the same code: integrity, provenance, the copy into an administrators-only
staging folder that is checked again, and the move with `app.previous` and rollback. The differences:

- Its pins are in `app.pinned` of `dependencies.json`. The accepted signature is the collector's
  (`collector.signature`), so there is one publisher and one signing identity to review.
  The project's own files (`wintelefluxana.*` and `Wtf.*`) count only when the publisher itself signed them.
- The switch for development builds is `-AllowUntrustedApp`. One switch never allows the other package.
- It is installed to `C:\Program Files\wintelefluxana\app`. Users may read and start it; only administrators can
  change it. The tray runs as the signed-in user and not elevated. The setup and settings windows ask Windows for
  administrator rights themselves.
- The installer ends the tray it replaces, found by the full path of its program file. It never ends a setup
  or settings window; only the uninstaller does.
- It starts with Windows from the `Run` key of the PC (`HKEY_LOCAL_MACHINE`, changeable only by administrators), so with each
  user's own rights, and ends at once for an account the tray is not for. The installer never replaces or removes a
  startup item or a Start menu entry of that name that starts another program.
- After an install, the installer runs as administrator and the tray must not. It starts the tray through a scheduled task
  that runs as the signed-in person, not elevated, whichever account runs the installer. The task's name is
  `wintelefluxana-tray-start-` and eight random characters. It is removed at once; it cannot run by itself (its time is in the past),
  and if the installer is killed in between, Windows deletes it within minutes.
- An upgrade or repair checks the installed app again. If it no longer matches the SHA-256 the install manifest
  recorded, and no package replaces it, the PowerShell tray is installed instead, with its scheduled task and a warning.
- The tray's **Settings** can start the settings window from `app\` of the installed setup folder. That copy is made from the installed app
  that was checked, never from the folder the installer ran in.
- The app ignores .NET startup hooks (`DOTNET_STARTUP_HOOKS`). Any program of the user can set that variable, and it
  would load other code into the setup window, which runs as administrator. Each build is tested for it.

**The passwords and tokens of the setup and settings windows.** The window starts `scripts\Invoke-Setup.ps1` of its setup folder with Windows
PowerShell, by its full path, and hands it what you typed as follows:

- Only through the script's standard input, in one message. Never on a command line, in an environment variable or in a
  file. The buffers of that message are cleared on both sides. The text in the window's fields and the program's memory cannot
  be cleared reliably, so a program that can read the memory of an administrator's process could read it there.
- Windows is asked for administrator rights before anything secret is typed: after setup's first page, and when the settings
  window opens. The window that takes over gets the setup folder and the chosen action, never an answer.
- The script turns each into a secure string at once, takes only the names it knows, and refuses one among the ordinary
  parameters or in an address. What it refuses is never repeated.
- Every line the installer and its programs write passes the script, which replaces the passwords and tokens in it.
  So they are not in the window's log or in **Copy the log**.
- The summary says only whether one was given. The window forgets them after a successful install and when it closes. After
  a failed one it keeps them until then, for another try.
- A check of your InfluxDB sends no credential. A check of your Grafana sends its token or password to the address you
  entered, as the install would.
- The settings window is told that a Grafana token is saved, never the token. With an empty field, the script checks with the
  saved one, and only at the address it was saved for. Another InfluxDB server never gets the saved password: the window sends
  what you typed, or an empty one.

**Unsigned programs.** The setup and settings windows ask before they install an app or collector that is neither pinned nor signed. They
cannot vouch for themselves: someone who can change the setup folder can change the windows too. Start setup only from a folder you
trust.

The package's shortcut and button for setup start `app\wintelefluxana.exe` of the package's own folder, which
Windows Installer writes and only administrators can change.

### Checking where a release came from

From 1.3.0, each release's ZIP, `get.ps1` and SBOM carry a signed **build provenance attestation**:
a statement, signed through GitHub (Sigstore), that these exact bytes were built by this
repository's release workflow from a given commit. From 1.14.0 on the Windows Installer package has one
too. Before a release is published, the workflow also rebuilds the ZIP and checks that it is
byte-identical to the one CI tested (from 2.0.0 on, both without the signed app and collector, which the
published ZIP adds). With the [GitHub CLI](https://cli.github.com/):

```powershell
gh attestation verify .\wintelefluxana.zip --repo Berman510/wintelefluxana   # or the versioned ZIP you downloaded
gh attestation verify .\get.ps1 --repo Berman510/wintelefluxana
```

A file changed after the build, or built anywhere else, fails this check. It still means trusting
this repository (anyone who can change its workflow can build a release), but not the download path.

### The one-line installer (`irm .../get.ps1 | iex`)

`get.ps1` is a release asset built with the ZIP. It holds that release's version and the ZIP's
SHA-256, downloads exactly that ZIP, and refuses it if the hash differs. It hashes and extracts the
ZIP from one open handle that nothing can write to meanwhile, so the extracted bytes are the checked
ones, and refuses entries that would land outside the extraction folder. It extracts to
`C:\Program Files\wintelefluxana\setup`. Before anything runs as administrator:

- no folder on the way may be a link or junction;
- the folder above `setup` must be owned by and changeable only by SYSTEM, Administrators or
  TrustedInstaller (not by your own account, which your processes that are not elevated share), and
  the folders above it must not let anyone else replace what is below;
- the extracted files are owned by Administrators and checked the same way, one by one.

An earlier copy is replaced only if it is one of ours with no links in it; it is moved aside, not
deleted, until the new one is in place, and put back if that fails. Nothing is downloaded when a
newer version is installed. `install.ps1` runs in Windows
PowerShell started by its full path in the Windows folder, not whatever `powershell.exe` comes
first on PATH. Without options, a release that has the 2.0 app opens its setup window instead, from the same checked folder.
With `-DownloadOnly` it only extracts (to any folder you can write), runs nothing and
skips the administrator-only checks.

What it does not add: the hash protects against a damaged or swapped download, but both files come
from the same GitHub release. **`irm ... | iex` does not verify the build attestation**: it runs
`get.ps1` straight from the download. So, as with the manual steps, you are trusting this
repository's releases and GitHub's delivery. To check first, download `get.ps1` and the ZIP, run
`gh attestation verify` on both ([above](#checking-where-a-release-came-from)), then run the
downloaded `get.ps1` or install from the ZIP by hand. Or download
[get.ps1](https://github.com/Berman510/wintelefluxana/releases/latest/download/get.ps1) and read it.
It does nothing else. Or use the manual steps in the README.
`-TelegrafVersion` with an unpinned version requires `-AllowUnpinnedTelegraf` and still requires
the signature.

## Updates from the tray

**Update** in the tray's [update window](tray.md#updates) starts the installed `wintelefluxana.exe update --version <version>` as
administrator, through the UAC prompt, after the tray checked that only administrators can change the installed app. The tray itself stays without those
rights. The version is all it passes on:

- **What it accepts:** a version of the form MAJOR.MINOR.PATCH that is newer than the installed one, which it reads itself. Its own folder
  and the settings it reads must be changeable by administrators only, without links.
- **Where from:** it makes the address itself, for a release of this repository. Only `https`, only `github.com` and GitHub's two download hosts, also
  after a redirect, with a size limit and time limits.
- **Where to:** a new folder in the install folder, made with permissions for SYSTEM and Administrators only, checked with everything above
  it. Never a temporary folder of a user. It is deleted before setup starts, and after a failure.
- **What it installs:** the package must match the release's `.sha256`. That shows a complete download, not where it comes from. So the
  package must also have a valid Authenticode signature by the publisher and signing identity in `collector.signature`
  of `dependencies.json`, the rule the installer has for the collector and the app. The copy of it inside the signed program counts. The certificate must lead to a
  root the PC trusts, not only the account, and must not be revoked; when Windows cannot find that out, for example
  offline, the update goes on. Last, the package must say that it is wintelefluxana, in the version that was asked for.
- **How:** `msiexec.exe` of Windows itself, without a window and without a restart. Then the setup window of the new package takes over from its administrators-only
  folder, which is checked first. Both are started as exactly that file, not through the Windows shell, which follows what the account
  registered. They get Windows' own folders and search path, a temporary folder in which others cannot change their files, and none of the account's variables that make .NET or
  PowerShell load code.

A check that fails stops the update before anything is installed, and the window says why.

## Files and folders

| Path | Contents | Access |
|---|---|---|
| `C:\Program Files\wintelefluxana` | the folders below | Users read; SYSTEM + Administrators change |
| `C:\ProgramData\wintelefluxana` | the data folder | SYSTEM + Administrators only, set by every install; folders and files below it that say otherwise can also be read |
| `C:\Program Files\wintelefluxana\setup` | the installer and its scripts, which the tray runs elevated (only files of a release, no secrets) | Users read; SYSTEM + Administrators change (checked). A file someone added to it stays unreadable to users when an upgrade repairs the folder's permissions |
| `C:\Program Files\wintelefluxana\telegraf` | telegraf.exe, plugin, the PowerShell helpers the service runs | SYSTEM + Administrators only (checked before use) |
| `C:\ProgramData\wintelefluxana\telegraf` | config with credentials, logs, backups, disk buffer; in 2.0 also which sensors and panels are off (`sensor-choices.json`) and the list to choose from (`dashboard-catalog.json`) | SYSTEM + Administrators only |
| `C:\ProgramData\wintelefluxana\install-manifest.json` | what was installed (no secrets) | SYSTEM + Administrators only |
| `C:\Program Files\wintelefluxana\influxdb`, `grafana` (`-Local`) | the programs, and the list of their files (`wintelefluxana-files.txt`) | SYSTEM + Administrators only (checked before each start by the installer) |
| `C:\ProgramData\wintelefluxana\influxdb`, `grafana` | local stack data | SYSTEM + Administrators only (checked before anything in it is used) |
| `C:\ProgramData\wintelefluxana\grafana-token.json` | the Grafana token given with `-GrafanaToken`, and its Grafana address (remote installs) | SYSTEM + Administrators only |
| `C:\Program Files\wintelefluxana\tray` (`-Tray`) | the tray's scripts and `tray.json` (version, dashboard links, sensor source, the kinds of readings missing, and in 2.0 whose tray it is, as an account's SID; no secrets) | Users read; SYSTEM + Administrators change (checked) |
| `C:\ProgramData\wintelefluxana\status` (`-Tray`) | Telegraf's own counters for the tray: allow-listed fields and plugin names only, at most 2 x 256 KB | Users read; SYSTEM + Administrators change (checked) |
| `%LOCALAPPDATA%\wintelefluxana\tray-state.json` | when the tray last checked for updates, and the answer; the last benchmark form values | the user's |
| `C:\ProgramData\wintelefluxana\diagnostics` | diagnostics exports while they are made (`work\`, deleted by the next export if one was interrupted), the newest 10 finished ZIPs (`exports\`), the tray's outcome records (`tray\`) | SYSTEM + Administrators only (checked before each export, links refused); the tray's account may read its own ZIP and outcome |
| `C:\ProgramData\wintelefluxana\diagnostics\update` | Windows Installer's log of the last update made from the tray (`msi.log`) | SYSTEM + Administrators only (checked before each update) |
| `C:\Program Files\wintelefluxana\app.staging-<random>` | the downloaded package, during an update made from the tray; one that an interruption left is removed by the next install, upgrade or uninstall | SYSTEM + Administrators only |
| `C:\ProgramData\wintelefluxana\incidents` | incident reports of an installed copy (they name events, programs and serial numbers) | SYSTEM + Administrators only |
| `%LOCALAPPDATA%\wintelefluxana\exports\` | the tray's copies of diagnostics exports (checked against the export's SHA-256) | the user's (written by the tray, not elevated) |
| `C:\ProgramData\wintelefluxana\users\<SID>` | the sessions of an account's elevated benchmarks (`benchmarks\`), and the outcome of its last tray benchmark action (`tray-benchmark.json`) | SYSTEM + Administrators only (checked with everything in it before each use, links refused); that account may read it |
| `%LOCALAPPDATA%\wintelefluxana\benchmarks` | benchmark sessions started without administrator rights, or before 2.0.1 | the user's; elevated scripts only list them, and take one over only when asked (`Stop-Benchmark.ps1 -ImportFromProfile`), after checking it |
| `output\` (next to the scripts) | copies of the generated files, no secrets | the user's; in the setup folder, Users read and SYSTEM + Administrators change |

An install and a rescan make the hardware profile, `telegraf.conf` and the dashboards in a new folder
in the install folder that only administrators can change, and delete it at the end. What the
service runs and what is sent to Grafana comes from there, and the credentials are put into the config after that. The output
folder gets copies, and nothing is taken from it.

`install.ps1`, `uninstall.ps1` and `rescan-hardware.ps1` read the install manifest and the record of kept
parts once, and check them before they use anything in them: the permissions of the file and the folders above it, and that
the folders, service, tasks and firewall rules in it are ones an install creates. While
it is checked and read, the file cannot be changed or replaced.
`-GenerateOnly`, `-Validate` and `-WhatIf` warn about the permissions instead. They change no permissions and move or delete
nothing of an install.

"Administrators" above means the Windows identities SYSTEM, the Administrators group and
TrustedInstaller, never a single account, also one that is a member of Administrators: its programs that
are not elevated share it. So a file or folder that an account owns or can change counts as changeable by
non-administrators. When the install manifest, the record of kept parts or their folder is like that,
nothing is used and nothing is changed (`install.ps1` exit code 6, `uninstall.ps1` exit code 1); an
install from before 1.1.1 can be in that state. A data folder without a manifest that others can change
is made anew when it is empty, and otherwise refused (exit code 4). Files in its `telegraf` folder that
belong to an account get the administrators-only permissions on the next install or upgrade.

The tray is not elevated, and checks its own folder and the setup folder before it starts anything
elevated from them. It must be able to read them to do that, so both, and the folder above, are
readable by users. If a user could change one, the tray would refuse it.

### The local InfluxDB and Grafana

With `-Local`, both run as SYSTEM, so the installer makes sure that nobody else can change what they
run or read:

- **Installing:** the downloads are unpacked in a new folder next to the program folders, which only
  administrators can change, and that folder is then renamed into place. Nothing goes through `%TEMP%`.
- **Upgrading:** each program folder has a list of its files with their SHA-256, written when it was
  installed. A program is kept only if it is the pinned version, every file is as in the list, no
  file was added, and only administrators can change it. Otherwise it is installed again. This shows
  that the files are still the ones the installer unpacked. It does not protect against another
  administrator, who could change the list too.
- Programs installed by 2.0.0 or earlier have no such list, so the next upgrade downloads them once more.
- **Data:** before an install or upgrade reads, stops or changes anything, everything in the two data
  folders must belong to Administrators or SYSTEM, and only they may read or change it. Links and
  files with a second name (hard links) are not allowed. If anything is not right, the installer
  stops, names it and changes nothing. It repairs nothing, because new permissions would not show
  what was changed before ([how to go on](troubleshooting.md#the-data-of-the-local-influxdb-and-grafana-is-refused)).
- **Starting:** programs and data are checked again right before each of the two is started, also in
  a rollback. What does not pass is not started, and its task is disabled.
- **Accounts:** InfluxDB's accounts (`influxdb\credentials.json`) are used only if they have the names
  and the kind of passwords that the installer makes.
- **Tasks:** a scheduled task with one of our names is stopped, replaced or removed only if it runs
  our program as SYSTEM. Otherwise the installer stops before it changes anything.

### An installer that Windows Installer owns

Releases from 1.14.0 on have a signed [Windows Installer package](installation.md#with-the-windows-installer-package).
A package owns only its own folder and the registry key `HKLM\SOFTWARE\wintelefluxana\Package`
(`InstallFolder`, `Version`, `ProductCode`). `install.ps1` accepts the folder it runs from as the
package only if that key names it, the version matches, no part of the path is a link, and only
SYSTEM, Administrators and TrustedInstaller own or can change it and everything in it (your own
account does not count, as above). Otherwise it stops with exit code 6. From a package:

- the tray runs the package's folder, and the setup folder is removed once the install succeeded
  (put back when it fails);
- nothing is written to or deleted from the package's folder;
- generated files go to `C:\ProgramData\wintelefluxana\output`, which only administrators can
  change. Users can read `dashboard.json`, `overview.json`, `case-display.json` and, after an upgrade
  from 1.x, `dashboard-1.x.json` there, because importing one by hand is an upload from a browser that is not elevated. `telegraf.conf` (InfluxDB
  address and user name) and `hardware-profile.json` are for administrators only;
- a ZIP or `get.ps1` install on that PC is refused before anything is downloaded or changed.

Before the service is started, every file and folder in both `telegraf` folders is checked: owner
and permissions must leave changes to administrators only, and links are refused, because the
service runs as SYSTEM and anything it runs or reads (`telegraf.conf` can start programs) must not
be changeable by a user. A problem there stops the install and rolls it back. The folders above them
(`C:\Program Files`, `C:\ProgramData`, the drive root) are checked for rights that would let a
user delete or replace what is below; creating new files there, as `C:\ProgramData` allows, is
harmless. The installer stops when it
finds one there, before it creates or changes anything (exit code 4).

Deletions (uninstall, rollback, cleanup) only touch paths recorded in the manifest and pass a
safety check first (no drive roots, system or profile folders or their parents, UNC paths or
wildcards, and the path must lie inside the recorded root).

## Privacy

Telemetry stays in your InfluxDB. It includes the computer name (`host` tag), hardware model
names, drive serial numbers (in HWiNFO sensor names), the GPU serial and UUID (nvidia-smi) and
Windows event messages, which can contain user and file names. Use `-Redact` on the profile scripts
and incident reports before sharing them.
