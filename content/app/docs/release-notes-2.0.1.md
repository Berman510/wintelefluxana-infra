# Release notes: 2.0.1

[Back to the README](../README.md)

What changed from 2.0.0 to 2.0.1. These notes are also part of the
[release on GitHub](https://github.com/Berman510/wintelefluxana/releases), which adds the downloads, their checksums
and the list of commits.

### Highlights

- **Stricter checks before anything runs with administrator rights.** The installer, the uninstaller, the benchmarks and the
  local InfluxDB and Grafana use only files and folders that nobody but administrators could have changed
  ([what is checked](security.md#files-and-folders)).
- **Your InfluxDB password or token stays with its server.** An installed one is no longer sent to another address, user or
  organization, and redirects that would take it elsewhere are not followed.
- **Better frame times** for live game readings: each frame counts at the time it was drawn, also when frames arrive in
  bursts. These readings are now about 2 seconds behind the game.
- **Frame captures start completely or not at all.** When exact FPS cannot be captured, the benchmark goes on without it and
  says so.

### Before you upgrade

- **End a running benchmark first.** The new tray does not stop a session that 2.0.0 started; it shows the command that does.
- **Local InfluxDB and Grafana** (`-Local` installs): the first upgrade downloads both programs once more, about 560 MB. Your
  history and dashboards stay. If the installer stops because the data belongs to an account, see
  [what to do](troubleshooting.md#the-data-of-the-local-influxdb-and-grafana-is-refused).

### What behaves differently

- **An install that belongs to a user account is refused**, with what to change. It can happen with an install from before
  1.1.1, or on a PC where files made by an administrator belong to that account.
- **Scripts that point an install to another InfluxDB** without giving a password or token now stop with exit code 2.
  Give one, or add `-ReuseInfluxCredential` to use the installed one.
- **Benchmark sessions** started from the tray or with administrator rights are now kept in
  `C:\ProgramData\wintelefluxana\users`, where only administrators can change them. Earlier sessions are still listed,
  compared and exported ([where sessions are kept](benchmarks.md)). The uninstaller removes the new folder only when you
  choose to remove the local history.
- **Previews change nothing.** `-GenerateOnly` and `-WhatIf` leave an existing install exactly as it is.
- **Names that InfluxDB cannot store unchanged**, for example with a line break, are refused with the reason.
- `New-GrafanaAlerts.ps1` sends a user name and password only over `https` or to this PC. Use a token otherwise.
