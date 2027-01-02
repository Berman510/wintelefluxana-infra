# Configuration and customization

[Back to the README](../README.md)

> [!IMPORTANT]
> The files in [`examples/`](../examples/) are the author's **personal, known-working** configuration
> (Ryzen 7 9850X3D, RTX 5090, ASUS ROG STRIX B850-F, 2x DDR5, Samsung 980 PRO, Aqua Computer Octo),
> with identifying details removed. They are a reference, **not** something to drop onto another
> machine: HWiNFO sensor and reading names differ between CPUs, GPUs, motherboards and HWiNFO
> versions. Let `install.ps1` generate your own files.

## Regenerate after hardware or HWiNFO changes

Detection runs every time the installer runs:

```powershell
.\install.ps1 -Upgrade
```

Or regenerate only the files:

```powershell
.\scripts\Get-HardwareProfile.ps1 -OutFile .\output\hardware-profile.json
.\scripts\New-TelegrafConfig.ps1  -ProfilePath .\output\hardware-profile.json -OutFile .\output\telegraf.conf -InfluxUrl http://influx:8086
.\scripts\New-Dashboard.ps1       -ProfilePath .\output\hardware-profile.json -OutFile .\output\dashboard.json
```

## Hardware profile

`output\hardware-profile.json` (schema version 1) records what HWiNFO exposed when it was made. It is
validated whenever it is read; profiles from older versions are migrated automatically.

| Key | Meaning / what to change |
|---|---|
| `SchemaVersion`, `GeneratorVersion`, `GeneratedAt` | Format version, the wintelefluxana version that wrote it, when (UTC). |
| `Gpu` | The primary GPU: `Sensor` (exact HWiNFO sensor name), `Vendor`, `NvidiaSmi` and `NvidiaSmiIndex`. Change `Sensor` if the wrong GPU was picked. |
| `Gpus` | Every GPU found (integrated ones included), for multi-GPU PCs. |
| `PresentMon.State` | `active` (frames seen), `inactive` (HWiNFO has PresentMon but no app is drawing frames) or `unavailable`. `-PresentMon` keeps the gaming panels regardless. |
| `PresentMon.Exclude` | Apps that draw frames but are not games (browsers, launchers, overlays). Add an exe name **without `.exe`**; regex rules apply, so escape dots: `Battle\.net`. |
| `WireView.Detected` | Whether a Thermal Grizzly WireView sensor was seen. |
| `Readings` | Every sensor/reading/field. Decides which dashboard panels are kept. |

Then: `.\install.ps1 -Upgrade -ProfilePath .\output\hardware-profile.json`.

To share a profile (for a bug report or another PC), make it with `-Redact`: drive serial numbers
and the computer name are replaced.

## Find sensor and reading names

```powershell
Import-Module .\scripts\HWiNFO.psm1
Get-HwinfoReadings | Format-Table SensorName, ReadingName, Type, Unit, Value
```

`Type` is the **InfluxDB field** the plugin stores the value in: `temp`, `volt`, `fan`, `current`,
`power`, `clock`, `usage` or `other`. Yes/No flags, FPS and MB values are in `other`. A query for a
reading must use that field:

```sql
SELECT max("temp") FROM "hwinfo"
WHERE $timeFilter AND "host" =~ /^$host$/
  AND "sensorName" =~ /^CPU \[#0\]: / AND "readingName" = 'CPU (Tctl/Tdie)'
GROUP BY time($__interval)
```

If you **rename a sensor in HWiNFO**, the new name is what gets stored. The dashboard matches
sensors by HWiNFO's default name patterns (`GPU [#0]: ...`, `CPU [#0]: ...`, `DDR5 DIMM ...`,
`S.M.A.R.T.: ...`, `System: ...`, the motherboard's `(Nuvoton ...)`/`(ITE ...)` chip), so renaming a
sensor can hide it from the dashboard. Renaming readings is safer.

## Thermal Grizzly WireView Pro II

HWiNFO64 reads the WireView Pro II over USB with no extra setup, so its data flows as soon as HWiNFO
sees it. Close the Thermal Grizzly WireView app (and anything else using its COM port): only one
program can hold the device, and HWiNFO's readings stop updating while another one has it.

The **GPU power connector** row appears once a profile contains a WireView sensor: plug it in,
start HWiNFO, then **Rescan hardware...** in the tray (or `rescan-hardware.ps1`), with no flag.
`-WireView` only adds the row before the device is there. The panels select readings by type and keyword (currents/voltages/power with "Pin"
or "Total", every temperature, fault/alarm flags); adjust the `3b.` section of
`scripts/New-Dashboard.ps1` if your readings are named differently.

Software monitoring of the connector is informational: it cannot guarantee electrical safety and
does not replace the device's own alarms or a correctly seated, rated cable.

## Add or change panels

Panels are defined in [`scripts/New-Dashboard.ps1`](../src/scripts/New-Dashboard.ps1) using the helpers
in [`scripts/DashboardKit.psm1`](../src/scripts/DashboardKit.psm1):

| Helper | What it does |
|---|---|
| `New-Selector` | A sensor family (regex for the profile + InfluxQL condition), e.g. `$GPU`, `$CPU`. |
| `HQ` | Time-series query for a selector, field and reading regex; dropped if no profile has a match. |
| `HV` | A single value over the range. |
| `Q` | A raw query with an explicit "keep" flag. |
| `TS`, `StatP`, `GaugeP`, `BarP`, `StateP`, `TableP`, `TextP` | Panel types. |
| `Th`, `Ov`, `ValueMap`, `RangeMap` | Thresholds, field overrides, value mappings. |

Add the panel's id to the `$layout` table at the end of the script and regenerate. Editing the
dashboard in Grafana works too, but regenerating with the same UID overwrites those edits.

With the 2.0 collector the dashboard comes from `scripts/New-SensorDashboard.ps1`, and queries on sensors from
`SR`, `SQ`, `SVal` and `SetQ` in `scripts/SensorQuery.psm1`. Use those for a query on `wtf_sensor`: they leave out
[hidden sensors](dashboard.md#choosing-what-it-shows-20), and they put the panel's sensors on the list to choose from.
Give a panel whose number depends on the hardware a `-key` that says what it shows. To only leave out panels or
sensors, no script needs a change:

```powershell
.\scripts\New-SensorDashboard.ps1 -ProfilePath <hardware-profile.json> -OutFile <dashboard.json> -ChoicesPath <sensor-choices.json> -CatalogPath <dashboard-catalog.json>
```

The catalog lists the ids and keys that go into [the choices file](sensor-choices.md#the-choices-file).

## Telegraf

The installed config is `C:\ProgramData\wintelefluxana\telegraf\telegraf.conf` (SYSTEM and
Administrators only). It is a managed file: `install.ps1 -Upgrade` regenerates it. Prefer changing
it through installer parameters:

| Change | Parameter |
|---|---|
| Collection interval / HWiNFO poll interval | `-Interval`, `-HwinfoInterval` |
| Windows services to watch | `-Services` |
| Outage buffer | `-BufferLimit`, `-DiskBuffer` |
| PCIe load threshold | `New-TelegrafConfig.ps1 -PcieLoadThreshold` |
| Private CA for https | `-CaCertificate` |

For anything else, edit the installed file as Administrator and
`Restart-Service wintelefluxana-telegraf`. The next `-Upgrade` or `-Repair` regenerates it (the
previous version is kept in `C:\ProgramData\wintelefluxana\telegraf\backups\`), so re-apply such
edits afterwards, or add the option to the generator.
