# Incident reports

After a crash, freeze, black screen or unexpected reboot, one command collects everything
recorded around that time and writes a report:

```powershell
.\scripts\Get-IncidentReport.ps1 -Time '2026-12-08 21:14'                     # 15 min before, 5 after
.\scripts\Get-IncidentReport.ps1 -Time '2026-12-08 21:14' -Before 60 -After 10
.\scripts\Get-IncidentReport.ps1 -Start '2026-12-08 20:00' -End '2026-12-08 22:00'
.\scripts\Get-IncidentReport.ps1 -Time '2026-12-08 21:14' -Redact -Bundle      # to share
```

To find the time, look at the crash markers on the dashboard, or at Windows' Reliability Monitor
(`perfmon /rel`). The report goes to `%ProgramData%\wintelefluxana\incidents\` as Markdown and JSON
(admin-only: a report names events, programs and serial numbers), or `-OutDir`. Run from a copy that
is not installed, it goes to `output\incidents\`. Reports that earlier versions wrote to the setup
folder (readable by every user) are moved there on upgrade.

To send the data behind it as well (every measurement of the window as CSV, with this report), use
the tray's **Export diagnostics** > **Around a crash**, or `scripts\Export-Diagnostics.ps1`
([how](tray.md#exporting-diagnostics)).

**A quick session with HWiNFO Free.** You do not need always-on collection to use this: start
HWiNFO (sensors window), reproduce the problem within the session (up to 12 hours with the free
version), then run the report for that time. Without HWiNFO data the report still has the Windows
events, counters and NVIDIA data, and says which sources were missing. See
[HWiNFO Free or Pro](installation.md#hwinfo-free-or-pro-two-ways-to-use-wintelefluxana).

## What it collects

- **Coverage, per source:** the share of polling intervals with data for Telegraf's own
  Windows metrics and for the sensors, each at its own interval (from the install; override with
  `-IntervalSeconds` and `-HwinfoIntervalSeconds`), with the longest gap. 1.x sensor data is HWiNFO's;
  2.0 data is the sensor collector's, at Telegraf's interval. The lowest of the two
  is the headline figure. Also whether Windows restarted (uptime reset). When coverage is low,
  every conclusion is weaker, and the report says so.
- **Windows events:** GPU driver faults and timeouts (nvlddmkm, amdkmdag, Display 4101), WHEA
  hardware errors, unexpected restarts (Kernel-Power 41, EventLog 6008), planned shutdowns
  (User32 1074), application crashes and hangs.
- **Measurements:**
  - peak temperatures: GPU core, hot spot, memory junction, CPU;
  - peak GPU power and its limit (the limit only when it can be matched to the same GPU);
  - the lowest 12 V readings (motherboard and GPU);
  - commit charge and VRAM;
  - thermal throttling;
  - [PCIe recoveries](dashboard.md);
  - WireView pin currents, when present.
- **Changes:** [detected changes and your notes](annotations.md) from the 7 days before.

GPU values are read per GPU, and the report names the GPU each peak came from, so a PC with an
integrated and a dedicated GPU is not reported as "GPU 0". The NVIDIA slowdown temperature and
power limit are used only for the GPU they belong to (nvidia-smi and HWiNFO number GPUs
differently, so they are matched by name, and only when the match is unique; 2.0 data has no GPU names, so
there only when there is one NVIDIA GPU and one dedicated GPU). Sampled FPS comes
from one application, as in [benchmarks](benchmarks.md#telemetry-recorded-with-every-session).

**1.x and 2.0 data.** The report reads both, so a window before, after or across the upgrade works. 2.0 data
numbers the GPUs (`GPU 0 (discrete)`) instead of naming them. When the PC's sensors gave no
game FPS in the window, the report says so.

## When data is missing

The report separates "nothing happened" from "we could not tell":

- **A failed query** (for example InfluxDB timing out) is listed under "Queries failed" and as a
  finding. Those values are unknown, and the report never concludes "no anomaly found" while
  data is unknown.
- **Row limits:** crash-related events (GPU driver, WHEA, restarts, app crashes) are read
  separately, up to 1000, so a burst of ordinary errors cannot push them out. Other events are
  limited to 300 and changes to 100. When a limit is reached, the report says so; narrow the
  window to see everything.

## Evidence and inference

Each finding has three parts:

- **Evidence:** what was measured, with times and values.
- **Inference:** what that is *consistent with*. It never says what *caused* the crash, because
  the data cannot prove that.
- **Next steps:** what to test to tell the possibilities apart.

The rules are deliberately conservative and documented in `scripts/Incident.psm1`. For example:

| Rule | Evidence needed |
|---|---|
| GPU driver fault or timeout | an nvlddmkm, amdkmdag or Display event |
| Hardware errors | a WHEA-Logger event |
| Unexpected restart | Kernel-Power 41 or EventLog 6008, or an uptime reset without a planned-shutdown event |
| 12 V rail below the ATX limit | a 12 V reading under 11.4 V (readings at 0 V are ignored as sensor gaps) |
| Temperature at its limit | GPU at its slowdown temperature, hot spot or memory junction at 100 C or above, CPU at 95 C or above |
| Commit charge nearly exhausted | 95% or more of the commit limit |
| PCIe recoveries under load | recoveries the classifier marked as under load |

"No anomaly found" is a real result: no monitored warning sign was detected. The cause is still
unknown. It may be outside what is monitored (a game bug, a mod, the network), or it fell between
samples.

## Sharing a report

`-Redact` removes:

- the computer name and your user name;
- user names in file paths;
- e-mail and IP addresses;
- GPU UUIDs;
- drive serial numbers.

This applies to every output: the Markdown and JSON reports and the events CSV. Before anything
is written, the redacted output is checked for leftovers (the words above, user paths, e-mail
and IP addresses, GPU UUIDs). If anything is found, nothing is written and the script stops with
an error, so a leaking report is never created.

`-Bundle` adds a ZIP with the report, a CSV of the events, and a manifest listing each file with
its size and SHA-256 hash.

Read the report before posting it anyway: event messages from third-party software can contain
anything.
