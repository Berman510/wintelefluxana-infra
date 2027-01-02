# Performance overhead

[Back to the README](../README.md)

> [!NOTE]
> The tables here are measurements of 1.x, with the HWiNFO plugin that sends every reading every second. 2.0 sends them every 10
> seconds through its own collector; it has not been measured over a long run yet. The tray's memory use is in
> [the tray guide](tray.md#security).

## Last measurement: `-Local`, 2026-12-08

Measured on the author's PC: Ryzen 7 9850X3D (16 logical processors), RTX 5090, Windows 11.
It ran wintelefluxana 1.0.1 to 1.1.0 with `-Local` (InfluxDB 1.13.2 and Grafana 13.3.2 on the PC),
HWiNFO 8.60 at its default 2 s polling, and about 430 HWiNFO readings. The setup:

- 3.5 hours sampled every 30 s, with each process's CPU time and working set read through `Get-Process`;
- the browser was closed most of the time, so Grafana mostly ran without anyone viewing it;
- the run included a 3DMark session (15:06 to 15:24), a staged 3-minute InfluxDB outage and an upgrade.

CPU is given as a share of **one** logical processor; divide by 16 for the share of the whole CPU
(the number Task Manager shows).

| Process | CPU, median | CPU, 95th percentile | CPU during 3DMark | Memory (working set), median / max |
|---|---|---|---|---|
| HWiNFO64 (1.x needed it; in 2.0 only for the HWiNFO source) | 4.0% | 4.7% | 3.9% | 171 / 176 MB |
| Telegraf | 0.7% | 1.4% | 0.7% | 149 / 308 MB |
| InfluxDB (`-Local` only) | 0.2% | 2.2% | 0.3% | 112 / 204 MB |
| Grafana and its plugin (`-Local` only) | 0.3% | 2.1% | 0.3% | 202 / 547 MB |
| **wintelefluxana's own processes (Telegraf + InfluxDB + Grafana)** | **1.2%** of one core = **0.08% of the CPU** | | **1.3%** of one core | **~460 MB** |

Reading it:

- **CPU:** what wintelefluxana itself adds is about 0.08% of this CPU (median over 3.5 hours), and
  it did not go up during the 3DMark run, the only load measured. HWiNFO costs more than everything else together, as it would for anyone running HWiNFO.
  A longer HWiNFO polling period lowers it.
- **Memory:**
  - The peaks come from rare events: Telegraf's buffer during the InfluxDB outage (308 MB), and Grafana while dashboards were open in a browser (up to 547 MB).
  - A server install (not `-Local`) has only Telegraf on the PC: about 150 MB.
- **Disk:** the local InfluxDB grew from about 54 to 73 MB over these 3.5 hours, with the database
  compacting as it goes. Check the long-term size against your retention (`-RetentionDays`,
  30 days by default) with `Get-ChildItem C:\ProgramData\wintelefluxana\influxdb -Recurse | Measure-Object Length -Sum`.
- **Not measured here:**
  - the HWiNFO plugin process (`hwinfo-telegraf-plugin`), about 0.05% in the earlier measurement below;
  - whether collection changes frame rates, which needs exact benchmark sessions with the service stopped and started (step 3 below).

The memory numbers matter more than the CPU numbers on a PC with little RAM. They are also what an
[alternative database](roadmap.md#victoriametrics-as-an-optional-local-backend) or
[lighter defaults](roadmap.md#future-ideas) would have to improve on: InfluxDB is the smallest of
the three `-Local` processes.

## Earlier measurement (server install, before self-monitoring)

The same PC while gaming, with the configuration of early December 2026, before the collector
self-monitoring and the larger buffer were added. Average CPU over several minutes, Task Manager
"CPU" column (share of the whole CPU):

| Process | CPU |
|---|---|
| HWiNFO64 | ~0.75% (the largest cost; a longer HWiNFO polling period lowers it) |
| Telegraf | ~0.05% |
| hwinfo-telegraf-plugin | ~0.05% |

The event log input is event-driven: it costs nothing until an event arrives.

## How to measure

1. Let the PC settle for 10 minutes after boot with HWiNFO and the service running.
2. Record for 10 minutes idle, then 10 minutes in a repeatable game benchmark:

   ```powershell
   $p = 'telegraf', 'hwinfo-telegraf-plugin', 'HWiNFO64'
   Get-Counter -Counter ($p | ForEach-Object { "\Process($_)\% Processor Time"; "\Process($_)\Working Set - Private" }) `
       -SampleInterval 5 -MaxSamples 120 | Export-Counter -Path .\overhead.blg
   ```

   Divide `% Processor Time` by the number of logical processors to get "% of the whole CPU".
3. Whether collection changes frame rates: follow the [gaming overhead protocol](overhead-protocol.md) (an independent frame capture, alternated runs with and without each part, warm-up and shader compilation accounted for). It has not been run yet, so no FPS impact, or absence of one, is claimed here.
4. Buffer memory: stop InfluxDB (or block it with the firewall) for 5 minutes and watch Telegraf's private working set grow; the **Output buffer fill** panel shows how full the buffer is. Record working set at 0% and at the maximum fill reached.
5. Note: Windows and HWiNFO versions, HWiNFO polling period, `-HwinfoInterval`, number of HWiNFO readings (`hardware-profile.json`), `-DiskBuffer`.

Report numbers as measured on that hardware, not as general guarantees.
