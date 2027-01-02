# Release notes: 2.1.1

[Back to the README](../README.md)

What changed from 2.1.0 to 2.1.1. These notes are also part of the
[release on GitHub](https://github.com/Berman510/wintelefluxana/releases), which adds the downloads, their checksums
and the list of commits.

### Highlights

- **The Canvas overview opens first.** Install, upgrade and **Rescan hardware...** now make the picture of your PC and bring it
  to Grafana with the other dashboards; the separate command of 2.1.0 is no longer needed. The full dashboard is one click away,
  and [can open first instead](canvas-dashboard.md#opening-first).
- **Check for updates opens a window.** It says that you have the latest release, or shows the new version with a link to its
  release page. **Update** asks for administrator rights, downloads the package, checks it and who signed it, installs it and
  upgrades with your settings ([the tray](tray.md)).

### What an upgrade changes

- **What the tray's Open dashboard opens:** the Canvas overview, when its link went to this PC's full dashboard. Any other
  address, such as a Home Assistant panel, stays as you gave it.
- **Grafana's home page:** on an install with its own Grafana (`-Local`) it becomes the Canvas overview. Setup does not set the
  home page of your own Grafana to it: you can choose it there, in Grafana's preferences (**Home Dashboard**).
- **To keep the full dashboard first:** the tray's **Settings...**, tab **Dashboard**, or
  `.\install.ps1 -Upgrade -FirstDashboard Full`.

### Limits

- **The step to 2.1.1 itself is by hand**, because the tray before it cannot install an update: download the MSI, leave
  **Open wintelefluxana setup now** ticked on its last page, and choose **Upgrade**.
- The Canvas overview needs Grafana 11.6 or newer. Setup does not send it to an older one, and the full dashboard opens first
  there. If you import dashboards by hand, import `canvas.json` too.
