# Release notes: 2.1.2

[Back to the README](../README.md)

What changed from 2.1.1 to 2.1.2. These notes are also part of the
[release on GitHub](https://github.com/Berman510/wintelefluxana/releases), which adds the downloads, their checksums
and the list of commits.

### Fixed

On a PC whose name has a lowercase letter, or more than 15 characters, parts of wintelefluxana looked for the PC under
a different spelling of its name than the collected data has. On such a PC:

- **Benchmarks** show up on the dashboard, in the **Benchmark sessions** table and as purple ranges, with their
  temperatures, power and sampled FPS.
- **Notes and configuration changes** show up as markers and in the changes table.
- **Incident reports and diagnostics exports** include the PC's telemetry.
- With a name longer than 15 characters, **an install or upgrade** no longer fails because it cannot find the data that
  has just arrived.

A PC whose name is all capitals, with 15 characters or fewer, behaves as before.

### Benchmarks recorded before the upgrade

**They stay hidden from the dashboard until you send them again.** The upgrade changes nothing that is already in
InfluxDB. To bring one back, open PowerShell as administrator (for a session started from the tray or with
administrator rights; otherwise a normal one) and run:

```powershell
cd 'C:\Program Files\wintelefluxana\setup'
.\scripts\Get-Benchmark.ps1                        # the ids
.\scripts\Stop-Benchmark.ps1 -Id <id> -Resync      # send one session's stored result again
```

- The session then has its row in the table and its purple range. Set the dashboard's time range to include it.
- Exact FPS from a frame capture are in the stored result. **Temperatures, power and sampled FPS stay empty**, because
  they were not found when the session was stopped.
- To fill those in, measure the session again with `.\scripts\Stop-Benchmark.ps1 -Id <id> -App <program>`, from
  PowerShell as administrator. That works only while its frame capture is kept (the newest 10) and InfluxDB still has
  the data. A session without a frame capture cannot be measured again.
- InfluxDB does not take a result that is older than the time it keeps data (30 days on a local install, unless you chose
  otherwise).

### Still hidden

Notes, configuration markers and "Benchmark started" markers recorded before the upgrade stay under the old name, so
the dashboard does not show them. Incident reports do include the older notes and configuration changes.
