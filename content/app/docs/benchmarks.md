# Benchmark sessions

A benchmark session is a named, timed run with its results stored. "Did the new driver help?"
or "did the undervolt cost performance?" then becomes a comparison of two sessions instead of a
guess. Use a game's built-in benchmark or a fixed route.

Either sensor source will do. This works well with HWiNFO Free: a before/after comparison fits easily in one HWiNFO session
(up to 12 hours). Start HWiNFO before the first run; see
[HWiNFO Free or Pro](installation.md#hwinfo-free-or-pro-two-ways-to-use-wintelefluxana).

## Running one

```powershell
# 70 s session, sampled FPS (no extra tools)
.\scripts\Start-Benchmark.ps1 -Name 'Cyberpunk built-in, RT Overdrive' -Game Cyberpunk2077 -DurationSeconds 70 -DelaySeconds 10

# Open-ended: start, play, then stop
.\scripts\Start-Benchmark.ps1 -Name 'Starfield New Atlantis walk' -Notes 'driver 596.02'
.\scripts\Stop-Benchmark.ps1
```

- `-DelaySeconds` gives you time to switch to the game before the timer starts.
- `-Game` is optional: without it the game is [detected](#which-program-is-measured), also one that opens later.
- `-Notes` records what is being tested, for example a driver version or a setting.
- `-NoInflux` keeps the session on this PC only.

Or from the [tray icon](tray.md#benchmarks): **Start benchmark...** (name, game, length, delay,
notes) and **Stop benchmark**. The tray and the scripts share the same sessions.

### 3DMark and other tests that open their own program

In 3DMark and similar tools, the program that draws the test starts only when the test begins, full screen: nobody can
pick it beforehand. With [frame capture](#setting-up-frame-capture) set up there is nothing to pick:

1. Choose **Start benchmark...** in the tray and leave **Game** at **Detect automatically**. Set **Length** to 0, or to
   more than the test takes with its loading screens.
2. Start the test, and leave the PC alone until it is over.
3. Choose **Stop benchmark** (with a length it stops by itself).

Every program's frames were recorded, so the test is measured although it opened later, and the temperatures, power
and load are those of the time it was drawing, not of the menus before and after it. Picking the launcher
(3DMark itself) in step 1 does no harm: it hardly draws while the test runs, so the test is measured, and
the notes say so. When more than one program drew frames, the tray then asks which one was the game, with the likely
one chosen already.

![The question after a benchmark, Which one was the game: the programs that drew frames, each with its number of frames, how long it drew and its average FPS](images/benchmark-which-game.png)

When one program runs several tests in a row, they are one result, from the first test's first frame to the last one's last frame:
for a result per test, run them one at a time. Without frame capture the test's FPS are sampled, and the
averages cover the whole session.

Each session stores:

- its results;
- a snapshot of the PC's configuration (driver, BIOS, power limit, memory speed and so on, as in
  [change tracking](annotations.md));
- its start and end times.

**Where sessions are kept** depends on how they were started, one folder with a `session.json` each:

| Started | Kept in | Who can change it |
|---|---|---|
| from the [tray](tray.md#benchmarks), or from an elevated PowerShell | `%ProgramData%\wintelefluxana\users\<SID>\benchmarks` (`<SID>`: the tray's account, or the one that runs the script) | administrators only; that account can read it |
| from a PowerShell without administrator rights (sampled values only) | `%LOCALAPPDATA%\wintelefluxana\benchmarks` | you |

Everything in that folder is checked before each use. A message that the benchmark store cannot be used
means somebody other than an administrator owns or could change something in it (2.0.0 could leave such files
when another administrator approved the prompt). Move the account's folder under `users` away as an administrator, and the
next benchmark makes a new one. The results already in InfluxDB stay.

Up to 2.0.0 all sessions of an administrator's account were kept in the profile. They stay there, and the tray,
`Get-Benchmark.ps1` and `Compare-Benchmark.ps1` list, compare and export the sessions of both places. What runs with administrator
rights does not change or send a session from the profile, because any program of your account could have written it.
See [sessions from an earlier version](#interrupted-sessions) to take one over. Sessions are also
written to InfluxDB (`wtf_benchmark`), and the session as one span (`wtf_benchmark_span`), drawn as
a purple region on the dashboard from start to end.

![Benchmark sessions table: a 10-minute session named Benchmark with 136 FPS sampled average and 99.7 sampled 1% low, no frame capture, GPU max 75 degrees and 374 W average; and a 2-minute Span test](images/benchmark-sessions.png)

The dashboard's **Benchmark sessions** table. Without frame capture the exact columns read
`no capture`; the sampled ones come from the PC's sensors. **Start** reads `not recorded` for runs saved
before 1.7.2 (the 2-minute run above, empty in this 1.12.1 picture): they stored only the end and
the duration. `Stop-Benchmark.ps1 -Id <session> -Resync` sends a run's stored result again, with
its start, if the session is still in the benchmark folder.

![Gaming row from 17:15 to 18:45 with two purple regions, a short test around 17:30 and the 10-minute session from 18:24 to 18:34, over the FPS, frame time and CPU-bound vs GPU-bound graphs](images/benchmark-regions.png)

The same sessions as purple regions on the Gaming row.

## Exact or sampled FPS

| | Sampled (every run) | Exact (frame capture) |
|---|---|---|
| Source | HWiNFO's PresentMon sensor, or with LibreHardwareMonitor the PresentMon the collector runs; one value per collection interval (1.x: per second) | Intel PresentMon capture of every frame |
| Extra tools | none | Intel's [PresentMon](https://github.com/GameTechDev/PresentMon) console app (MIT, signed by Intel): set up by the installer with `-FrameCapture`, or Intel's signed copy with `-PresentMonPath` |
| Values | `sampled_fps_avg`, `sampled_fps_1pct_low` | `fps_avg`, `fps_1pct_low`, `fps_01pct_low`, frame-time percentiles, stutters |
| Good for | trends, big differences | small differences, stutter |
| Dashboard | **FPS avg / 1% low (sampled)** columns | **FPS avg / 1% low (exact)**, **Frame time p99 ms** and **Stutters** columns, only on installs with frame capture |

**No sampled FPS?** When the PC's sensors gave no frame rates during the session, such as with HWiNFO's PresentMon support turned off, the
result says so (`sampled_fps_note`), and so does the summary at stop. Frame capture does not depend on the sensor source.

### Setting up frame capture

Frame capture is **off by default**: it adds a program. Turn it on with the option in setup and the settings window,
**Exact benchmark FPS (frame capture)**, or:

```powershell
.\install.ps1 -Upgrade -FrameCapture          # on; -FrameCapture:$false turns it off again
```

- **Already on this PC?** A PresentMon console app installed before, through WinGet
  (`Intel.PresentMon.Console`) or on PATH, is found and used, and on a first install frame capture
  is then on (the wizard preselects it). It must carry Intel's valid signature and be a supported
  version (PresentMon 2.x with every option the benchmarks use, checked by running its `--help`);
  otherwise the pinned version is used instead.
- **Otherwise** the installer downloads the pinned version (2.6.1, about 1 MB) from Intel's GitHub
  releases and checks its SHA-256 and Intel's signature, like Telegraf.
- **Where it goes:** a copy in `C:\Program Files\wintelefluxana\presentmon\PresentMon.exe`, which
  only administrators can change, because benchmarks run it elevated. A copy found elsewhere is
  copied there and left where it was.
- **What is recorded:** the install manifest keeps its path, version, SHA-256 and source (`download`,
  or the path of the copy it came from).
- **Upgrades:** the copy is checked again every time (signature, permissions, version). It is
  replaced only when its source changed: a new pinned version in a wintelefluxana release, or a new
  file at the copy it came from (a WinGet update, say). Otherwise it is kept as it is.
- **Failed installs:** setting it up or removing it is part of the install. If the install fails
  and is rolled back, the previous copy (or none) is put back exactly. If only frame capture fails
  (no download, say), the install goes on without it, with a warning, and the dashboard and
  manifest show it as not set up.
- **The dashboard** gets the exact columns once frame capture has been set up on the install, and
  keeps them if it is turned off later, so earlier exact results stay visible. Installs that never
  had it show the sampled values only.
- **On and off:** your choice is recorded. Turned off, it stays off on later upgrades, even with
  PresentMon on the PC. `-FrameCapture:$false`, or uninstalling, deletes the copy (unless the
  uninstall keeps it with `-KeepFrameCapture`, for the next install). A PresentMon you
  installed yourself is never removed.

With frame capture set up, every benchmark captures, from the tray or from an elevated PowerShell
(capturing needs administrator rights; without them the run has sampled values only). Every program is captured, except
desktop apps, browsers and launchers, and [the game is found among them](#which-program-is-measured). Naming the game's program (or its
window's title) helps when several programs draw at the same time; one that is on that list of launchers is captured when
it is named. `-NoCapture` skips the capture for one run, and `-PresentMonPath` uses another copy:

```powershell
.\scripts\Start-Benchmark.ps1 -Name 'CP2077' -Game Cyberpunk2077 -DurationSeconds 70
.\scripts\Start-Benchmark.ps1 -Name 'CP2077' -Game Cyberpunk2077 -PresentMonPath C:\Tools\PresentMon.exe -DurationSeconds 70
```

`-PresentMonPath` takes only Intel's signed console app (`PresentMon.exe` or
`PresentMon-<version>-x64.exe`); anything else is refused.

**Where captures are, and why.** The benchmark runs elevated, so it never runs a program, or writes
or reads a capture, anywhere a non-administrator could change it. Each session gets its own
admin-only folder, `C:\ProgramData\wintelefluxana\captures\<session id>`, with a copy of PresentMon
that is checked there (Intel's signature, permissions, version) before it runs, and the capture
CSV, and the capture's own record (`capture.json`: PresentMon's process id and start time, its clock, the
game; `ended.json`: how the session ended). `Stop-Benchmark.ps1` finds all three from the session id alone and trusts only that record,
never the session file. Before it reads anything there, the folder, everything in it
and every folder above it must be changeable by administrators only, with no links; otherwise
there are no exact values (fails closed). It stops only that copy, and only a process that runs from
that folder and started when the record says. The newest 10 capture folders are kept, and older ones
also go while all of them together take more than 10 GB (the newest is always kept); uninstalling
removes them. Their results stay in the sessions.

**Limits.** A capture stops by itself after the session length (`-DurationSeconds`), or after
`-MaxCaptureMinutes` (default 120) for a session you stop yourself. Before it starts, there must be
1 GB plus 25 MB per minute free on the system drive; if not, the run has sampled values only, with
a warning. While it runs, a watcher started with it checks every 5 seconds: when the CSV passes
`-MaxCaptureMB` (default 4096, about 3 hours of a fast game) or free space drops below 1 GB, it ends
the capture. The results then say why (`capture_stopped`, a note) and the capture counts as
incomplete; the exact values cover the frames up to that point. PresentMon itself limits only its time, so it runs in a
Windows job that the watcher holds: if the watcher ends for any reason, Windows ends PresentMon too. The CSV is read as a stream, keeping only frame times (about 3 s per million rows in
Windows PowerShell), so long captures do not fill memory.

**When a capture cannot start.** What is about to start is recorded first, then PresentMon starts, then its watcher. If one of these
steps fails, whatever was started is ended again, its folder is deleted, and the benchmark goes on without exact FPS. A warning (the
tray: a notification), the session (`captureProblem`) and the notes of the result say so and why.

### Which program is measured

One program is measured, for the exact and the sampled values alike. `app` names it and `app_source` says how it was chosen:

| `app_source` | |
|---|---|
| `named` | the one you named (`-Game`, or picked in the tray) |
| `capture` | the one with the most captured frames, because none was named, or the named one was not what drew |
| `chosen` | the one you chose after the run (below) |
| `sampled` | without a capture: the one sampled most |

**A name is a preference.** Another program is measured instead of the named one when that drew fewer than 2 frames, or when all of
this is true, as with a launcher and the test it starts:

- the two hardly drew at the same time: in less than a quarter of the seconds in which the named one drew (at least 3 frames
  a second, so a blinking cursor does not count);
- the other one drew at least twice as many frames, and for at least half as long;
- it began later, or drew for at least four times as long.

A game that runs at a really low frame rate therefore never loses to a busy program in the background: they draw at the same time.
The notes always say when another program than the named one is measured, or when another one drew more frames.

**Choosing another one afterwards.** `Stop-Benchmark.ps1` lists the programs that drew for at least 5 seconds (at most 8), and
`Get-Benchmark.ps1 -Detail` shows them later. The tray [asks](tray.md#benchmarks) when there is more than one. From an elevated PowerShell:

```powershell
.\scripts\Stop-Benchmark.ps1 -Id latest -App 3DMarkTimeSpy      # measure this program instead
```

The result is worked out again from the capture and the telemetry, and replaces the session's result here and in
InfluxDB; the session keeps its id, status, start and end. It works as long as the capture is kept (the newest 10),
and can be repeated, also to go back. If InfluxDB does not answer, nothing is changed. In InfluxDB 1.x and 2.x the earlier point is
deleted first when it has values the new result lacks. InfluxDB 3 cannot delete rows, so there (and where the account may not
delete) such values are overwritten with 0 or an empty text.

The notes also say:

- when another program had at least a quarter as many frames as a detected one (`app_ambiguous`): check that the right one was measured;
- when the game presented in several windows or processes: only the busiest one is used, never a
  mix;
- when the capture ended before the session did (`capture_complete` false): the capture limit was reached while the program
  was still drawing, PresentMon stopped, or Windows restarted. A program that drew for only a part of the session, such as a test
  between menus, is complete;
- when lines at the end of the capture were incomplete (a capture cut short).

Definitions, from per-frame times:

- **fps_avg:** frames divided by total time. This is not the average of per-frame FPS.
- **fps_1pct_low:** 1000 / the 99th-percentile frame time. **fps_01pct_low** uses the 99.9th.
  Percentiles use linear interpolation between the closest ranks. Other tools define "1% low"
  differently (some average the slowest 1% of frames), so compare these values with other
  sessions of this tool, not with another tool's numbers.
- **stutters:** frames longer than 2.5 times the median and longer than 25 ms.
- **Very long frames:** frames longer than 10 s (loading screens, alt-tab, a paused game) are left
  out of the FPS statistics. They are not dropped silently: `frames_excluded` counts them,
  `excluded_max_ms` gives the longest, and the result notes say so. A hang therefore stays visible.
  Change the limit with `Stop-Benchmark.ps1 -MaxFrameTimeMs <ms>`, or keep every frame with
  `-MaxFrameTimeMs 0`. `frames_invalid` counts frame times of zero or less.
- **capture_duration_s:** the time covered by the frames used. **session_duration_s:** wall-clock
  time from start to stop. They differ, for example when the game was not presenting frames for a
  while, and neither is substituted for the other.

## Telemetry recorded with every session

These come from InfluxDB, for the time the measured program was drawing (below). Both 1.x data (`hwinfo`) and 2.0 data (`wtf_sensor`) are read, so
a session from before the upgrade compares with one after it, and a window that spans the upgrade counts each reading
once.

- GPU temperature (average and maximum), hot spot, power (average and maximum), clock and load;
- CPU temperature and power;
- peak memory use.

**Which time.** With frame capture, the averages, peaks and the coverage are of the time from the measured program's first
frame to its last (`telemetry_window` is `drawing`, and `telemetry_window_s` its length), so menus and loading before a test do not
lower its average temperature. A pause or a loading screen between those two frames is part of that time: it belongs to the run,
and `window_idle_s` counts the seconds of such gaps longer than 10 s. The session's own start, end and
`session_duration_s` stay the whole session's, and so does its region on the dashboard. Without exact capture
the window is the whole session (`telemetry_window` is `session`), as it is for all sessions from
before this was added.

**Which GPU.** `gpu_index` and `gpu_selection` record it. With `-Gpu <n>` the choice is explicit;
otherwise the GPU with the highest load during the session is used. If two GPUs were both busy, or
none was, `gpu_selection` is `ambiguous` and a note says to pass `-Gpu`; the busiest is still used
rather than a silent GPU 0.

**Which game, for sampled FPS.** Only one application's PresentMon samples are used, never an
average across applications: the same application as the exact values (see above), otherwise the
application with the most samples after removing desktop apps, browsers and launchers (the
dashboard's exclusion list). `sampled_fps_app` names it, and `sampled_fps_apps` counts the
applications that were presenting.

**Coverage.** `coverage_pct` is the share of polling intervals in the window that hold at
least one sample. For 1.x data it is HWiNFO's interval recorded at start: `-HwinfoIntervalSec`, else the installed
`-HwinfoInterval` (readable when run elevated), else 1 s, noted as assumed. For 2.0 data it is the collection
interval, one sample each: `-SensorIntervalSec`, else the installed `-Interval` (readable when run elevated), else
10 s. A collection that finds HWiNFO has not polled again is no gap. Counting by interval
means duplicate samples cannot hide a gap. `largest_gap_s` shows the longest stretch without data,
for example a collector restart. Below 90%, the session is flagged, because its averages may be
misleading. CPU temperature is the reference reading, so integrated-GPU-only PCs and GPUs without
a temperature sensor are covered too.

**Failed queries.** If a telemetry query fails (for example during an InfluxDB problem), it is
listed in `telemetry_failed` and in the notes. A missing value then means "unknown", not "no such
sensor".

## Interrupted sessions

The session file ([where](#running-one)) is the record of
truth. It is written atomically, before a capture starts and before anything is sent to InfluxDB.

- **A stop that did not finish** (InfluxDB could not be reached for the telemetry, PresentMon could not be ended): the session stays
  open and keeps the end of the first try. Stop it again later, or with `-NoInflux` to do without the telemetry. A cancelled
  session (`-Status aborted`) does not wait for InfluxDB.
- **Windows restarted during the session:** `Stop-Benchmark.ps1` marks it `interrupted` (unless
  you pass `-Status`) and notes the restart time.
  A plain **Shut down** with Fast Startup on (the Windows default) is a hibernation, not a
  restart: Windows keeps its boot time, so such a session is not detected. Pass `-Status interrupted`,
  or shut down fully (Shift + Shut down, or `shutdown /s /t 0`).
- **PresentMon crashed or was closed:** the capture so far is used; incomplete last lines are
  skipped and counted. A process is stopped only if it runs from the session's own capture folder
  and started when the session recorded, so a reused process id never gets an unrelated program
  killed.
- **Sessions from an earlier version** recorded a program path in the session file: their capture
  is not used (sampled values only, with a note), and a PresentMon still running from them must be
  ended in Task Manager.
- **A session of 2.0.0 or earlier in your profile** that needs administrator rights (still running, with captured frames, or not in
  InfluxDB yet): take it over once, in an elevated PowerShell, with
  `.\scripts\Stop-Benchmark.ps1 -Id <id> -ImportFromProfile` and, for a finished one, `-Resync` or `-App <name>`. Look at it first
  (`Get-Benchmark.ps1 -Id <id> -Detail`): any program of your account could have written it. Only a session of this PC with
  sensible values is accepted. The file in your profile stays as it is.
- **Missing from the dashboard although it was saved** (2.1.1 and earlier, on a PC whose name has lowercase letters or more than
  15 characters): the session was stored under the Windows machine name, which the dashboard does not look for. From 2.1.2,
  `.\scripts\Stop-Benchmark.ps1 -Id <id> -Resync` sends the stored result under the PC's `host` tag. Its telemetry values
  stay missing that way; `-App <program>` measures the session again, with them, while its frame capture is kept. A session
  without a capture cannot be measured again. A [list of sessions](#listing-and-comparing) shows the ids. Sessions started
  from the tray need PowerShell as administrator ([details](release-notes-2.1.2.md#benchmarks-recorded-before-the-upgrade)).
- **InfluxDB unreachable at stop:** the result is kept locally with `synced = false`. Send it
  later with `.\scripts\Stop-Benchmark.ps1 -Id <id> -Resync`. A session whose start could not be sent goes on, and its start is
  sent with the result. Re-sending overwrites the same point;
  it does not create a duplicate.

## Listing and comparing

```powershell
.\scripts\Get-Benchmark.ps1                       # all sessions
.\scripts\Get-Benchmark.ps1 -Id latest -Detail    # results and configuration
.\scripts\Get-Benchmark.ps1 -OutFile sessions.csv # or .json

.\scripts\Compare-Benchmark.ps1 -Baseline 20261201-2030 -Candidate latest
.\scripts\Compare-Benchmark.ps1 -Baseline 20261201-2030 -Candidate latest -OutFile compare.md   # .md, .csv, .json
```

Ids can be shortened to any unique prefix. The comparison shows every metric with its change,
and whether that is **better**, **worse** or **same (within noise)**. It also lists the
configuration differences between the two runs. A session recorded on 1.x compares with one recorded on 2.0.

Run-to-run variation of game benchmarks is usually 1-3%, so the noise threshold is 2%
(`-NoisePct`). Repeat each side two or three times before drawing conclusions from a small
difference. Keep everything else the same: resolution, settings, background apps, and a similar
room temperature.

The comparison shows which application each session measured next to its id, and warns, before
the numbers, when:

- the sessions measured **different applications** (first and in capitals: the FPS values are
  not comparable), or only one of them records which;
- one session is exact and the other sampled, or one has no FPS at all;
- a session's application was ambiguous (another one had nearly as many frames);
- a session's frame capture is incomplete;
- the telemetry of one covers only the time its program was drawing, and that of the other the whole session;
- the benchmarks have different names;
- a session has incomplete telemetry.

## Data format

```
wtf_benchmark,host=<pc>,benchmark=<name>,session=<id>,status=started text="Benchmark started: <name>"
wtf_benchmark,host=<pc>,benchmark=<name>,session=<id>,status=completed text="...",fps_avg=...,gpu_temp_max_c=...,...
wtf_benchmark_span,host=<pc>,benchmark=<name>,session=<id>,status=completed title="Benchmark: <name>",text="<name> (completed, 5 min)",time_end=<end, Unix ms>i <start>
```
