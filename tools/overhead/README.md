# What does WTFA cost?

`Measure-WtfaOverhead.ps1` measures CPU, memory and I/O of WTFA's processes. It only reads Windows' counters: it needs
no administrator rights and starts, stops or changes nothing. It runs in Windows PowerShell 5.1 and PowerShell 7.

```powershell
.\Measure-WtfaOverhead.ps1 -Minutes 60 -OutDir .\results -Condition 'Desktop, no game'
```

It writes a CSV with every sample, a JSON summary and a short Markdown report. The files hold hardware names and versions, but no PC or user name.

- **CPU:** 100% is the whole PC, all logical processors.
- **Memory:** private working set is the fair number to add up. Plain working sets count shared pages more than once.
- **I/O:** everything a process reads and writes, network and pipes included, so it is an upper bound for the disk.
- **Groups:** `wtfa` (Telegraf, sensor collector, tray), `stack` (InfluxDB, Grafana), `sensors` (HWiNFO, separate software that
  many people run anyway) and `capture` (PresentMon, whoever started it). A group is added up per sample and then summarized.
- **Restarts and several copies** are handled: a process is its id plus its start time.
- **Not counted:** programs that start and end between two samples, such as `nvidia-smi`, which Telegraf runs. The database's
  growth needs `-StoragePath` and read access to its folder.

The condition is what you say it was. A passive run on a desktop in use is not a controlled idle measurement.

## Does it cost frames?

This tool cannot answer that, and nobody has measured it yet. It takes a controlled test with an independent frame capture:

1. **Compare** no monitoring at all, HWiNFO alone, WTFA with HWiNFO, WTFA with LibreHardwareMonitor, each with a server and with everything local.
2. **Fix** the game, driver, settings and scene (60 to 120 s, repeatable). Warm up, and leave out shader compilation.
3. **Interleave** at least five runs of each, in a shuffled order written down first. Never all runs of one kind in a row.
4. **Report** average FPS, 1% low, the frame-time percentiles (50, 90, 99, 99.9) and the spread between runs of the same kind. A difference
   smaller than that spread is not a result.
5. **Run this script alongside,** with the same start and length, for CPU and memory under load.

The app's [gaming overhead protocol](https://github.com/Berman510/wintelefluxana/blob/master/docs/overhead-protocol.md) has the full procedure and
the commands. It stops and starts services, so it needs the owner at the PC. Its process list is for 1.x; for 2.x use this script instead.
