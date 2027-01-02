# Change tracking and annotations

"It started after..." is the most useful sentence in a crash investigation. wintelefluxana records
what changed on the PC and draws it as a marker on every graph, next to the crashes and the
sensor data.

There are two kinds of marker:

| Kind | Written by | Example |
|---|---|---|
| **detected** | Telegraf, every 10 minutes (`Watch-ConfigChanges.ps1`) | `GPU 0 driver changed: 591.44 -> 596.02` |
| **manual** | you (`Add-Annotation.ps1`) | `Raised the GPU power limit to 110%` |

Both are stored in the `wtf_annotation` measurement and appear as markers on the dashboard. The
**Configuration changes & notes** table lists them. Get-IncidentReport.ps1 lists those from the 7 days before
an incident.

## What is detected

| Category | Items |
|---|---|
| `gpu-driver` | GPU driver version (every GPU; NVIDIA through nvidia-smi, others through Windows) |
| `bios` | BIOS version and date, NVIDIA VBIOS |
| `hardware` | CPU model, motherboard model, GPU models |
| `memory` | number of modules, total size, configured speed (for example after enabling EXPO/XMP) |
| `power-limit` | NVIDIA power limit (W) |
| `windows` | Windows build (updates), hardware-accelerated GPU scheduling, power plan |
| `windows` | updates Windows Update installed (System log), at the time they were installed |
| `software` | HWiNFO and Telegraf versions; Microsoft Store app updates; programs installed, updated or removed |
| `defender` | Microsoft Defender's definitions: several a day, so only in the table, not on the graphs or in incident reports |

Programs come from the list Windows shows under installed apps: for the whole PC, and for people who are signed in. More
than ten changes at once become one marker. An update made by a program itself is seen when it updates that list; portable
programs are not in it, and games usually give no version there: installing or removing one is seen, a game patch is not.

The first run records a baseline without markers; after that each difference becomes one marker.
The state is kept in `C:\ProgramData\wintelefluxana\telegraf\config-state.json`. The watcher
collects no serial numbers or user names; it does record the names and versions of installed programs. Like all wintelefluxana data, its markers carry the
computer name (the `host` tag).

The check runs inside the Telegraf service as an `[[inputs.exec]]` input (PowerShell,
10-minute interval, 2-minute timeout). To turn it off, generate the config with
`-NoConfigWatch`: `.\install.ps1 -Upgrade -NoConfigWatch` (remembered for later upgrades; turn it
back on with `-NoConfigWatch:$false`), or `.\scripts\New-TelegrafConfig.ps1 -NoConfigWatch`.

To see what is recorded right now, or to test the check without writing anything:

```powershell
.\scripts\Watch-ConfigChanges.ps1 -Show                       # current snapshot
.\scripts\Watch-ConfigChanges.ps1 -LineProtocol -StatePath $env:TEMP\cfg.json   # what Telegraf would receive
```

## Adding your own notes

Anything the PC cannot detect, such as an overclock, a new cable or a reseated GPU, is worth a
note. Write it when you make the change:

```powershell
.\scripts\Add-Annotation.ps1 'Curve Optimizer -20 all cores' -Category overclock
.\scripts\Add-Annotation.ps1 'Reseated GPU power cable' -Text 'after black screen' -Category hardware
.\scripts\Add-Annotation.ps1 'Installed game patch 2.3' -Time '2026-12-08 19:30'
```

Categories: `note` (default), `overclock`, `hardware`, `driver`, `gpu-driver`, `bios`, `memory`,
`windows`, `software`, `game`, `incident`, `fix`, `power-limit`, `other`.

Connection details come from the install manifest and the installed Telegraf config. Run the
scripts from an elevated shell, or pass `-InfluxUrl` and credentials
(see [troubleshooting](troubleshooting.md)).

## Data format

```
wtf_annotation,host=<pc>,category=gpu-driver,kind=detected title="GPU 0 driver changed",text="591.44 -> 596.02"
```

Tags: `host`, `category`, `kind` (`detected` or `manual`). Fields: `title`, `text`. To use the
markers in your own dashboards, query `SELECT "title", "text" FROM "wtf_annotation" WHERE $timeFilter`.
