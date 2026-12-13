# Website and infrastructure roadmap

What is planned for the WTFA website (`site/`) and the infrastructure that serves it. The application has its
own roadmap, which is the authority for the product:
[Berman510/wintelefluxana docs/roadmap.md](https://github.com/Berman510/wintelefluxana/blob/master/docs/roadmap.md).
The site's [roadmap page](../site/roadmap.html) summarizes it for visitors; this file does not repeat it.

How this file is kept:

- **Now** is the work in progress. **Next** is ordered by priority. **Later** is agreed, not scheduled.
  **Future** holds ideas that need a decision or data first. **Ongoing** is routine work that never finishes.
- Finished items are removed in the pull request that finishes them; the pull request is the record.
- Constraints for every item: static HTML/CSS/JavaScript on S3 and CloudFront; no CMS, backend, runtime
  framework or mandatory external service; no analytics scripts, visitor tracking or application telemetry
  (aggregate statistics only, as in [website-statistics.md](website-statistics.md) and the
  [privacy page](../site/privacy.html)); no new AWS resources for content work; content follows
  [website-content.md](website-content.md) (released behaviour only, nothing invented).

Last updated: 2026-12-12.

## Now

- **Privacy-preserving website statistics** (this pull request): evaluation of what CloudFront already
  provides, a privacy page that separates hosting metrics, aggregate statistics, visitor tracking and
  application telemetry, and a daily totals workflow that stays off until the owner approves its read-only
  role ([website-statistics.md](website-statistics.md)).

## Next

1. **Clean-install acceptance test.** Run [website-acceptance-test.md](website-acceptance-test.md) on a clean
   Windows 11 machine or VM, following only the website, and fix whatever it finds. Not done yet: the author's
   PC already has WTFA installed.
2. **App documentation fixes** found by the v1.11.0 content review, as application pull requests (listed in
   that pull request): commit-charge advice, "No anomaly found" wording, change-tracking privacy scope, the
   hard-coded attestation version, `http://` examples and the wizard's `http://` default, the wizard calling
   the server option "recommended", the performance guide's figures and step 3, stale roadmap entries, a way to
   reset the local Grafana password. Once released, update the pages that depend on them.
3. **Owner review of the wizard screenshots.** They are console captures of the released wizard
   (`tools/wizard-capture/`), recorded as agent-reviewed; the owner confirms or replaces them.
4. **Website statistics, owner decisions:** approve or decline the read-only `wtfa-site-github-stats` role
   (it can read every CloudWatch metric in us-east-1, not only the site's); if approved, create it and run the
   workflow once. Start the monthly console exports either way, and decide on Search Console (HTML tag).
5. **Website content contract adoption** ([website-content-contract.md](website-content-contract.md)): the
   application attaches the attested `website-content-X.Y.Z` assets to its releases (application PR #52, from 1.13.0); the
   owner enables pull request creation for workflows, and the first sync pull request is reviewed against the
   release. Then retire the daily *Site release version* reminder, and move further high-churn content into the
   contract one region at a time (uninstall options, troubleshooting exit codes, FAQ answers about versions),
   each only after its rendered output is verified equal to the current page.
6. **Accessibility pass with assistive technology:** a screen reader run (NVDA) through Get started and the
   help pages, in addition to the automated axe checks.

## Later

- **Case studies from real WTFA recordings**, each with its own data, screenshots and limits, nothing staged
  beyond what the page says:
  - a crash investigation from first symptom to incident report;
  - a cooling comparison (before/after benchmark sessions around a fan curve or cooler change);
  - hardware power telemetry (GPU power, connector current with a WireView Pro II).
- **Hardware compatibility reports from users** on the compatibility page, once reports arrive through the
  hardware compatibility issue template; each entry links its report.
- **FPS impact** on the FAQ and Get started pages once the application measures it (its roadmap, Later).
- **Screenshots of a fresh install's first minutes** (tray first states, the HWiNFO prompts, a short Overview).
  The first-session example on Get started is a real hour from the owner's dashboard (2026-12-11, RDR2).

## Future

- **Project statistics** (releases, contributors, reported hardware), only from public sources such as GitHub's
  API at build time or by hand, never from visitor tracking. Needs a decision on whether they help visitors.
- **Translations**, if there is demand; the application itself is English-only today.
- **Search across the help pages**, only if it can stay a static, local index with no external service.

## Ongoing

- **Content verification** at every application release: the checklist in
  [website-content.md](website-content.md#when-the-application-publishes-a-release), including the help pages.
- **Security scanning and maintenance:** the scheduled security workflow, pinned tool and action updates,
  Trivy exceptions reviewed before they expire ([security-scanning.md](security-scanning.md)).
- **Reviewed images:** every published image recorded in `security/reviewed-images.json`; owner confirmation
  of agent-reviewed images.
- **Infrastructure hygiene:** Terraform and provider updates in their own pull requests, IAM policy reviews,
  cost checks ([operations.md](operations.md)). No new AWS resources for content work.
- **Accessibility and layout checks** on every content change: keyboard, contrast, 360 to 2560 px widths.
