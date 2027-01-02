# Release notes: 2.1.0

[Back to the README](../README.md)

What changed from 2.0.1 to 2.1.0. These notes are also part of the
[release on GitHub](https://github.com/Berman510/wintelefluxana/releases), which adds the downloads, their checksums
and the list of commits.

### Highlights

- **Your PC as a picture: the Canvas overview.** A new, optional Grafana dashboard draws the motherboard, CPU, memory,
  drives, GPU, fans, power supply and WireView connector with live values. One status card says whether the PC is all right,
  and names the most important problem if it is not. Setup does not make it:
  [one command does](canvas-dashboard.md#making-one).
- **A folder for each PC in Grafana.** The dashboards are now in the folder `WTFA`, with one folder per PC
  ([the layout](dashboard.md#multiple-pcs-and-gpus)).
- **All PCs starts with a table:** whether each PC is collecting, its temperatures, load, game FPS, crashes and faults.

### What an upgrade changes in Grafana

- **The folder `wintelefluxana` becomes `WTFA`**, and each PC's dashboards move into the PC's own folder. A folder that you
  renamed keeps its name, and a dashboard that you moved elsewhere stays there. Folders in folders need Grafana 11; before
  that, everything is in `WTFA`. A local install (`-Local`) keeps its dashboards without a folder.
- **Some dashboards have shorter names:**

  | Before | Now |
  |---|---|
  | Gaming PC Health & Performance 2.0: *PC name* | PC Health & Performance: *PC name* |
  | Gaming PC - case display: *PC name* | Case Display: *PC name* |

  The dashboard kept from 1.x is called PC Health & Performance 1.x: *PC name*.
- **Addresses stay the same.** Links, bookmarks, your home dashboard and a case display screen go on working, and changes
  that you made to a dashboard in Grafana are handled as before.

### What you may have to do

- **Alert rules from a file:** a file that `New-GrafanaAlerts.ps1` made with 2.0.1 or earlier names the old folder. Make it
  again after the upgrade ([alerting](alerting.md#as-a-provisioning-file)).

### Limits of the Canvas overview

It was tried with one real PC and 36 made-up ones, on Grafana 13. Grafana 10 to 12 are not tried yet, and in a window
narrower than about 1500 pixels long drive names wrap.
