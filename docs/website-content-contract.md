# Website content contract

How product information reaches the website without anyone rewriting pages after each release.

- **The application repository** (`Berman510/wintelefluxana`) owns released product information and publishes
  it with every release.
- **This repository** verifies it, renders it into its own pages with its own templates, and hosts and
  publishes the site.

Neither repository runs the other's code or holds credentials for it.

The producer side is the application's `docs/website-content.md` (application PR #52). The consumer side is
[`tools/site-sync`](../tools/site-sync/site_sync.py) and [`.github/workflows/site-sync.yml`](../.github/workflows/site-sync.yml).

Status, 2026-12-13: both sides are **proposed, not merged**. Releases before 1.13.0 publish nothing: the sync
reports "no website content assets" and changes nothing. Until then, the content in
[`content/app/content.json`](../content/app/content.json) is maintained here by hand.

## What a release publishes

From 1.13.0, three release assets, built by the application's release workflow:

| Asset | Content |
|---|---|
| `website-content-X.Y.Z.manifest.json` | Identity, source commit, content schema, the archive's hash and every file's path, hash, size and media type, screenshot provenance and review state, documentation base URL |
| `website-content-X.Y.Z.zip` | Under `website-content/`: `content.json`, `content.schema.json`, `derived.json`, `README.md`, `LICENSE`, the docs and screenshots `content.json` names. Nothing else |
| `website-content-X.Y.Z.zip.sha256` | `<sha256>  website-content-X.Y.Z.zip` |

The manifest and the ZIP carry the release's build-provenance attestation.

`content.json` (content schema 1) holds the application's product facts, each with a source quote that its CI
checks against the code. This site renders two sections from it, in this shape:

```json
{
  "schema": 1,
  "roadmap": {
    "recent": [{"text": "**Choosing what the uninstaller removes** (1.12.0): ...", "source": {"file": "docs/roadmap.md", "quote": "..."}}],
    "next":   [{"text": "...", "source": {"file": "docs/roadmap.md", "quote": "..."}}],
    "later":  [{"text": "...", "source": {"file": "docs/roadmap.md", "quote": "..."}}]
  },
  "compatibility": {
    "pc":       [{"item": "AMD Ryzen CPU", "level": "ok", "label": "Tested on real hardware", "notes": "...", "source": {"file": "docs/operations.md", "quote": "..."}}],
    "software": [],
    "stack":    []
  }
}
```

| Field | Rendered as |
|---|---|
| `roadmap.recent` | Roadmap, "Released now": the list after "Recently released" |
| `roadmap.next` | Roadmap, "Next up": a numbered list in priority order; the introduction names the release |
| `roadmap.later` | Roadmap, "Later": the list after "Agreed, not scheduled" |
| `compatibility.pc` / `.software` / `.stack` | Hardware compatibility: the three tables' rows |
| the manifest's `appVersion` | Every release version marker on the site (`data-release="version"`) |
| `docs`, and the files it names | The Documentation pages, `/docs/` (next section) |

**Rules for those sections:**

- **Items.** A list item is a string, or an object with `text` (other fields such as `source` are allowed and
  not rendered). Lists hold 1 to 40 items and tables 1 to 60 rows.
- **Text.** One line, at most 2,000 characters (items 200, labels 60). Write for first-time Windows users:
  released behaviour only, and planned work said to be planned.
- **Inline markup.** Only `**bold**`, `` `code` `` and `[text](target)`.
  - Allowed targets: application docs (`docs/x.md#anchor` or `README.md#anchor`), rendered against
    `documentation.baseUrl` so they point at the documented release; `https://github.com/Berman510/wintelefluxana/...`;
    and, for content maintained here, site paths (`/get-started.html#upgrade`) and `#anchors`.
  - Raw HTML is escaped and shows as text.
  - Refused: other targets, unbalanced or stray markup, line breaks, control characters, bidirectional
    overrides, empty items.
- **Compatibility levels.** `level` is `ok` (tested), `partial` (automated tests, or recorded or synthetic
  data) or `none` (untested or expected). `label` is the short visible status text, without links.
- **Additive changes.** New fields and sections keep the content schema number, so they are accepted and
  ignored here. A renamed, removed or re-typed field means a new schema number, which this renderer refuses
  until it supports it.

## Documentation pages

The application's guides are the only source of `/docs/`: one page per published guide, `/docs/<name>.html` for
`docs/<name>.md`, and a start page `/docs/index.html`.

### Which guides: `docs[].site`

`content.json` already lists the application's documents in `docs`. An entry with a `site` object is published:

```json
{
  "docs": [
    {"path": "docs/installation.md", "title": "Installation",
     "site": {"group": "Set up", "description": "Requirements, the installer and its options, upgrades and uninstalling."}},
    {"path": "docs/roadmap.md", "title": "Roadmap"}
  ]
}
```

| Field | Rules |
|---|---|
| `path` | For a published guide: `docs/<name>.md`, `<name>` in lowercase letters, digits, `.` and `-`, not `index`; the file is in the archive |
| `title` | One line, at most 80 characters, unique among the published guides: the side list, previous/next and the page title |
| `site.group` | `Set up`, `Use`, `Analyze`, `Reference` or `Releases` |
| `site.description` | One line, at most 200 characters here (the application's schema allows 160): the start page, under the page's heading, and its meta description |

- Pages are ordered by group, then by the order of the list.
- Adding a guide means adding one entry. Removing the entry (or its `site`) removes the page, and links to it go back
  to GitHub.
- The application's `website/content.schema.json` must allow `site` before a release can carry it; application PR 129
  adds it.
- **Temporary default.** While no entry of a package has `site` (every release up to 2.1.2), the list is
  `TEMPORARY_DEFAULT` in [`tools/site-docs/docs_list.py`](../tools/site-docs/docs_list.py), plus every release note in
  `docs`. As soon as one entry has `site`, only entries with `site` are published. Delete the default once a release
  has the fields.
- A list that publishes nothing while the site has Documentation pages is refused: the last good pages stay.

### What a page is made of

The Markdown is verified like everything else and is still untrusted input
([`tools/site-docs`](../tools/site-docs/docs_markdown.py)):

- Parsed by `markdown-it-py`, pinned with hashes ([`requirements.txt`](../tools/site-docs/requirements.txt)), raw HTML
  off. Every tag and attribute is written by this repository from a fixed list of elements; anything else stops the run.
  UTF-8, no control characters or bidirectional overrides, at most 1 MiB a guide.
- Headings get GitHub's anchors, so `#anchor` links keep working. (Exceptions: `main` and `site-menu`, which the page
  itself uses, become `main-section` and `site-menu-section`.)
- Tables are labelled, keyboard-scrollable regions; code blocks are focusable; GitHub alerts (`> [!NOTE]` and the
  others) become callouts.
- **Links.** To a published guide: the site's page. To another file of the application repository: GitHub at the
  release tag. Outside: `https` to `github.com`, `www.hwinfo.com`, `pawnio.eu`, `semver.org` or `cli.github.com`; any
  other address shows as text and is reported in the pull request. To allow another host, add it to `LINK_HOSTS` in
  `docs_site.py` in a reviewed change.
- **Example addresses.** The site publishes no private or loopback address (`scripts/content_scan.py`). On the pages,
  `192.168.1.10` reads `influx.example.lan`; `127.0.0.1` reads `localhost` in a URL or before a port, and "the numeric
  loopback address" elsewhere. Any other private address stops the run: change the guide.
- **Navigation that only GitHub needs** is left out of the page, so the Markdown can keep it:
  - a paragraph that is only the link "Back to the README", directly under the title (the breadcrumbs replace it). A
    line that holds other links or text stays.
  - a contents list before the first section whose items are only links to headings of the same page, nested ones
    included, with a label directly above it ("Contents", "Table of contents", "In this guide", "In this document" or
    "On this page"), also when the label is a heading over nothing but that list. "On this page" replaces it, so a page
    with fewer than three sections, which has none, keeps its list.
- **Pictures.** A guide's picture is shown only when the site already has a file with the same bytes (SHA-256) and a
  review of it in `security/reviewed-images.json`; a WebP copy of the same size is used when there is one. Otherwise
  the page links to the picture on GitHub and the pull request says so. To publish one: copy the PNG from the
  application release to `site/assets/img/` (as `doc-<name>.png` when only the guides use it), make its WebP copies,
  look at every file and record it, then run `site_sync.py render`. The sync removes a `doc-*` file and its review
  entry once no page shows it; it never adds or changes an entry.
- **Links from the other pages.** A link to `github.com/.../blob/master/docs/<guide>.md` on a hand-written page becomes
  a link to the site's page when that guide is published (and goes back when it no longer is). The privacy page is
  never touched.

The stored Markdown (`content/app/docs/`, byte for byte, checked against the manifest's hashes) makes the pages
reproducible: `site_sync.py render --check`, part of CI, fails when a page does not match its source.

## How the website consumes it

`.github/workflows/site-sync.yml` runs every 30 minutes (and by hand):

1. **Which release.**
   - The highest `vX.Y.Z` release that is published, not a draft and not a prerelease. GitHub's own "latest
     release" must agree; otherwise the run stops.
   - Unreleased `master` commits are never read.
   - The tag is resolved to its exact commit. If the lock already records that release and content release, and
     the stored Markdown matches the published list, the run stops: 3 API requests and no downloads.
2. **Download.** The three assets, from `https://github.com/Berman510/wintelefluxana/releases/download/<tag>/` only.
   - **Missing assets:** a release without the manifest asset means the contract is not adopted for it
     (before 1.13.0); the run reports that and stops.
   - **Size:** each download must have the size the release lists, and every file has a size limit.
   - **No token:** none is sent to the download host.
3. **Verify.** Everything below must hold, or the run stops with nothing written and the last good content
   kept:
   - `gh attestation verify --repo Berman510/wintelefluxana --signer-workflow
     Berman510/wintelefluxana/.github/workflows/release.yml` passes for the ZIP and for the manifest, on the exact
     downloaded bytes.
   - The manifest says: `schema` 1, `kind` `wintelefluxana-website-content`, a known `contentSchema`, `appVersion`
     and `tag` of this release, `contentRevision` 0, and `sourceCommit` equal to the tag's commit.
   - The ZIP's SHA-256 equals `archive.sha256` and the `.sha256` asset.
   - The ZIP holds exactly the listed files under `website-content/`:
     - nothing extra, and no `..`, absolute paths, links, executables, directories or encryption;
     - each file's size and SHA-256 match.

     It is read in memory and never extracted to disk.
   - `content.json` has the two sections in the shape above, its `docs` list is valid, and every published guide is
     in the archive.
4. **Render and propose.** A second job installs the pinned parser (hash-checked wheels), re-validates the snapshot
   (manifest, `content.json` and the guides), renders it with this repository's templates into the marked regions
   (`<!-- wtfa:generated NAME -->`) and the Documentation pages, and refuses any change outside these paths:
   - `content/app-content.lock.json`;
   - `content/app/manifest.json`, `content/app/content.json` and `content/app/docs/*.md`;
   - `site/*.html` except the privacy and error pages (generated regions, version and installer links, links to
     guides), `site/docs/*.html` and `site/sitemap.xml`;
   - deleting `site/assets/img/doc-*` pictures no page shows, with their entries in `security/reviewed-images.json`.

   The pull request lists the guides added, changed and removed.

   It runs the render, version, site and content checks, then opens or updates **one** pull request from
   `content-sync/app`. A newer release replaces an older proposal in the same pull request.
5. **Review and publish.**
   - The owner starts CI on the branch, reviews the pull request and merges it.
   - Publishing stays the reviewed `operation=publish` run, from committed pages: nothing fetches a release
     during a deployment.
   - The publish summary shows the lock. The live smoke test prints the release, source commit and archive hash
     the live revision was verified against.

**Verified, not just available.** `content/app-content.lock.json` records the release, source commit, content
release and revision, content schema, and the manifest, archive and `content.json` hashes. The version markers
show that verified release. `check_release_version.py` reports it next to the latest available release, which
differs until a sync pull request is merged.

## Documentation-only updates (proposed; needs the owner's agreement)

The application proposes a content-only release, `website-vX.Y.Z-rN`, so a wording fix needs no application
build. Its rules:

- It carries the same three assets with `contentRevision` N and the same `appVersion` and `tag`.
- It is allowed only if nothing under `src/` changed since `vX.Y.Z`.
- It is marked as a prerelease, so it never becomes "latest".

The consumer already supports it:

- It uses the highest N for the latest stable release, and ignores revisions of other releases.
- It requires `sourceCommit` to descend from the release commit (GitHub's compare API).
- It checks the same attestation and hashes.

The application's release workflow does not trigger on tags.

## Screenshots

- The manifest lists each screenshot's hash, provenance and review state.
- The sync pull request names every screenshot whose hash changed since the verified snapshot, and says
  whether an identical image already has a privacy review here (`security/reviewed-images.json`, by exact
  SHA-256).
- Images are never copied into the site automatically. A changed one is copied or recaptured, reviewed and
  recorded by hash by hand.
- No screenshot is described as owner-approved unless its review says so.

## Security boundaries

- **Fixed source.** One fixed source repository and download prefix. Requests to anything else are refused.
- **Attestation.** The release's build attestation, checked against the application's release workflow.
- **Nothing executes.** Nothing from the application is run, imported, evaluated or used as a template (the guides
  are parsed as Markdown with raw HTML off).
  `content.schema.json` is not executed either: the renderer has its own strict checks.
- **Fetch job permissions:** `contents: read`. Its token is used only for the API rate limit and
  `gh attestation verify`.
- **Proposing job permissions:** `contents: write` and `pull-requests: write`. It pushes only
  `content-sync/app`, with `--force-with-lease` against the head it read, and never over a head the sync did not
  write.
- **Third-party code in that job:** `markdown-it-py` and `mdurl` only, as wheels pinned by SHA-256, installed with
  `--no-deps` into a temporary virtual environment (`security/components.json`).
- **Neither job** has AWS credentials, `id-token`, secrets or an environment. Nothing merges or publishes.
- **Never touched by the sync:** workflows, IAM, Terraform and Terragrunt, scripts, tools, the privacy page,
  and every file outside the allow-list.

## Recovery and rollback

- **Bad content proposed:** close the pull request. The same content is not proposed again; the next release
  or revision is.
- **Merged, not yet published:** revert the merge commit. Lock, snapshot and pages go back together.
- **Published:** revert, then publish the reverted commit (`operation=publish`).
- **Use an older release's content:** run *Website content sync* by hand with `ref` set to a release tag. The
  pull request says it is pinned. Scheduled runs propose the latest again, so close those pull requests or
  disable the workflow (`gh workflow disable site-sync.yml`) until the application is fixed.
- **The sync itself breaks:** disable the workflow. The pages keep working, and the content can be maintained
  by hand: edit `content/app/content.json`, then run `python3 tools/site-sync/site_sync.py render` (add
  `--version X.Y.Z` when the pages are checked against another release).

## Future: content-only automatic publication (not enabled)

A content-only publish could follow the merge of a sync pull request whose changes are all in the allow-list
and inside the generated regions. It would use the existing publisher role through the protected
`production-publish` environment and its required reviewer, so one approval replaces a separate publish run.
Publishing without that approval would need the owner's explicit decision. It is not implemented.
