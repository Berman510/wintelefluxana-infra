# Troubleshooting

[Back to the README](../README.md)

Start with the dashboard's **Collector & pipeline health** row: it says which part of the pipeline
stopped. The Telegraf log is `C:\ProgramData\wintelefluxana\telegraf\logs\telegraf.log`.

| Symptom | Fix |
|---|---|
| LibreHardwareMonitor: no CPU, motherboard, fan or memory module sensors | These need the PawnIO driver. **Not measured** in the [tray](tray.md#what-it-shows) menu says whether it is there. Tick it on the **Sensors** tab of the [settings window](installation.md#the-settings-window), or run `.\install.ps1 -Upgrade -InstallPawnIO`; if you installed it yourself, run **Rescan hardware...**. Other missing sensors: HWiNFO exposes more ([compared](installation.md#the-collector)). |
| After the upgrade to 2.0 the dashboard gets no new readings | That is the 1.x dashboard, kept as history. Open the one whose title ends in " 2.0" (the tray's **Open dashboard**). With your own Grafana it may still have to be [imported](installation.md#4-import-the-dashboard). |
| After `-Upgrade` the PC is still on the 1.x plugin | That was chosen before (`-SensorSource ''` or a 1.x hardware profile) and is kept. To change it: `.\install.ps1 -Upgrade -SensorSource hwinfo` or `lhm` ([why](installation.md#upgrade-repair-and-rollback)). |
| Setup: `Close the other setup window first` | Another setup or settings window runs from the files to be replaced. Close it and press **Try again**. Nothing was changed. |
| A sensor or a panel is missing | It may be turned off or hidden: settings window, **Sensors** and **Dashboard** tabs. |
| The tray does not start with Windows | Settings window > General > **Start with Windows**, or Windows Settings > Apps > Startup. Turned off there, it stays off through upgrades. |
| Is HWiNFO set up? | `.\scripts\Get-HwinfoStatus.ps1` shows the state (read-only): `missing`, `not-running`, `waiting-for-login`, `shm-disabled`, `shm-possibly-expired`, `shm-stale`, `shm-unavailable` or `healthy`, with what to do. |
| Installer: `HWiNFO's Auto Start would not bring it back after a reboot` | The message names the problem. *Disabled* or *not the installed HWiNFO*: in HWiNFO's settings turn **Auto Start** off, then on again (HWiNFO re-registers its task). *Time limit*: in Task Scheduler, open the HWiNFO task > Settings and clear "Stop the task if it runs longer than". *Another user*: turn Auto Start on from the account that plays on this PC. |
| Installer: `This installer runs as X, but Y is signed in at the screen` | You elevated with a different administrator account. Sign in as the gaming user and run the installer from that account's elevated PowerShell (or start HWiNFO yourself as that user and run the installer again). |
| Installer: `HWiNFO64 was not found` | Let the installer install it (WinGet), choose LibreHardwareMonitor as the source (`-SensorSource lhm`), or pass `-HWiNFOPath` for a portable copy. Without a console, add `-InstallHWiNFO`. |
| Installer: `WinGet (App Installer) is not available` | Install HWiNFO from https://www.hwinfo.com/download/ (or install App Installer from the Microsoft Store), then run the installer again. |
| Installer: `WinGet could not find the package REALiX.HWiNFO` | `winget source update`, then try again; or install from the download page. |
| Installer: `WinGet exited with code 0x...` | The install was cancelled in HWiNFO's installer, or failed. Nothing else changed. Run the installer again, or install HWiNFO yourself. |
| Installer: `installed ... but not running` and nothing happens without a console | Start HWiNFO yourself, or pass `-ConfigureHWiNFO` to let the installer start it. |
| Installer: `runs in another session than the console user` | HWiNFO is started only in the session of the user at the screen. Run the installer there, or start HWiNFO yourself. |
| Installer: `not signed by REALiX` | The HWiNFO64.exe found has no valid REALiX signature, so it is not started. Get HWiNFO from the official site. |
| Installer: `Shared Memory Support is on, but it is not publishing readings` | The free version of HWiNFO stops shared memory after 12 hours (HWiNFO Pro has no limit); or the sensors window was closed. wintelefluxana does not restart HWiNFO or re-enable it for you. |
| HWiNFO settings changed by the installer | Listed in its output and in the manifest (`hwinfoChanges`); the previous INI is next to it as `HWiNFO64.INI.wintelefluxana-<date>-<time>.bak`. Close HWiNFO and copy it back to undo. |
| `The local InfluxDB needs signing in` (incident report, benchmark, annotation) | Since 1.1.0 the `-Local` InfluxDB has authentication on. Run the script from an elevated PowerShell: it then uses the installed Telegraf account. |
| HWiNFO data stops after about 12 hours (Telegraf and Windows data continue) | Expected with HWiNFO Free: shared memory is published for up to 12 hours per session. Fine for troubleshooting sessions; Pro for always-on collection ([Free or Pro](installation.md#hwinfo-free-or-pro-two-ways-to-use-wintelefluxana)). |
| Installer: `HWiNFO64 is not running` / `shared memory not found` | Start HWiNFO in sensors mode with **Shared Memory Support** on. Shared memory only exists while the sensors window runs (it can be minimized). |
| HWiNFO data stops after closing HWiNFO's window | By default the sensors window's **X** quits HWiNFO, and collection stops until it starts again (at the next logon with Auto Start). Turn on HWiNFO Settings > **Minimize Sensors instead of closing**, and X then hides it to the tray. The installer offers this setting (`MinimalizeSensorsClose=1`) when it configures HWiNFO; `Get-HwinfoStatus.ps1` shows "closing the window: keeps it running / quits HWiNFO". |
| Installer: `HWiNFO's shared memory was last updated N s ago` | HWiNFO is running but not polling (sensors window closed, hung, or the free version's 12-hour shared-memory limit). Open the sensors window or restart HWiNFO. |
| Exit code 2 and "no interactive console: pass -X" | You ran it from a script or remote session; pass that flag. |
| Exit code 3, `401` / `403` / `404` | Wrong password or token / not allowed to write there / database, bucket or 2.x organization doesn't exist. See [setup-influxdb.ps1](installation.md#2-create-the-database-and-credentials-optional). |
| Exit code 7, or `get.ps1` says a newer version is installed | You ran an older release than the one installed. Nothing was changed. Get the latest release, or see [going back to an older version](installation.md#going-back-to-an-older-version). |
| Installer: `Grafana at ... was not used: its certificate expired` | Nothing was sent, and your data is still recorded. Renew the certificate. If it was renewed already, restart what serves it: Home Assistant add-ons such as Grafana load it only when they start. Then run `.\install.ps1 -Upgrade` (or the one-line installer) again to send the dashboard; the saved token is kept. |
| The **Gaming** panels are empty while you play, and everything else has data | HWiNFO may record the game under another program's name ([tray](tray.md#what-it-shows)). Restart HWiNFO. |
| The tray refuses **Settings**, **Rescan hardware** or a benchmark: the setup folder `does not exist`, or `Attempted to perform an unauthorized operation` | Installs made from the ZIP or a checkout by 1.13.1 or earlier could leave the folders in `C:\Program Files\wintelefluxana` unreadable to your account, so the tray could not check them. An upgrade repairs the permissions. |
| Exit code 6 | Another service or an older install is in the way; the message explains the choice (`-MigrateLegacy`, `-KeepLegacy`, `-Force`). Nothing was changed. |
| Exit code 10 | Installed, but delivery could not be confirmed (often: the write user cannot read). Check the dashboard's Pipeline status, or re-run with `-ReadUsername`/`-ReadToken`. |
| Installer: `someone other than an administrator could have changed their data` | The installer refuses the data of the local InfluxDB and Grafana, and changed nothing. See [how to go on](#the-data-of-the-local-influxdb-and-grafana-is-refused). |
| Exit code 4 / 5 | The install failed and was rolled back (4), or the rollback was incomplete (5; the message names the backup folder). |
| Installer or uninstaller: `... can be changed by non-administrators` (or `non-administrators could change it`) | The named file or folder is owned by, or can be changed by, a user account (an administrator's own account counts too). Set its owner to the Administrators group and remove other accounts' right to change it, or move it away, then run again ([files and folders](security.md#files-and-folders)). |
| `The installed InfluxDB password ... not sent` (or `token`) | It is used only for the server, version and user or organization it was given for. Give the one for this server, or add `-ReuseInfluxCredential` to `install.ps1` ([credentials](security.md#credentials)). |
| `InfluxDB's address ... leads to another one` or `Grafana's address ... leads to another one` | The redirect is not followed. Give the address the server itself answers at (Grafana's message names it). |
| Pipeline status: HWiNFO stale, Telegraf OK | HWiNFO closed, hung, or shared memory expired. |
| Pipeline status: everything stale | The PC is off/asleep, the service stopped (`Get-Service wintelefluxana-telegraf`), or InfluxDB/network is down (check the log for output errors). |
| "Dropped / failed writes" not zero | An outage outlasted the buffer. See [durability](operations.md#durability-and-buffering). |
| "not collected" in collector panels | That PC runs a collector from before self-monitoring: `.\install.ps1 -Upgrade`. |
| Benchmarks, notes or configuration markers are missing, while the sensor graphs have data | Up to 2.1.1 they were stored under the Windows machine name, which differs from the `host` tag when the PC's name has lowercase letters or more than 15 characters. 2.1.2 writes the right one; for earlier benchmarks see [benchmarks](benchmarks.md#interrupted-sessions). Earlier notes and markers stay under the old name. |
| Dashboard empty | Pick the right **InfluxDB** datasource and **Host**. The datasource must use **InfluxQL**, not Flux or SQL. On 2.x, InfluxQL needs the database-to-bucket mapping (`setup-influxdb.ps1` creates it). |
| A panel is missing | No profile used for the dashboard had that reading. Check `Get-HwinfoReadings`, or regenerate with `-NoPrune`. |
| New sensors don't show up after changing HWiNFO settings | **Rescan hardware...** in the tray builds the dashboard again. With the 1.x plugin, first `Restart-Service wintelefluxana-telegraf`: it reads the sensor list when it starts. |
| `E! [inputs.execd] stderr: "... No config found. Loading default config for plugin hwinfo"` | Harmless; the 1.x plugin prints it on every start. |
| FPS panels show a desktop app | Add it to `PresentMon.Exclude` in the profile and regenerate. |
| FPS lines are gappy | The game was not drawing frames (loading, minimized, paused). Gaps under 15 s are bridged. |
| See what Telegraf collects | As Administrator: `& 'C:\Program Files\wintelefluxana\telegraf\telegraf.exe' --config 'C:\ProgramData\wintelefluxana\telegraf\telegraf.conf' --test` |

## The data of the local InfluxDB and Grafana is refused

Both run as SYSTEM, so the installer uses their data only if nobody but administrators could have
changed it. The message names the first file or folder that is not right. Installs made by 2.0.0 or
earlier can have files that belong to the account that installed them, for example without UAC.

**If you know that the files are yours**, hand the folders that the message names to Administrators.
Run its commands in an elevated window (here for `influxdb`), then run the installer again. Your history stays:

```
icacls "C:\ProgramData\wintelefluxana\influxdb" /setowner *S-1-5-32-544 /T /C
icacls "C:\ProgramData\wintelefluxana\influxdb" /reset /T /C
icacls "C:\ProgramData\wintelefluxana\influxdb" /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F"
```

**If you do not know**, or other people use this PC, move the folders away and run the installer again.
It starts with empty ones.

**If the message names `C:\ProgramData\wintelefluxana` itself**, everything in it is in doubt, also files that
look right by now. Move the whole folder away and run the installer again.

**If the message names a link or a file with a second name**, do not use these commands. They would
also change files outside the folder. Move the folder away, or delete the link first.

When asking for help, attach a redacted profile (`Get-HardwareProfile.ps1 -Redact`) and the
relevant part of `telegraf.log`, never the installed `telegraf.conf` (it contains the credential).
