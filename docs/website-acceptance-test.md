# Clean-install acceptance test for the website

Checks that a newcomer can install WTFA using only the website's
[Get started](../site/get-started.html) page, on a PC that has never had it. Run it after changing Get started
and at each application release that changes the installer.

**Status:** not yet performed. The pages were checked against the v1.11.0 source, and the wizard screenshots
come from the released wizard code (`tools/wizard-capture/`), but no clean install has been done by following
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
3. **Open PowerShell as administrator** (step 2): the title starts with "Administrator:"; `.\install.ps1`
   starts the wizard.
4. **Wizard** (step 3): the questions and options match the screenshots and their order. Choose
   *Install InfluxDB + Grafana on this PC*, keep 30 days and No, keep the default sign-in, tick *Gaming panels*,
   keep the tray, choose a case display, then *Install*.
5. **HWiNFO** (step 4): the installer offers to install HWiNFO through WinGet; HWiNFO's own installer shows its
   license; the settings offer matches the page; HWiNFO starts.
6. **Finish** (step 5): note the exit code (`$LASTEXITCODE`) and the Done block. Expected: `0`, and the lines
   the page lists. The tray icon appears (possibly under the ^ arrow), blue at first, then green.
7. **Open the dashboard** (step 6): double-click the tray icon. Expected: Grafana opens on the PC dashboard
   without signing in; Collector & pipeline health shows OK, coverage near 100%, zero dropped writes.
8. **First session** (step 7): turn on PresentMon support in HWiNFO and restart the service as the page says,
   play a game for 10 to 15 minutes, set Last 15 minutes. Expected: Overview and Gaming rows show the game.
9. **Restart the PC.** Expected: HWiNFO starts at sign-in, the tray turns green, the dashboard opens, and an
   "off or asleep" region marks the restart.
10. **Pause and resume** from the tray. Expected: UAC prompt; grey badge; a Collection paused region.
11. **Uninstall** with the page's command. Expected: WTFA removed, HWiNFO kept.

## Results

| Date | Tester | Windows | WTFA | HWiNFO | Result | Issues found |
|---|---|---|---|---|---|---|
| (not yet run) | | | | | | |
