# Website redesign: checklist and decisions

State file for the `redesign/website` branch (worktree `wtfa-site-redesign`). Nothing here is pushed, merged or published.

## Rules
- Facts come from the application at tag v2.1.1 (`git -C <app checkout> show v2.1.1:<file>`). Nothing invented.
- No Terraform, IAM, DNS or deploy workflow changes. No analytics, cookies, third-party files or inline scripts/styles (CSP).
- Every anchor in `tests/fixtures/site-anchors.json` keeps working.
- Shared parts (head, header, breadcrumbs, contents, previous/next, footer, sitemap) come from `tools/site-pages/pages.py`; never edit inside `wtfa:shared` regions.

## Checklist
- [x] Inventory: pages, images, release assets, content sync, tests; baseline screenshots
- [x] Shared page generator, stylesheet, script
- [x] Responsive images and crops, reviewed-images entries
- [x] Homepage
- [x] Download page; version sync covers it
- [x] Get started and Configuration
- [x] Features, Dashboards, Hardware health
- [x] Benchmarking, Investigating failures, Guides
- [x] How it works (outage test, overhead), FAQ, Troubleshooting, Compatibility, Glossary, Roadmap, Privacy
- [x] Compare, About
- [x] Tests, docs, site checks
- [x] Visual QA: all viewports, Edge and Firefox; two review passes; first-time visitor critique
- [x] Lighthouse
- [x] Report

## Decisions
1. Hero and product showcase are one tabbed viewer that starts on the Canvas overview, so the same picture is not shown twice.
2. Canvas pictures are the application's own preview with example data; every use says so.
3. Homepage case study: two real GPU driver resets in Red Dead Redemption 2 (5 December 2026). The RTX 5090 undervolt story is not
   used: the four Steel Nomad sessions kept on the PC have different lengths (101, 512, 315, 114 s), include menus and loading, have no
   frame capture, and record neither a score nor the voltage curve, so they are not a before/after. Nothing corroborates 14,671.
4. The MSI has no version-free download address. The download page links the exact release file, and the content sync updates it.
   Between an application release and the next site publish the button therefore serves the previous version, so "Newest release on GitHub"
   sits next to it. `releases/latest/download/` cannot be used yet: it needs the same file name in every release. Follow-up for the application:
   attach `wintelefluxana.msi` and `wintelefluxana.msi.sha256` to each release, as it already does for `wintelefluxana.zip`. Once a release has them,
   point the button and the checksum link at `releases/latest/download/wintelefluxana.msi` and `.msi.sha256`; no publish is then needed for the button.
   The current way needs `site/download.html` in the sync's allow-list, including two lines of `.github/workflows/site-sync.yml`.
5. Pages stay flat (`guide-*.html`): the checker, smoke test and statistics key pages by file name.
6. No interactive telemetry demo: no exported, sanitized time series exists, and making one needs access to a personal database.

## Corrected facts
- Homepage: "Setup does not make the Canvas overview; one command does" was true for 2.1.0. Since 2.1.1 setup makes it and it opens first.
- Setup folder: with the Windows installer it is `C:\Program Files\wintelefluxana-setup`, not `...\wintelefluxana\setup`. One-line commands do not run on such a PC.
- A new install without `-SensorSource` does not get the 1.x plugin; only `-SensorSource ''` or a 1.x profile does.
- Case display and redacted profile commands lacked required parameters.

## Results (31 December 2026)
- 352 unit tests pass (1 skipped: needs branch master). `check-site.py` and `content_scan.py` report no problems. gitleaks is not installed on this PC.
- Edge and Firefox: menus, tabs, back and forward, deep links, screenshot viewer, phone menu, no JavaScript, and no sideways scrolling on 24 pages at six sizes.
- Lighthouse 13.9.1, phone, local preview: performance 97 to 100, accessibility 100, best practices 96 to 100, SEO 92 (its robots.txt request is blocked by the CSP).
- Fact check against v2.1.1 (17 findings, all fixed) and a first-time visitor critique (main findings fixed).

## Follow-ups
- Application: version-free `wintelefluxana.msi` in each release; documentation still says localhost:3000 opens the PC dashboard.
- Missing material: before and after undervolt runs, a temperature trend over weeks, overhead and frame-rate cost of 2.x, tests on Radeon and laptops.
- Owner: approve the pictures marked `agent`; open the HWiNFO, MSI and Guru3D links by hand (they refuse automated requests); set the privacy page's date when publishing.
- Configuration page: its first table changes layout on phones when the script loads (layout shift 0.109).
- Critique points left open: long homepage chart pictures, amount of 1.x material, server facts spread over several pages.
