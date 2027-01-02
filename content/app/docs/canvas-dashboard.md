# Canvas overview

A dashboard that draws the PC: motherboard, CPU, memory, drives, GPU, fans, power supply and, if there is
one, the WireView connector, with live values, a status and a few graphs. Setup makes it for every PC with the 2.0
collector, and it is the dashboard that [opens first](#opening-first). The full dashboard is one click away. It needs Grafana
11.6 or newer. It was tried with one real PC and 36 made-up ones; below a width of about 1500 pixels long drive names wrap.

![Canvas overview of a made-up PC, everything healthy: the motherboard with CPU, memory, drive and GPU, fans, power supply and WireView connector drawn as a picture with live values, and a status card that says Healthy, all checked parts are within their limits](images/canvas-healthy.png)

What a problem looks like, first warnings, then something critical (all three pictures show example data):

![The same Canvas overview with warnings: CPU at 88 degrees, GPU memory at 93 degrees, warm memory modules and a warm drive have orange frames, and the status card names the GPU memory temperature and 21 more](images/canvas-warning.png)

![The same Canvas overview in a critical state: pin 3 of the GPU power connector carries 9.6 A and is red, the GPU has a warning at 82 degrees, and the status card names the pin](images/canvas-critical.png)

| Dashboard | Is for |
| --- | --- |
| **Canvas overview** (this page) | One look: is the PC all right, and if not, what is wrong. |
| [Full dashboard](dashboard.md) | Every reading and its history. A click on a part of the overview opens it there, with the same time range. |
| [Case display](dashboard.md) | A small screen in or on the PC. |

## Opening first

An install, an upgrade and **Rescan hardware...** make this dashboard (`canvas.json`) and bring it to the same Grafana as the
others. An upgrade from 2.1.0 or earlier needs nothing special: the overview is there afterwards. What opens first is a choice:

- **In the settings window:** the tray's **Settings...**, tab **Dashboard**, **Dashboard that opens first**.
- **From PowerShell:** `.\install.ps1 -Upgrade -FirstDashboard Full` (or `Canvas`). Upgrades keep the choice.

| Install | What opens first |
| --- | --- |
| Local (`-Local`) | The tray's **Open dashboard** and Grafana's home page. |
| Your own Grafana, dashboards sent by setup | The tray's **Open dashboard**, when its link goes to this PC's full dashboard or Canvas overview. Any other address stays as you gave it, such as the panel of Home Assistant, which opens Grafana's own home page: choose the overview there, in Grafana's preferences (**Home Dashboard**). |
| Your own Grafana, dashboards imported by hand | Import `canvas.json` as well (**Dashboards > New > Import**), and give the tray its address in the settings window. |

Setup does not send it to a Grafana older than 11.6, and the full dashboard opens first there: Grafana 10.4 says that no game is
running while it shows the game's frame rate. Setup never changes the home page of your own Grafana to this dashboard, because other people and PCs may use it.

## Making one

On the PC, in an **elevated** PowerShell in the setup folder (`C:\Program Files\wintelefluxana\setup` after the quick install):

```powershell
.\scripts\New-CanvasDashboard.ps1 -ProfilePath C:\ProgramData\wintelefluxana\telegraf\hardware-profile.json -OutFile "$HOME\Desktop\canvas.json" -HostName ([Net.Dns]::GetHostName())
```

If scripts are blocked, run `Set-ExecutionPolicy -Scope Process Bypass` first. This is for trying [settings](#settings) or a
preview; setup makes the one in use. The dashboard has a uid of its own (`wtf-canvas-<host>`), and one that was made by hand with 2.1.0
is updated by the next upgrade. The full dashboard's **All PCs** menu lists it: that is the way back.

`-Preview` makes the same dashboard with example values and a line that says so. `-PreviewState` chooses the
example, such as `Warning`, `Missing`, `Stale` or `Idle` (`Get-CanvasSceneName` in `CanvasPreview.psm1` lists
them).

## What it shows

**Now** is the end of the selected time range. A value older than 45 seconds, or 3.5 collection intervals if
that is longer, is not shown as current. A dash means there was no value; it never means zero.

### System status

The card at the top right answers three separate questions.

**How is the hardware?** The first line that applies:

| Status | When |
| --- | --- |
| **Critical** | At least one reading is past a critical limit. Missing sensors never hide it. |
| **Warning** | At least one reading is past a warning limit. |
| **Partly unknown** | Nothing is past a limit, but a sensor that a check needs, and that worked when the PC was scanned, gives no value. |
| **Limited visibility** | Nothing is past a limit, but something essential cannot be measured here: the CPU's temperature, or that of a graphics card. |
| **Healthy** | Every check has a current value and none is past a limit. |

A part whose sensors only partly answer says *Incomplete* (one silent drive of six, one pin of the connector), one
without any value *No data*. Every graphics card and drive counts, also one that is not shown in full. Hardware this PC does not have, a
graphics part inside the CPU without sensors and a missing WireView do not count against it.

**Are the values current?** This is **Telemetry**, and without current values it takes the place of the status:

| Telemetry | Means | Status then |
| --- | --- | --- |
| **Current** | The collector writes values. | as above |
| **Historical** | The range ends in the past; these are the values of that time. | as it was then |
| **No readings** | The collector runs, its sensor source gives nothing. | No current data |
| **No collector** | Telegraf runs, the sensor collector reports nothing. | No current data |
| **Paused** | Collection was paused at that time. | Collection paused |
| **Range ahead** | The range ends in the future, like *Today* or *This week*: nothing can be recorded there yet. Choose one that ends now. | Range ends later |
| **No data then** | Nothing was recorded at that time, though there is later data. | No data at this time |
| **Stale** | The database answers and has nothing recent. The PC is off, collection is paused or stopped, or there is no connection: from here these look the same. | No current data |
| **No answer** | The database or the data source does not answer. | No answer |

A pause is recorded when it ends, so a pause that is still going on shows as **Stale**. *Last values received*
is the time of the last write.

**What is it?** The sentence names the most important condition, with the sensor and its value, and how many
more there are. Critical comes before warning. It comes from fixed rules. A condition that ended before the
telemetry stopped is not shown as current.

### Health and the selected range

- **Checks with current values** counts the checks above. **Collection coverage** is something else: how much
  of the selected range the collector was writing. It can be 100% while a sensor is missing.
- **GPU driver faults**, **hardware errors** and **crashes** say *None recorded* only if Windows' event log was
  read in that time. Otherwise they say *Not known*. The same goes for
  benchmarks and games: *None* needs a range in which something was recorded. With LibreHardwareMonitor the collector
  also measures the frame rates; while it reports errors, a game could be running unseen, and *Not known* is shown.
- **GPU power limiting** is information: it is how a card reaches its best clock. Thermal throttling is a
  warning.
- **Colours** follow the full dashboard's limits. Green, orange and red always come with a word. The heat maps
  stay in one hue until the first limit, so a warm core does not look like a problem. GPU core temperatures
  use 80 and 90 °C as general guidance and never count as critical.

### Parts

- **WireView.** All pin values are from one moment. *Connector pin balance* is apart from the state of the
  connector: pins can share the current evenly and all carry too much. *Farthest from average* is
  `max(abs(pin - mean)) / mean * 100`. Below an average of 1 A per pin it says *Low load*, because the meter's
  own error is then too large a part of it. "Within limits" says nothing about how well the plug is seated.
  *Connector power* is what passes through the cable; the card's *board power* also has what it takes from the
  slot, so the two differ.
- **Power supply.** "Board 12 V" and the like are measured by the motherboard, not by the power supply, unless
  the power supply reports its own. A power of the whole PC appears only if something measures it; CPU and GPU
  power are never added up to one.
- **Fans.** A header's number does not say where a fan sits, so no place is claimed until you set it. A fan at
  0 RPM is *Stopped*, which is normal for many fans.
- **Game.** The values on top are of a game that runs now. *Most played in the range* is of the selected range
  and stays when the game has ended. **1% low** is sampled, with the limits described under
  [frame rates](dashboard.md).

A part without readings is left out and the others use its place. Up to three drives are shown, otherwise two
and a number; that line turns orange or red if a drive behind it is past a limit. Other GPUs get a line each.

What a PC shows depends on its sensors. LibreHardwareMonitor gives fewer than HWiNFO: usually one CPU
temperature instead of one per core, and no temperatures of single memory chips. Frame rates come from
PresentMon and the WireView from its own meter, whichever of the two is used.

## Settings

`-SettingsPath canvas-settings.json` holds your choices, apart from the generated dashboard, so making it
again keeps them. Setup and **Rescan hardware...** use `C:\ProgramData\wintelefluxana\telegraf\canvas-settings.json` when it is there; run a rescan after changing it. There is no window for it yet ([roadmap](roadmap.md)).

```json
{
  "schemaVersion": 1,
  "textSize": "normal",
  "hidden": ["game"],
  "cooling": "liquid",
  "gpu": 0,
  "drives": ["drive[C:]"],
  "fans": {
    "board|board|board_fan_speed|rpm|header=chassis1": { "name": "Rear exhaust", "position": "rear", "airflow": "exhaust" }
  }
}
```

- `textSize`: `small`, `normal`, `large` or `larger`. Text does not grow with the window. `normal` is for a window
  of about 1900 to 2600 pixels, as the browser counts them after Windows' scaling; `small` for one of 1500 (1080p
  at 125%), `large` or `larger` for a 4K screen without scaling. The drawing gets lower or higher with it. Below
  about 1500 pixels labels wrap or touch.
- `hidden`: `cooling`, `memory`, `storage`, `wireview`, `psu`, `fans`, `game`, `network`, `pcie`, `board`.
  Hidden memory, storage or WireView no longer counts for the status either.
- `cooling`: `auto`, `liquid` or `air`. `auto` says liquid only if a pump reports its speed.
- `gpu`: the number of the GPU shown in full. `drives`: the drives shown in full,
  at most two of them when there are others. The others are counted together and still belong to the status.
- `fans`: by the reading's `metricKey` in the hardware profile. `position` is `front`, `rear`, `top`, `bottom` or
  `side`; `airflow` is `intake` or `exhaust`; `hidden: true` leaves the fan out.

Every setting is optional. What names a sensor the PC no longer has is ignored; anything else that is wrong is
refused with the reason. [Sensors you hide or do not collect](sensor-choices.md) are left out here as well
(`-ChoicesPath`).

`schemaVersion` changes only when an older file would be misread. A new optional setting does not change it. A
version that needs a new number has to read the old one too and must never rewrite the file on its own.

## If something looks wrong

| You see | Look at |
| --- | --- |
| **No answer** | The data source at the top of the full dashboard: **Connections > Data sources > Save & test**. |
| **Stale** | Is the PC on, and collection not paused in the tray? [Troubleshooting](troubleshooting.md). |
| **No readings** | HWiNFO is closed, or its shared memory is off. |
| **Partly unknown** | The dash among the values is the missing one. After a change of hardware, choose **Rescan hardware...** in the tray. |
| **Not known** at the events | The Windows event log was not read in that time. |
| A part that is gone is still drawn | Choose **Rescan hardware...** in the tray: it is drawn for the hardware of the last scan. |

## How it is made

| File | Does |
| --- | --- |
| `CanvasModel.psm1` | Finds the parts in the profile, holds the one list of checks and their limits, reads the settings. |
| `CanvasKit.psm1` | Palette, elements, wires, artwork, value formats. Knows nothing about hardware. |
| `CanvasPreview.psm1` | Example readings, and what follows from them, for previews and tests. |
| `New-CanvasDashboard.ps1` | Places the parts, writes the queries and the graphs. |
| `canvas\*.svg` | The drawings. They go into the dashboard itself; nothing is loaded from elsewhere. |

The queries are InfluxQL, like all of this project's; there is no Flux. One query fetches every current value,
one works out all states. They are sent together.

The model, the kit, the example readings and the settings file are what a customizer and other dashboards can
share. The case display and the full dashboard keep generators of their own.

What Grafana's Canvas panel cannot do, and what is done about it:

- **Text does not grow with the drawing**; only places and boxes do. That is what `textSize` is for.
- **An element whose field is missing** says "Field not found". So a last query, answered by Grafana itself,
  holds the words for every missing value.
- **An answer that a transformation changed is put before all others.** The order decides which answer is
  shown, so the words for "nothing recent" get their name from a field override instead.
- **The panel's zoom to fit** did nothing in Grafana 13.3.0. The drawing fills the width by itself.
- **No text alternatives** for screen readers. The full dashboard's panels have titles and tables.
- **Moving lines** redraw all the time, so nothing is animated.

## Checking a change

`tests/CanvasDashboard.Tests.ps1` runs with the other tests and needs no server. For the rest:

```powershell
pwsh tests\Invoke-CanvasCheck.ps1 -OutDir $env:TEMP\canvas
```

It starts an InfluxDB and a Grafana of its own on this PC, with the versions this project pins, and deletes them
at the end. It never touches an installed collector or its database. For each made-up PC in
`tests/CanvasScenarios.psm1` it writes example readings, runs the real queries, and compares every value with
the preview, which works them out on its own. Then it draws both in Edge or Chrome and compares the text of
every element. The pictures are named after the scenario, `<name>.png` with real queries and
`<name>-preview.png`; `report.txt` lists what is wrong. `-Scenario warning,stale` takes some, `-NoPicture` leaves
the pictures out, `-Width` and `-PictureScale` set the screen. It needs PowerShell 7 and Node.js, which are for
development only. Pictures are not kept in the repository.
