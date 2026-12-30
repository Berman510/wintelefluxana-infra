# Clean-install acceptance test for the website

Checks that a newcomer can install WTFA using only the website's
[Get started](../site/get-started.html) page, on a PC that has never had it. Run it after changing Get started
and at each application release that changes the installer.

**Status:** not yet performed. The pages were written from the 2.0.0 documentation and the text of its setup window; the console
screenshots come from released 1.x wizard code (`tools/wizard-capture/`), but no clean install has been done by following
the website. Do not describe the walkthrough as tested until this has been run and recorded below.

## Setup

- A clean Windows 11 x64 (or Windows 10) machine or VM, fully updated, English, with a local administrator
  account, signed in at the console. No HWiNFO, no InfluxDB, Grafana or Telegraf, no earlier WTFA.
- Real sensors make the test meaningful: a physical PC is best. In a VM, HWiNFO reports few or no sensors,
  so only the installer flow can be checked, not the dashboard contents.
  Windows Sandbox is not suitable: it cannot keep HWiNFO's Auto Start or the service across a restart.
- A tester who reads only the website: no application docs, no prior knowledge of the tools.
- Record the date, Windows edition and build, WTFA version, HWiNFO version and edition (Free or Pro).

## Steps

Follow the page literally. At each step, write down anything that was unclear, missing or different from the
page, with a screenshot.

1. From the home page, find the install instructions. Expected: the local path is the obvious choice.
2. **Download and verify** (Get started, step 1): run the commands. Expected: no checksum error; a
   `wintelefluxana` folder. Optional: `gh attestation verify` on the versioned ZIP passes.
3. **Open PowerShell as administrator** (step 2): the title starts with "Administrator:"; `.\app\wintelefluxana.exe setup`
   opens the setup window. Also check that `.\install.ps1` asks the same questions in the console.
4. **Questions** (step 3): the pages, their options and their order match the text. Choose
   *Install InfluxDB + Grafana on this PC*, keep 30 days and this PC only, keep the default sign-in, keep *HWiNFO* as the
   sensor source, tick *Gaming panels*, keep the tray, choose a case display, then *Install*. Expected: nothing is changed before that.
5. **HWiNFO** (step 4): the page *HWiNFO is needed* offers to install HWiNFO through WinGet; HWiNFO's own installer shows its
   license; the settings offer matches the page; HWiNFO starts.
6. **Finish** (step 5): note how the window says it went. Expected: *wintelefluxana is set up*, and the lines
   the page lists. *Copy the log* works. The tray icon appears (possibly under the ^ arrow), blue at first, then green.
7. **Open the dashboard** (step 6): double-click the tray icon. Expected: Grafana opens on the PC dashboard
   without signing in; Collector & pipeline health shows OK, coverage near 100%, zero dropped writes.
8. **First session** (step 7): turn on PresentMon support in HWiNFO and rescan the hardware as the page says,
   play a game for 10 to 15 minutes, set Last 15 minutes. Expected: Overview and Gaming rows show the game.
9. **Restart the PC.** Expected: HWiNFO starts at sign-in, the tray starts and turns green, the dashboard opens, and an
   "off or asleep" region marks the restart.
10. **Pause and resume** from the tray. Expected: UAC prompt; grey badge; a Collection paused region.
11. **Settings window:** open **wintelefluxana** in the Start menu. Turn off one sensor and hide one panel, then *Apply*. Expected:
    both are gone from the dashboard. Turn them on again: the hidden panel has its history. Untick *Start with Windows*: the tray does not
    start at the next sign-in.
12. **Uninstall** with the page's command. Expected: WTFA removed, HWiNFO kept.

Two more runs, each on a PC or VM of its own:

- **Without HWiNFO:** choose *LibreHardwareMonitor*. Run it once with the PawnIO driver and once without. Expected: no HWiNFO page; the end lists the
  important sensors that are missing; *Not measured* in the tray menu gives the reason; the uninstaller lists PawnIO only when setup installed it.
- **Upgrade from 1.15.0** with some history, following [Upgrade from 1.x](../site/get-started.html). Expected: the 1.x dashboard keeps
  its history, the 2.0 dashboard starts at the upgrade, the tray opens the 2.0 one, the scheduled task is gone. Then *Going back* with the page's
  command.

## Results

| Date | Tester | Windows | WTFA | HWiNFO | Result | Issues found |
|---|---|---|---|---|---|---|
| (not yet run) | | | | | | |
