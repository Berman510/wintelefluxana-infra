"""Which guides the website publishes (docs/website-content-contract.md, "Documentation pages"). Standard library only.

The application's content.json lists its documents in `docs` as {path, title}. An entry with an optional `site`
object, {"group": ..., "description": ...}, is published at /docs/<name>.html, in the order of the list. One without
is not. The application therefore adds a guide by adding one entry.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

GROUPS = ("Set up", "Use", "Analyze", "Reference", "Releases")
GUIDE_PATH = re.compile(r"^docs/([a-z0-9](?:[a-z0-9.-]{0,80}[a-z0-9])?)\.md$")
# No control characters, line or paragraph separators, or bidirectional overrides (line feed and tab are allowed here;
# one-line fields refuse the line feed separately).
TEXT_CHARS = re.compile("^[^\\x00-\\x08\\x0b-\\x1f\\x7f\\u2028\\u2029\\u202a-\\u202e\\u2066-\\u2069]*$")

# TEMPORARY. Used only for a package whose content.json has no `site` field at all, which is the case up to and
# including wintelefluxana 2.1.2. Delete this list (and the release-note rule below) once the application publishes a
# release whose content.json has the fields; until then it decides what the website shows.
TEMPORARY_DEFAULT: tuple[tuple[str, str, str], ...] = (
    ("docs/installation.md", "Set up", "Requirements, the installer and its options, upgrades, moving to a server and uninstalling."),
    ("docs/features.md", "Use", "Everything wintelefluxana records and shows, area by area."),
    ("docs/dashboard.md", "Use", "The full dashboard row by row, the case display and how to read a crash."),
    ("docs/canvas-dashboard.md", "Use", "The overview that draws your PC, with live values and a status."),
    ("docs/tray.md", "Use", "The notification area icon: its menu, pause, benchmarks, updates and diagnostics."),
    ("docs/customization.md", "Set up", "Adapt the generated configuration, sensors and dashboard to your PC."),
    ("docs/alerting.md", "Use", "Optional Grafana alerts for driver faults, hardware errors and temperatures."),
    ("docs/troubleshooting.md", "Use", "Symptoms and their fixes, from a stopped installer to missing sensors."),
    ("docs/benchmarks.md", "Analyze", "Named, timed runs to compare frame rate and telemetry before and after a change."),
    ("docs/incidents.md", "Analyze", "Collect what was recorded around a crash, freeze or reboot into one report."),
    ("docs/annotations.md", "Analyze", "Markers for what changed on the PC, next to crashes and sensor data."),
    ("docs/performance.md", "Reference", "What recording costs in CPU, memory and disk, as measured."),
    ("docs/operations.md", "Reference", "Buffering, collector health, supported setups, verification and known limitations."),
    ("docs/security.md", "Reference", "What runs with which rights, secrets, network, privacy and release verification."),
)
RELEASE_NOTES = re.compile(r"^docs/release-notes-(\d+)\.(\d+)\.(\d+)\.md$")


class DocsError(Exception):
    pass


@dataclass(frozen=True)
class Guide:
    path: str          # docs/<name>.md in the application repository
    name: str          # <name>, and the page is /docs/<name>.html
    title: str
    group: str
    description: str


def line(value, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\n" in value or not TEXT_CHARS.match(value):
        raise DocsError(f"{what}: must be one line of 1..{limit} characters, without control characters")
    return value.strip()


def guide(entry: dict, group, description, what: str) -> Guide:
    path = entry.get("path")
    m = GUIDE_PATH.match(path) if isinstance(path, str) else None
    if not m or ".." in path or m.group(1) == "index":
        raise DocsError(f"{what}: only docs/<name>.md with a lowercase name (not index) can be published, not {path!r}")
    if group not in GROUPS:
        raise DocsError(f"{what}: site.group must be one of {', '.join(GROUPS)}")
    return Guide(path, m.group(1), line(entry.get("title"), f"{what}: title", 80), group,
                 line(description, f"{what}: site.description", 200))


def temporary_default(docs: list[dict]) -> list[Guide]:
    by_path = {d["path"]: d for d in docs}
    found = [guide(by_path[p], group, text, f"docs list ({p})") for p, group, text in TEMPORARY_DEFAULT if p in by_path]
    notes = sorted((tuple(int(x) for x in m.groups()), p) for p in by_path if (m := RELEASE_NOTES.match(p)))
    found += [guide(by_path[p], "Releases", f"What changed in {'.'.join(map(str, v))}.", f"docs list ({p})")
              for v, p in reversed(notes)]
    return found


def select(content: dict) -> tuple[list[Guide], bool]:
    """(the guides to publish, ordered by group and then by list order; whether the temporary default list was used)."""
    docs = content.get("docs")
    if docs is None:
        return [], False
    if not isinstance(docs, list) or len(docs) > 200 or not all(isinstance(d, dict) and isinstance(d.get("path"), str) for d in docs):
        raise DocsError("docs: must be a list of at most 200 objects with a path")
    paths = [d["path"] for d in docs]
    if len(paths) != len(set(paths)):
        raise DocsError("docs: a path is listed twice")
    listed = [(i, d) for i, d in enumerate(docs) if "site" in d]
    if listed:
        guides = []
        for i, d in listed:
            site = d["site"]
            if not isinstance(site, dict):
                raise DocsError(f"docs[{i}].site: must be an object with group and description")
            guides.append(guide(d, site.get("group"), site.get("description"), f"docs[{i}]"))
        temporary = False
    else:
        guides, temporary = temporary_default(docs), True
    titles = [g.title.casefold() for g in guides]
    if len(titles) != len(set(titles)):
        raise DocsError("docs: two published guides have the same title")
    return sorted(guides, key=lambda g: GROUPS.index(g.group)), temporary
