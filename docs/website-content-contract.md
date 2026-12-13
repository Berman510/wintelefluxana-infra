# Website content contract (version 1)

The contract between the application repository (`Berman510/wintelefluxana`), which owns released product
information, and this repository, which renders, validates, hosts and publishes the website. The application
publishes structured, website-ready text with each release; [`tools/site-sync`](../tools/site-sync/site_sync.py)
verifies it and renders it into the existing pages. Neither repository runs the other's code.

Status, 2026-12-13: **proposed**. This repository implements the consumer. No application release publishes the
files yet, so the sync reports "contract not adopted" and the content in `content/app/site-content.json` is
maintained here by hand, as before (see [website-content.md](website-content.md)).

## What the application publishes

Two files, committed in the application repository and therefore part of every release tag:

| File | Content |
|---|---|
| `website/manifest.json` | The list of website files with their sizes and SHA-256 hashes |
| `website/site-content.json` | The content itself (schema below) |

Optionally, the manifest also lists screenshots in `docs/images/*.png`, so changed screenshots are reported by
hash. They are not copied into the site automatically.

### `website/manifest.json`

```json
{
  "schema": "wtfa-website-manifest/1",
  "app_version": "1.13.0",
  "content_revision": 0,
  "files": [
    {"path": "website/site-content.json", "sha256": "<64 lowercase hex>", "size": 6120},
    {"path": "docs/images/install-wizard.png", "sha256": "<64 lowercase hex>", "size": 29384}
  ]
}
```

- `app_version` equals the release (`src/VERSION`), and `content_revision` is 0 at a release tag (see
  [documentation-only updates](#documentation-only-updates)).
- `files` must list `website/site-content.json`. Other entries may only be `docs/images/<lowercase name>.png`.
  No other paths, no duplicates, at most 64 entries.
- Limits: the content file at most 512 KiB, each image at most 5 MiB, 40 MiB in total, the manifest at most 64 KiB.
- Unknown keys are refused, so a later schema needs a new version string. The consumer then supports both
  versions before the producer switches.

### `website/site-content.json`

```json
{
  "schema": "wtfa-website-content/1",
  "app_version": "1.13.0",
  "roadmap": {
    "recent": ["**Choosing what the uninstaller removes** (1.12.0): ... ([uninstall options](/get-started.html#upgrade))."],
    "next":   ["**A local install next to an existing InfluxDB or Grafana** (planned for 1.13.0). ..."],
    "later":  ["Better dashboards for several PCs at once."]
  },
  "compatibility": {
    "pc":       [{"item": "AMD Ryzen CPU", "level": "ok", "label": "Tested on real hardware", "notes": "The author's gaming PC."}],
    "software": [{"item": "Windows 10, x64", "level": "none", "label": "Expected, untested", "notes": "..."}],
    "stack":    [{"item": "InfluxDB 2.x server", "level": "partial", "label": "Automated tests", "notes": "Tested with 2.10.1."}]
  }
}
```

The current website text in this format is [`content/app/site-content.json`](../content/app/site-content.json):
the starting point for the application's copy.

**Where each part appears:**

| Field | Rendered as |
|---|---|
| `roadmap.recent` | Roadmap, "Released now": the list after "Recently released" |
| `roadmap.next` | Roadmap, "Next up": a numbered list, in priority order; the introduction names `app_version` |
| `roadmap.later` | Roadmap, "Later": the list after "Agreed, not scheduled" |
| `compatibility.pc` / `.software` / `.stack` | Hardware compatibility: the three tables' rows |
| `app_version` | Every release version marker on the site (`data-release="version"`) |

**Rules for the text:**

- Write for the website's readers: first-time Windows users. Describe **released behavior only**, and say
  "planned" for planned work. The rules in [website-content.md](website-content.md#rules-for-site-content) apply.
- Each item is one line of text. Allowed inline markup: `**bold**`, `` `code` ``, and `[text](target)`.
  - Allowed link targets: site pages (`/get-started.html#upgrade`), anchors on the same page (`#v2`), and
    `https://github.com/Berman510/wintelefluxana/...`.
  - Everything else is escaped and shown as text. Raw HTML does not render.
  - Refused: other link targets, unbalanced or stray markup characters, line breaks, control characters,
    bidirectional overrides, empty items.
- `level` is one of `ok` (tested), `partial` (automated tests, or recorded or synthetic data) or `none`
  (untested or expected). `label` is the short visible status text, without links.
- Lists: 1 to 40 items. Tables: 1 to 60 rows. Each text field is at most 2,000 characters (items 200, labels 60).

## How the website consumes it

`.github/workflows/site-sync.yml` runs every 30 minutes (and by hand):

1. **Find the latest stable release.**
   - It reads the release list and takes the highest `vX.Y.Z` that is published, not a draft and not a
     prerelease.
   - GitHub's own "latest release" must agree; otherwise it stops.
   - Unreleased `master` commits are never read.
2. **Resolve and compare.** It resolves the tag to its exact commit. If the site is already synchronized to
   that commit and content reference, it stops: about 5 API calls and no downloads.
3. **Download and verify.**
   - It downloads `website/manifest.json` at that commit. If there is none, the contract is not adopted for that
     release, and the run reports it and stops.
   - It validates the manifest, downloads only the listed files at the same commit, and checks each size and
     SHA-256.
   - It validates the content strictly. Any failure stops the run with nothing written.
4. **Render and propose.** A second job re-validates the snapshot, then renders it with this repository's
   templates into the marked regions (`<!-- wtfa:generated NAME -->`). Only these paths may change:
   - `content/app-content.lock.json`
   - `content/app/manifest.json` and `content/app/site-content.json`
   - `site/index.html`, `site/roadmap.html` and `site/compatibility.html`

   It runs the site, content and secret checks, then opens or updates **one** pull request from the branch
   `content-sync/app`. A newer release replaces an older proposal in the same pull request.
5. **Review and publish.**
   - The owner runs CI on the branch, reviews the pull request and merges it.
   - Publishing stays the reviewed `operation=publish` run, from the committed pages.
   - The publish summary and the live smoke test record the application release, commit, manifest and content
     hashes the live pages were verified against (`content/app-content.lock.json` at the live revision).

**Verified, not just available.** `content/app-content.lock.json` records the release the website content is
verified against. That differs from the latest available release until a sync pull request is merged. The
version markers on the site show the verified version, never only the latest.

## Documentation-only updates

A wording fix after a release needs no new application build:

1. Commit the fix to `website/` on the application's default branch. It must describe the released version.
2. Tag that commit `content/vX.Y.Z-rN`: `X.Y.Z` is the current latest release, and `N` is 1, 2, ... The manifest
   says `"app_version": "X.Y.Z", "content_revision": N`.

The sync uses the highest revision for the latest release. The tag must point at a descendant of the release
commit: a tag on another line of history is refused. Revisions of older releases are ignored, and the next
release starts again at revision 0.

Application release workflows trigger on `v*` tags, so check that `content/*` tags start no build or release
there.

## Screenshots

- When the manifest lists screenshots, the pull request names each one whose hash changed, and says whether an
  identical image already has a privacy review here (`security/reviewed-images.json`, by exact SHA-256).
- Images are never copied into the site automatically.
- A changed screenshot is recaptured or copied by hand, reviewed for private details and recorded by hash, as
  before.

## Security boundaries

- **Source and authority.** One fixed source repository, read through GitHub's REST API with the read-only
  workflow token (only for its rate limit), at exact commit IDs. Requests to any other repository are refused.
- **Nothing executes.** Nothing from the application is run, imported or used as a template. The renderer
  and its templates are this repository's own code, reviewed here.
- **Permissions.**
  - The fetch job has `contents: read` only.
  - The proposing job has `contents: write` and `pull-requests: write`, and pushes only `content-sync/app`. It
    uses `--force-with-lease` against the head it read, and refuses to overwrite a head the sync did not write.
  - Neither job has AWS credentials, `id-token`, secrets or an environment.
  - Nothing merges or publishes.
- **Never touched by the sync:** workflows, IAM, Terraform and Terragrunt, scripts, the privacy page, and every
  other page and file outside the allow-list.

## Recovery and rollback

- **Bad content proposed:** close the pull request. The sync does not propose the same content again; the next
  release or content revision is proposed as usual.
- **Bad content merged but not published:** revert the merge commit. Lock, snapshot and pages go back together.
- **Bad content published:** revert, then publish the reverted commit as usual (`operation=publish`).
- **Go back to an older release's content:** run *Website content sync* by hand with `ref` set to a release
  tag such as `v1.12.3`. The pull request is labelled as pinned. A later scheduled run proposes the latest
  again, so close that pull request until the application is fixed, or pause the workflow
  (`gh workflow disable site-sync.yml`).
- **Sync broken:** disable the workflow. The pages keep working, and content can be maintained by hand: edit
  `content/app/site-content.json`, then run `python3 tools/site-sync/site_sync.py render`.

## Future: content-only automatic publication (not enabled)

A content-only publish could run when a sync pull request is merged and only allowed paths changed:
`content/app/*`, the lock, and the generated regions of the three pages, checked by comparing every other byte
of those pages. It would use the existing publisher role through the protected `production-publish`
environment, with its required reviewer. That keeps one approval click instead of a separate publish run.

Removing the approval would need the owner's explicit decision. It is not implemented.
