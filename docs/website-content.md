# Website content: sources and release checklist

The website (`site/`) explains the application in
[Berman510/wintelefluxana](https://github.com/Berman510/wintelefluxana). The application repository is the
authority for every technical detail. The pages summarize it for first-time visitors and link to its docs
for depth. This file says which application files each page depends on, and what to check when the
application ships a release.

The application releases often, so the parts of the site that change with most releases come from the
application repository through a versioned content contract ([website-content-contract.md](website-content-contract.md)):
the application publishes website-ready text with each release, and `tools/site-sync` verifies it and renders
it into marked regions of the pages. Everything else is still written here and checked with the checklist
below. There is no build step for the site itself: the rendered pages are committed, so every published
revision is exact, reviewable static HTML.

The parts every page shares (head, header, breadcrumbs, contents list, previous and next, footer) and `sitemap.xml` are written by
[`tools/site-pages/pages.py`](../tools/site-pages/pages.py) into `<!-- wtfa:shared ... -->` regions. To add a page, list it there with its title
and description, create the file, and run the script; `--check` runs in the tests. Text outside the regions is edited by hand.
`tools/site-pages/images.py` makes the crops and smaller copies of the pictures, and `tools/site-pages/preview.py` serves the site
locally with the production headers.

## Who owns what

| Content | Owner | Where |
|---|---|---|
| Recently released, Next up, Later (roadmap) | Application | `website/content.json` in the application repository, published as an attested release asset; rendered into `site/roadmap.html` |
| Compatibility tables | Application | the same file; rendered into `site/compatibility.html` |
| The release version shown on the site | Application release, once verified | `content/app-content.lock.json`; every `data-release="version"` marker |
| Install journey, explanations, FAQ, troubleshooting, dashboards, benchmarking, failure guide, glossary | This repository (summarizing the application docs, source map below) | `site/*.html` |
| Screenshots | Application images, reviewed here by exact hash | `site/assets/img`, `security/reviewed-images.json` |
| Privacy policy, hosting, statistics, Search Console verification, operations, design | This repository | `site/privacy.html`, `docs/`, `site/assets` |

Until the application publishes the contract files, the application-owned content lives in
`content/app/content.json` here and is edited by hand: change the file, run
`python3 tools/site-sync/site_sync.py render` (add `--version X.Y.Z` once the pages are checked against
another release; it re-renders the regions, records the new hash and sets the version markers), then `python3 scripts/check_release_version.py --offline`. Never edit inside
`<!-- wtfa:generated ... -->` regions directly: CI compares them with the content file.

## Rules for site content

- **Released behavior only.** Describe the latest *published* release, never `master` of the application
  (it can contain merged but unreleased features). Read the files at the release tag:
  `git -C <app checkout> show vX.Y.Z:docs/installation.md`.
- **Nothing invented.** No performance numbers, test results, counts, testimonials or comparisons that the
  application's docs do not record. Measurements keep their context, for example "on the author's PC".
- **Planned is labelled planned.** Today that includes Linux and, for the 2.0 collector, the classification of PCIe link
  recoveries (only the 1.x plugin has it).
- **Two sensor sources, one per PC.** HWiNFO is the default and recommended. LibreHardwareMonitor is the option without
  HWiNFO: wherever a page offers it, it also says that it can give fewer sensors.
- **1.x and 2.0 are told apart.** Overhead, memory and disk numbers were measured with 1.x and say so until the application
  records 2.0 ones. A picture of the 1.x dashboard or of the console questions says so in its caption. Commands name the source
  (`-SensorSource`), so the reader sees which program supplies the readings.
- **Third-party licensing stays visible.** HWiNFO64 is licensed separately by REALiX and never bundled; HWiNFO Free
  publishes shared memory for up to 12 hours per session, HWiNFO Pro without a limit. PawnIO is a separate, optional driver with its
  own license, installed only if the user agrees.
- **Funding links point only at the live GitHub Sponsors profile** (`https://github.com/sponsors/Berman510`); no other payment links.
- **Commands are copied, not retyped.** Take them character for character from the application docs.
- **Screenshots are real and unaltered.** They come from `docs/images/` in the application repository, or,
  for the console questions of `install.ps1`, from the released wizard code captured with [`tools/wizard-capture/`](../tools/wizard-capture/README.md)
  (a console capture of the real prompts, never a drawn mock-up), or, for the setup and settings windows,
  from the released `wintelefluxana.exe`, or from the owner's own live dashboard captured
  in kiosk mode (so the dashboard title with the PC name is hidden) and cropped to whole rows, with the date range in the caption. The pages show a WebP copy (quality 90) and
  link to the original PNG at full resolution. Check every new screenshot for hostnames, usernames, IP
  addresses, paths, serial numbers, tokens and URLs before adding it, and record it in
  `security/reviewed-images.json`.
- **Tested, expected, planned.** Say which: "tested on real hardware" only for what the application's
  verification table records; "expected" for supported but untested; "planned" for roadmap items. Never claim
  the website's own walkthrough was tested before [website-acceptance-test.md](website-acceptance-test.md) has a result.
- **Beginners first.** Explain a term on first use or link the [glossary](../site/glossary.html); lead with the
  local install; keep advanced options (flags, servers, service management) in clearly marked reference
  sections.
- **One source of truth.** When a page and the application docs disagree, fix the page to match the released
  behaviour and propose the doc fix as an application pull request; never keep two conflicting versions.
- **Names.** The product is WTFA; release files, scripts, folders and the Windows service are `wintelefluxana`.

## Source map

| Page | Depends on (application repository) |
|---|---|
| `index.html` | `README.md`, `docs/features.md`, `docs/dashboard.md` (collector-health outage test), `docs/performance.md` (overhead numbers), `docs/installation.md` (local vs server), `docs/security.md`, `.github/SECURITY.md`, `.github/CONTRIBUTING.md`, `.github/ISSUE_TEMPLATE/*`, `docs/images/*` |
| `features.html` | `docs/features.md`, `docs/sensor-choices.md`, `README.md`, `docs/benchmarks.md`, `docs/incidents.md`, `docs/annotations.md`, `docs/dashboard.md`, `docs/alerting.md`, `docs/operations.md`, `docs/tray.md`, `docs/installation.md`, `docs/security.md` |
| `how-it-works.html` | `README.md`, `docs/operations.md`, `docs/installation.md`, `docs/security.md`, `docs/tray.md`, `docs/performance.md`, `docs/alerting.md`, `docs/benchmarks.md`, `src/dependencies.json`, `src/install.ps1`, `src/uninstall.ps1`, `src/scripts/Uninstall.psm1`, `src/setup-influxdb.ps1`, `src/scripts/New-TelegrafConfig.ps1`, `src/scripts/EventLog.psm1`, `src/scripts/Watch-ConfigChanges.ps1`, `src/scripts/pcie_health.star`, `src/scripts/CollectorInstall.psm1`, `src/scripts/Install-LocalStack.ps1`, `docs/data-model.md` |
| `get-started.html` | `docs/release-notes-2.0.0.md` (upgrade from 1.x, going back), `src/app/Wtf.Wizard/*` (setup and settings windows: page order, titles and labels), `src/scripts/Install-Wizard.ps1` and `src/scripts/Wtf.Tui.psm1` (console questions and their screenshots: recapture with `tools/wizard-capture/` when they change), `src/scripts/Install-LocalStack.ps1` (Grafana sign-in), `README.md` (download and verify commands), `docs/installation.md`, `docs/security.md`, `docs/tray.md`, `docs/troubleshooting.md`, `docs/performance.md`, `src/get.ps1`, `src/install.ps1`, `src/uninstall.ps1`, `src/scripts/Uninstall.psm1`, `src/scripts/Start-Tray.ps1`, `src/scripts/Tray.psm1`, `src/scripts/Set-Collection.ps1`, `src/scripts/Get-HwinfoStatus.ps1`, `src/scripts/HWiNFO.Setup.psm1` |
| `configuration.html` | `docs/tray.md`, `docs/installation.md`, `docs/sensor-choices.md`, `docs/security.md`, `docs/operations.md`, `docs/performance.md`, `docs/canvas-dashboard.md`, `src/app/Wtf.Wizard/*`, `src/install.ps1`, `src/scripts/Set-Collection.ps1`, `src/scripts/Start-Tray.ps1` |
| `download.html` | `README.md`, `docs/installation.md`, `docs/security.md`, `docs/tray.md`, `docs/release-notes-*.md`, `src/get.ps1` |
| `hardware-health.html` | `docs/alerting.md`, `docs/dashboard.md`, `docs/canvas-dashboard.md`, `src/scripts/New-GrafanaAlerts.ps1` |
| `guides.html` | `docs/benchmarks.md`, `docs/incidents.md` |
| `guide-gaming-crash.html` | `docs/incidents.md`, `docs/dashboard.md`, `docs/tray.md`, `src/scripts/Get-IncidentReport.ps1` |
| `guide-gpu-undervolt.html` | `docs/benchmarks.md`, `docs/annotations.md`, `src/scripts/Compare-Benchmark.ps1`, `src/scripts/Benchmark.psm1` |
| `guide-bottleneck.html` | `docs/dashboard.md`, `src/scripts/New-SensorDashboard.ps1` |
| `guide-cooling.html` | `docs/dashboard.md`, `docs/benchmarks.md`, `docs/annotations.md` |
| `comparison.html` | `docs/features.md`, `docs/performance.md` (and the other tools' own pages, linked in the text: check them once a year) |
| `about.html` | `README.md`, `LICENSE`, `.github/SECURITY.md`, `.github/CONTRIBUTING.md`, `.github/ISSUE_TEMPLATE/*` |
| `dashboards.html` | `docs/dashboard.md`, `docs/canvas-dashboard.md`, `src/scripts/New-CanvasDashboard.ps1`, `docs/screenshots.md`, `docs/customization.md`, `docs/alerting.md`, `docs/annotations.md`, `docs/sensor-choices.md`, `src/scripts/New-SensorDashboard.ps1`, `src/scripts/New-Dashboard.ps1`, `src/scripts/DashboardKit.psm1`, `src/scripts/New-CaseDisplayDashboard.ps1`, `src/scripts/Register-CaseDisplay.ps1`, `src/scripts/New-GrafanaAlerts.ps1` |
| `benchmarking.html` | `docs/benchmarks.md`, `docs/performance.md`, `docs/annotations.md`, `docs/tray.md`, `src/scripts/Start-Benchmark.ps1`, `src/scripts/Stop-Benchmark.ps1`, `src/scripts/Compare-Benchmark.ps1`, `src/scripts/Benchmark.psm1`, `src/scripts/FrameCapture.psm1` |
| `faq.html` | `README.md`, `docs/release-notes-2.0.0.md`, `docs/installation.md` (HWiNFO Free or Pro, the collector and its sources, local install), `docs/operations.md` (supported setups, verification, known limitations), `docs/security.md` (network, privacy), `docs/tray.md` (updates, diagnostics export), `docs/performance.md`, `docs/benchmarks.md`, `docs/roadmap.md` |
| `troubleshooting.html` | `docs/troubleshooting.md`, `docs/installation.md` (exit codes, local install, uninstall), `docs/tray.md`, `src/scripts/Get-HwinfoStatus.ps1`, `src/scripts/Install-Wizard.ps1` (URL validation message), `src/uninstall.ps1` (exit codes) |
| `glossary.html` | `docs/dashboard.md`, `docs/incidents.md`, `docs/operations.md`, `docs/installation.md`, `docs/benchmarks.md` |
| `compatibility.html` | `docs/operations.md` (supported setups, what has been verified), `docs/features.md` |
| `roadmap.html` | `docs/roadmap.md` (Next up, Later, scope), `docs/release-notes-2.0.0.md` |
| `investigating-failures.html` | `docs/incidents.md`, `docs/tray.md` (exporting diagnostics), `src/scripts/Export-Diagnostics.ps1`, `docs/annotations.md`, `docs/dashboard.md`, `docs/operations.md`, `docs/alerting.md`, `docs/troubleshooting.md`, `src/scripts/Get-IncidentReport.ps1`, `src/scripts/Incident.psm1` |

Links into the application docs point at `blob/master/...`. A link's `#anchor` must exist in `master`'s
version of the file (GitHub lowercases the heading, turns spaces into hyphens and drops other punctuation).

## The installer link

The Windows installer's file name contains its version, so `download.html` links to one exact release. The content sync updates the
link, but visitors get it only when the site is published again; until then "Newest release on GitHub" next to the button leads to the new one.
Publish soon after every release, at once after a security fix. When the application attaches `wintelefluxana.msi` and
`wintelefluxana.msi.sha256` to its releases, link to `releases/latest/download/` instead and this step goes away.

## When the application publishes a release

**Website content sync** (`.github/workflows/site-sync.yml`, every 30 minutes) checks the latest stable
release. When that release publishes website content (from 1.13.0), the sync opens or updates the pull request from
`content-sync/app` with the rendered regions and the new verified version (details and recovery:
[website-content-contract.md](website-content-contract.md)). When it does not, the run says so and changes
nothing.

**Site release version** (`.github/workflows/release-version.yml`, daily) stays until the sync has proposed
content from a real release. It is not a required check. It fails, and GitHub emails you, when the version the
site is verified against (`content/app-content.lock.json`) is older than the latest release. It also lists the
pages to review: the application files changed between the two releases (GitHub's public compare API, no token),
matched against the source map above. `python3 scripts/check_release_version.py --changes OLD NEW` prints the
same list on demand. Keep the table's format (one page per row, paths and `*` patterns in backticks): the
script reads it.

For a sync pull request, review the rendered regions, then apply steps 2 and 3 below to the pages outside them.
Without one, update by hand:

1. Read the release notes and diff the docs: `git -C <app checkout> diff vOLD vNEW --stat -- README.md docs src/VERSION`.
2. For each changed application file, update the pages that depend on it (table above). Typical triggers:
   - a new or renamed installer parameter, script, tray menu item or default: `get-started.html`, `configuration.html`, `how-it-works.html`;
   - a new dashboard row or screenshot: `dashboards.html` and, if it is the Overview row, `index.html`;
   - benchmark or incident report changes: `benchmarking.html`, `investigating-failures.html`;
   - a changed setup question or default: new pictures of the setup window, or of the console questions (`tools/wizard-capture/`), and update `get-started.html`;
   - a changed limitation, tested version or verification result: `faq.html`, `compatibility.html`;
   - a changed roadmap: `roadmap.html`;
   - a feature becoming available (for example the PCIe recovery classification in 2.0): every page that says it is planned
     (`git grep -n -i planned site/`), and the requirements on `index.html` and `get-started.html`.
3. New screenshots: copy the PNG from `docs/images/`, create the WebP copy, run `tools/site-pages/images.py` and `pages.py`, check it for identifying
   information, and use explicit `width`/`height` (see the existing `figure.shot` markup).
4. Update `content/app/content.json` and run `python3 tools/site-sync/site_sync.py render --version X.Y.Z`;
   it also sets the version markers. Only bump the version once every page is checked against that release.
5. `python3 scripts/check-site.py` and `python3 -m unittest discover -s tests`, then open a pull request.
   Publishing stays the usual reviewed `operation=publish` run.

## Social card

`site/assets/social-card.png` (1200 × 630) shows the logo, the tagline and the Canvas overview with example data. It is
a screenshot of `tools/site-pages/social-card.html` at 1200 × 630; take it again if the branding or the Canvas
overview changes, and update its entry in `security/reviewed-images.json`. Every page's `og:image` points at it.
