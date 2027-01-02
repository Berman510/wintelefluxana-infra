#!/usr/bin/env python3
"""Inventory and known-vulnerability check for every pinned component of CI and the deployment pipeline.

  check_dependencies.py --inventory
      security/components.json must match the pins actually in the repository: install-tools.sh downloads,
      every workflow `uses:` (full commit SHA plus a `# vX.Y.Z` comment), terraform_version, go-version,
      `go install|run PATH@VERSION`, every line of a Python requirements file (`==` and a sha256 hash), every provider in infra/*.tf and the lock file, every TFLint plugin. Any
      other command that downloads or runs code (pip, npm, curl, docker, `| sh`, Terragrunt hooks, local-exec...)
      must be listed in reviewed_fetches with a reason. No network. Part of the required validate check.

  check_dependencies.py [--binaries DIR ...] [--govulncheck PATH] [--summary FILE]
      Also, with current public data (weekly Security workflow, and pull requests that change pins):
      - each action's commit SHA must be what its upstream tag vX.Y.Z points at (git ls-remote).
      - each component's pinned version against every OSV advisory for its package, evaluated here following
        the OSV schema (SEMVER and ECOSYSTEM ranges, introduced/fixed/last_affected/limit events), united with
        OSV's own server-side version matching. The local evaluation exists because the server does not match
        versions for the GitHub Actions ecosystem. An advisory that cannot be evaluated (a GIT range without
        listed versions, an unknown event or range type, an unparseable version) is reported as UNKNOWN and
        fails like a match until it is reviewed: it is never treated as "not affected".
      - security/vulnerability-exceptions.json hides one reviewed advisory for one component until it expires.
      - newer upstream releases: a warning.
      - with --binaries and --govulncheck: govulncheck -mode=binary on each pinned Go binary. It reports each
        advisory at the precision it can establish: "symbol" (a vulnerable function is compiled into the binary),
        "package" or "module" (only the dependency version matches). Neither proves the vulnerable code is
        reachable with attacker-controlled input. Reported with IDs, severity and the fixed version; warnings,
        not failures, because only a new upstream release of the tool can fix them.
      Fails (exit 1) on an advisory affecting or possibly affecting a pinned version, an expired exception, an
      inventory or tag mismatch, or data that cannot be fetched or parsed (fail closed).

Only package names, versions and advisory IDs are sent to api.osv.dev; nothing from the repository or the site.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "security" / "components.json"
EXCEPTIONS = ROOT / "security" / "vulnerability-exceptions.json"
OSV_QUERY = "https://api.osv.dev/v1/query"
OSV_VULN = "https://api.osv.dev/v1/vulns/"
SOURCES = {"install-tools", "workflow-terraform", "workflow-go", "go-install", "terraform-provider",
           "tflint-plugin", "github-action", "pip-requirements"}
MAX_PAGES = 50

Post = Callable[[str, dict], dict]
Get = Callable[[str], dict]
LsRemote = Callable[[str, list[str]], str]


class Unknown(Exception):
    """An advisory, or a response, that cannot be evaluated reliably."""


def http_post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "wtfa-site-ci"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def http_get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "wtfa-site-ci"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def git_ls_remote(repo: str, patterns: list[str]) -> str:
    return subprocess.run(["git", "ls-remote", "--tags", f"https://github.com/{repo}.git", *patterns],
                          capture_output=True, text=True, encoding="utf-8", timeout=120, check=True).stdout


# ---------------------------------------------------------------- inventory against the repository

# Commands that download or run code from outside the repository. Kept deliberately simple: a match needs either
# an inventory entry (go install/run with a version) or a reviewed_fetches entry naming the file and the text.
EXEC_FETCH = re.compile(
    r"\b(?:pip3?\s+install|-m\s+pip\s+install|npm\s+(?:i|install|ci|exec)\b|npx\s|yarn\s+(?:add|dlx)|pnpm\s+(?:add|dlx)"
    r"|go\s+(?:install|get|run)\s|curl\s|wget\s|apt(?:-get)?\s+install|docker\s+(?:run|pull|build)\s|brew\s+install"
    r"|gem\s+install|cargo\s+install|uvx?\s|pipx\s|Invoke-WebRequest|Invoke-RestMethod|run_cmd|before_hook"
    r"|after_hook|error_hook|local-exec|remote-exec|data\s+\"external\")|\|\s*(?:sudo\s+)?(?:ba|z)?sh\b")
PY_PIN = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9][0-9A-Za-z.]*)((?:\s+--hash=sha256:[0-9a-f]{64})+)")
GO_PIN = re.compile(r"\bgo\s+(?:install|run)\s+([\w.-]+(?:/[\w.-]+)+)@(v?[\w.+-]+)")
USES = re.compile(r"^[ \t]*(?:-[ \t]*)?uses:[ \t]*['\"]?([^\s'\"#]+)['\"]?[ \t]*(?:#[ \t]*(\S+))?", re.M)


def discover(root: Path = ROOT) -> tuple[dict[str, dict], list[str]]:
    """Every pin in the repository, and anything that looks like an executable dependency but is not a pin."""
    pins: dict[str, dict] = {}
    problems: list[str] = []

    def add(name, version, where, sha=None, source=""):
        entry = pins.setdefault(name, {"versions": set(), "shas": set(), "where": set(), "source": source})
        entry["versions"].add(version)
        entry["where"].add(where)
        if sha:
            entry["shas"].add(sha)

    tools = (root / "scripts/ci/install-tools.sh").read_text(encoding="utf-8")
    for line in re.findall(r"^fetch\s.*$", tools, re.M):
        m = re.match(r"fetch (\S+) https://github\.com/[^/]+/[^/]+/releases/download/v?([^/]+)/", line)
        if m:
            add(m.group(1), m.group(2), "scripts/ci/install-tools.sh", source="install-tools")
        else:
            problems.append(f"scripts/ci/install-tools.sh: download not understood by the inventory: {line.strip()}")

    for wf in sorted((root / ".github/workflows").glob("*.y*ml")):
        text = wf.read_text(encoding="utf-8")
        rel = wf.relative_to(root).as_posix()
        for ref, comment in USES.findall(text):
            if ref.startswith("./"):
                continue
            m = re.fullmatch(r"([\w.-]+/[\w.-]+)(?:/[\w./-]+)?@([0-9a-f]{40})", ref)
            if not m:
                problems.append(f"{rel}: {ref} is not pinned to a full commit SHA of a repository action")
                continue
            version = re.fullmatch(r"v?(\d+(?:\.\d+){0,2})", comment or "")
            if not version:
                problems.append(f"{rel}: {ref} has no `# vX.Y.Z` version comment, so it cannot be checked "
                                f"against advisories or its upstream tag")
                continue
            add(m.group(1), version.group(1), rel, m.group(2), source="github-action")
        for version in re.findall(r"terraform_version:\s*['\"]?([^'\"\s]+)", text):
            add("terraform", version, rel, source="workflow-terraform")
        for version in re.findall(r"go-version:\s*['\"]?([^'\"\s]+)", text):
            add("go", version, rel, source="workflow-go")
        if "go-version-file" in text:
            problems.append(f"{rel}: go-version-file is not supported by the inventory; pin go-version")
        for path, version in GO_PIN.findall(text):
            add(path.rsplit("/", 1)[-1], version.lstrip("v"), rel, source="go-install")

    for req in sorted(root.rglob("requirements*.txt")):
        rel = req.relative_to(root).as_posix()
        if any(part.startswith(".") for part in req.relative_to(root).parts):
            continue
        for line in req.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = PY_PIN.fullmatch(line)
            if not m:
                problems.append(f"{rel}: every requirement needs an exact version and a sha256 hash, and nothing else: {line[:80]}")
                continue
            add(m.group(1), m.group(2), rel, source="pip-requirements")

    tf_files = sorted(p for p in (root / "infra").rglob("*.tf") if ".terraform" not in p.parts)
    for tf in tf_files:
        text = tf.read_text(encoding="utf-8")
        for block in re.findall(r"required_providers\s*\{((?:[^{}]|\{[^{}]*\})*)\}", text):
            for local, body in re.findall(r"([\w-]+)\s*=\s*\{([^}]*)\}", block):
                src = re.search(r'source\s*=\s*"([^"]+)"', body)
                ver = re.search(r'version\s*=\s*"([^"]+)"', body)
                name = "terraform-provider-" + (src.group(1).rsplit("/", 1)[-1] if src else local)
                add(name, ver.group(1) if ver else "unconstrained", tf.relative_to(root).as_posix(),
                    source="terraform-provider")
    lock = root / "infra/.terraform.lock.hcl"
    for addr, version in re.findall(r'provider "([^"]+)" \{\s*version\s*=\s*"([^"]+)"',
                                    lock.read_text(encoding="utf-8")):
        add("terraform-provider-" + addr.rsplit("/", 1)[-1], version, "infra/.terraform.lock.hcl",
            source="terraform-provider")

    tflint = (root / "infra/.tflint.hcl").read_text(encoding="utf-8")
    for name, body in re.findall(r'plugin "([\w-]+)" \{([^}]*)\}', tflint):
        if "source" not in body:
            continue                                     # bundled with TFLint (the terraform ruleset)
        ver = re.search(r'version\s*=\s*"([^"]+)"', body)
        add(f"tflint-ruleset-{name}", ver.group(1) if ver else "unconstrained", "infra/.tflint.hcl",
            source="tflint-plugin")
    return pins, problems


def executable_fetches(root: Path = ROOT) -> list[tuple[str, str]]:
    files = sorted((root / ".github/workflows").glob("*.y*ml")) + sorted((root / "scripts").rglob("*.sh"))
    files += sorted(p for p in root.rglob("*.hcl") if ".terraform" not in p.parts and p.name != ".terraform.lock.hcl")
    files += sorted(p for p in (root / "infra").rglob("*.tf") if ".terraform" not in p.parts)
    found = []
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith(("#", "//")) or not EXEC_FETCH.search(line):
                continue
            if GO_PIN.search(line):
                continue                                 # a versioned go install/run: inventoried as a component
            found.append((f.relative_to(root).as_posix(), line.strip()))
    return found


def load_doc(path: Path = INVENTORY) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_inventory(path: Path = INVENTORY) -> list[dict]:
    return load_doc(path)["components"]


def consistency_errors(components: list[dict], pins: dict[str, dict], problems: list[str] = (),
                       fetches: list[tuple[str, str]] = (), reviewed: list[dict] = ()) -> list[str]:
    errors = list(problems)
    names = [c["name"] for c in components]
    for dup in sorted({n for n in names if names.count(n) > 1}):
        errors.append(f"components.json lists {dup} more than once")
    for c in components:
        name = c["name"]
        for field in ("version", "source", "pinned_in", "integrity", "updates", "advisories", "upstream"):
            if not c.get(field):
                errors.append(f"components.json: {name} needs {field}")
        if c.get("source") not in SOURCES:
            errors.append(f"components.json: {name} has unknown source {c.get('source')!r}")
        if not isinstance(c.get("aws_credentials"), bool):
            errors.append(f"components.json: {name} must say whether it runs where AWS credentials are present")
        pin = pins.get(name)
        if not pin:
            errors.append(f"components.json lists {name}, which is not pinned anywhere (remove it)")
            continue
        if pin["versions"] != {c.get("version")}:
            errors.append(f"{name}: pinned as {', '.join(sorted(pin['versions']))} in "
                          f"{', '.join(sorted(pin['where']))}, components.json says {c.get('version')}")
        if c.get("source") == "github-action" and pin["shas"] != {c.get("sha")}:
            errors.append(f"{name}: workflows pin {', '.join(sorted(pin['shas']))}, components.json says {c.get('sha')}")
    for name in sorted(set(pins) - set(names)):
        errors.append(f"{name} is pinned in {', '.join(sorted(pins[name]['where']))} but missing from "
                      f"security/components.json (add it, with its advisory package)")
    used = set()
    for path, line in fetches:
        match = [i for i, r in enumerate(reviewed) if r.get("file") == path and r.get("contains", "\0") in line]
        if not match:
            errors.append(f"{path}: `{line[:100]}` downloads or runs outside code; pin and inventory it, or add a "
                          f"reviewed_fetches entry with the reason")
        used.update(match)
    for i, r in enumerate(reviewed):
        if not r.get("reason"):
            errors.append(f"components.json: reviewed_fetches entry for {r.get('file')} needs a reason")
        if i not in used:
            errors.append(f"components.json: reviewed_fetches entry {r.get('file')}: {r.get('contains')!r} no "
                          f"longer matches anything (remove it)")
    return errors


def inventory_errors(root: Path = ROOT) -> list[str]:
    doc = load_doc(root / "security/components.json")
    pins, problems = discover(root)
    return consistency_errors(doc["components"], pins, problems, executable_fetches(root),
                              doc.get("reviewed_fetches", []))


# ---------------------------------------------------------------- versions and OSV ranges (OSV schema 1.x)

VERSION_RE = re.compile(r"v?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")
MIN = ((-1,), 0, ())


def parse_version(v: str) -> tuple:
    m = VERSION_RE.fullmatch((v or "").strip())
    if not m:
        raise Unknown(f"version {v!r} cannot be compared")
    nums = tuple(int(x) for x in m.group(1).split("."))
    nums += (0,) * max(0, 6 - len(nums))
    pre = m.group(2)
    pre_key = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")) if pre else ()
    return nums, 0 if pre else 1, pre_key


def range_affects(rng: dict, version: str) -> bool:
    """One SEMVER or ECOSYSTEM range, as the OSV schema's evaluation algorithm defines it."""
    if not isinstance(rng, dict) or rng.get("type") not in ("SEMVER", "ECOSYSTEM"):
        raise Unknown(f"{(rng or {}).get('type')!r} range")
    events = rng.get("events")
    if not isinstance(events, list) or not events:
        raise Unknown("range without events")
    v = parse_version(version)
    ordered, limits = [], []
    for ev in events:
        if not isinstance(ev, dict) or len(ev) != 1:
            raise Unknown("malformed range event")
        kind, value = next(iter(ev.items()))
        if kind not in ("introduced", "fixed", "last_affected", "limit") or not isinstance(value, str):
            raise Unknown(f"range event {kind!r}")
        if kind == "limit":
            if value != "*":
                limits.append(parse_version(value))
            continue
        ordered.append((MIN if kind == "introduced" and value == "0" else parse_version(value), kind))
    if limits and not any(v < lim for lim in limits):
        return False
    affected = False
    for key, kind in sorted(ordered, key=lambda e: e[0]):
        if kind == "introduced" and (key == MIN or v >= key):
            affected = True
        elif kind == "fixed" and v >= key:
            affected = False
        elif kind == "last_affected" and v > key:
            affected = False
    return affected


def within_bound(version: str, bound: str) -> bool:
    """GitHub's last_known_affected_version_range such as '< 3.0.0' or '<= 3.28.2'."""
    m = re.fullmatch(r"\s*(<=?)\s*(v?[0-9][0-9A-Za-z.+-]*)\s*", bound)
    if not m:
        raise Unknown(f"bound {bound!r}")
    v, limit = parse_version(version), parse_version(m.group(2))
    return v <= limit if m.group(1) == "<=" else v < limit


def evaluate(vuln: dict, ecosystem: str, package: str, version: str) -> str:
    """'affected', 'not affected', or 'unknown: <reason>'. Never guesses 'not affected'."""
    if not isinstance(vuln, dict) or not isinstance(vuln.get("id"), str):
        raise Unknown("advisory without an id")
    if vuln.get("withdrawn"):
        return "not affected"
    entries = vuln.get("affected")
    if not isinstance(entries, list):
        return "unknown: no affected packages"
    same = (lambda a: a.lower() == package.lower()) if ecosystem == "GitHub Actions" else (lambda a: a == package)
    unknown = None
    for aff in entries:
        pkg = (aff or {}).get("package") or {}
        if pkg.get("ecosystem") != ecosystem or not same(pkg.get("name", "")):
            continue
        versions = aff.get("versions") or []
        if version in versions or f"v{version}" in versions:
            return "affected"
        ranges = aff.get("ranges") or []
        if not ranges and not versions:
            unknown = "no affected versions or ranges"
        bound = (aff.get("database_specific") or {}).get("last_known_affected_version_range")
        for rng in ranges:
            if (rng or {}).get("type") == "GIT" and versions:
                continue                     # OSV lists the released versions a GIT range covers: checked above
            try:
                if not range_affects(rng, version):
                    continue
                # GitHub advisories for a branch without a fix ("< 3.0.0") reach OSV as an open-ended range; the
                # bound is kept in database_specific. Without it every later major version would match.
                open_ended = not any("fixed" in e or "last_affected" in e or "limit" in e for e in rng["events"])
                if open_ended and bound and not within_bound(version, bound):
                    continue
                return "affected"
            except Unknown as exc:
                unknown = str(exc)
    return f"unknown: {unknown}" if unknown else "not affected"


def advisories_for(ecosystem: str, package: str, post: Post = http_post, version: str | None = None) -> list[dict]:
    body: dict = {"package": {"ecosystem": ecosystem, "name": package}}
    if version:
        body["version"] = version
    vulns: list[dict] = []
    for _ in range(MAX_PAGES):
        page = post(OSV_QUERY, body)
        if not isinstance(page, dict) or not isinstance(page.get("vulns", []), list):
            raise Unknown("malformed OSV response")
        for v in page.get("vulns", []):
            if not isinstance(v, dict) or not isinstance(v.get("id"), str):
                raise Unknown("malformed advisory in OSV response")
            vulns.append(v)
        token = page.get("next_page_token")
        if not token:
            return vulns
        if not isinstance(token, str):
            raise Unknown("malformed OSV page token")
        body["page_token"] = token
    raise Unknown(f"more than {MAX_PAGES} pages of advisories")


# ---------------------------------------------------------------- exceptions

def load_exceptions(path: Path = EXCEPTIONS) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8")).get("exceptions", [])


def exception_errors(exceptions: list[dict], today: dt.date | None) -> list[str]:
    """Structure always; expiry only when today is given (weekly), so a date passing never blocks a pull request."""
    errors = []
    for e in exceptions:
        for field in ("id", "component", "reason", "expires", "reviewed_by"):
            if not e.get(field):
                errors.append(f"vulnerability-exceptions.json: {e.get('id', '?')} needs {field}")
        try:
            expires = dt.date.fromisoformat(e.get("expires", ""))
        except ValueError:
            errors.append(f"vulnerability-exceptions.json: {e.get('id')} has no valid expires date")
            continue
        if today is None:
            continue
        if expires < today:
            errors.append(f"vulnerability-exceptions.json: the exception for {e['id']} ({e['component']}) "
                          f"expired on {expires}: fix it or review and renew the exception")
        elif (expires - today).days > 180:
            errors.append(f"vulnerability-exceptions.json: {e['id']} expires more than 180 days ahead")
    return errors


# ---------------------------------------------------------------- upstream tags (no API, no token)

def tag_prefix(c: dict) -> str:
    return c.get("tag_prefix", "v")


def latest_release(c: dict, ls: LsRemote = git_ls_remote) -> str | None:
    out = ls(c["upstream"], [])
    prefix = re.escape(tag_prefix(c))
    tags = [m.group(1) for m in re.finditer(rf"refs/tags/(?:{prefix})?(\d+\.\d+\.\d+)$", out, re.M)]
    return max(tags, key=parse_version) if tags else None


def action_tag_errors(components: list[dict], ls: LsRemote = git_ls_remote) -> list[str]:
    """Each pinned action SHA must be the commit its upstream version tag points at."""
    errors = []
    for c in components:
        if c.get("source") != "github-action":
            continue
        tag = f"refs/tags/{tag_prefix(c)}{c['version']}"
        try:
            # The peeled ref must be asked for by name: ls-remote patterns match whole ref names.
            refs = dict(line.split("\t")[::-1] for line in ls(c["upstream"], [tag, tag + "^{}"]).splitlines()
                        if "\t" in line)
        except Exception as exc:  # noqa: BLE001 - cannot verify: fail closed
            errors.append(f"{c['name']}: could not read upstream tags ({type(exc).__name__})")
            continue
        commit = refs.get(tag + "^{}") or refs.get(tag)       # annotated tags are peeled to their commit
        if not commit:
            errors.append(f"{c['name']}: upstream has no tag {tag.removeprefix('refs/tags/')}")
        elif commit != c.get("sha"):
            errors.append(f"{c['name']}: {c['sha']} is pinned as {tag.removeprefix('refs/tags/')}, but that tag "
                          f"points at {commit}")
    return errors


# ---------------------------------------------------------------- Go code compiled into the binaries

LEVELS = ("module", "package", "symbol")
SEVERITY_ORDER = ("CRITICAL", "HIGH", "MODERATE", "MEDIUM", "LOW", "not rated", "unknown")


def json_stream(text: str):
    dec, i = json.JSONDecoder(), 0
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            return
        obj, i = dec.raw_decode(text, i)
        yield obj


def run_govulncheck(tool: str, binary: Path) -> list[dict]:
    out = subprocess.run([tool, "-mode=binary", "-json", str(binary)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=900)
    if out.returncode != 0:
        raise Unknown(f"govulncheck exited {out.returncode}: {(out.stderr.strip().splitlines() or [''])[-1][:200]}")
    return list(json_stream(out.stdout))


def embedded_report(messages: list[dict]) -> dict:
    sbom = next((m["SBOM"] for m in messages if "SBOM" in m), None)
    if not sbom or not sbom.get("go_version"):
        raise Unknown("govulncheck found no Go build information")
    osv = {m["osv"]["id"]: m["osv"] for m in messages if "osv" in m}
    main_module = (sbom.get("modules") or [{}])[0].get("path")
    found: dict[str, dict] = {}
    for m in messages:
        if "finding" not in m:
            continue
        f = m["finding"]
        frame = (f.get("trace") or [{}])[0]
        level = "symbol" if frame.get("function") else "package" if frame.get("package") else "module"
        cur = found.get(f["osv"])
        if cur and LEVELS.index(cur["level"]) >= LEVELS.index(level):
            continue
        entry = osv.get(f["osv"], {})
        found[f["osv"]] = {"id": f["osv"], "level": level, "module": frame.get("module", "?"),
                           "version": frame.get("version", ""), "fixed": f.get("fixed_version") or "no fix",
                           "summary": entry.get("summary", ""), "aliases": entry.get("aliases", []),
                           "main_module": frame.get("module") == main_module}
    return {"go": sbom["go_version"].removeprefix("go"), "modules": len(sbom.get("modules", [])),
            "advisories": sorted(found.values(), key=lambda a: a["id"])}


def severity(aliases: list[str], get: Get, cache: dict) -> str:
    """GitHub's rating of the advisory, through its GHSA alias. The Go vulnerability database does not rate."""
    ghsa = [a for a in aliases if a.startswith("GHSA-")]
    if not ghsa:
        return "not rated"
    if ghsa[0] not in cache:
        try:
            cache[ghsa[0]] = ((get(OSV_VULN + ghsa[0]).get("database_specific") or {}).get("severity")
                              or "not rated").upper()
        except Exception:  # noqa: BLE001 - informational
            cache[ghsa[0]] = "unknown"
    return cache[ghsa[0]]


def find_binaries(dirs: list[str], components: list[dict]) -> dict[str, Path]:
    found = {}
    for d in dirs:
        for path in sorted(Path(d).rglob("*")):
            if not path.is_file():
                continue
            for c in components:
                if c.get("binary") and fnmatch.fnmatch(path.name, c["binary"]) and c["name"] not in found:
                    found[c["name"]] = path
    return found


# ---------------------------------------------------------------- run

def online(components: list[dict], exceptions: list[dict], today: dt.date, post: Post = http_post,
           ls: LsRemote = git_ls_remote, binaries: dict[str, Path] | None = None,
           scan: Callable[[Path], list[dict]] | None = None, get: Get = http_get):
    errors, warnings, rows, embedded = [], [], [], {}
    errors += [e for e in exception_errors(exceptions, today) if "expire" in e]
    errors += action_tag_errors(components, ls)
    excepted = {(e.get("component"), e.get("id")) for e in exceptions}
    seen_exceptions = set()
    for c in components:
        adv = c["advisories"]
        try:
            vulns = advisories_for(adv["ecosystem"], adv["package"], post)
            server = {v["id"] for v in advisories_for(adv["ecosystem"], adv["package"], post, c["version"])}
        except Exception as exc:  # noqa: BLE001 - any failure to fetch advisory data must fail the run
            errors.append(f"{c['name']}: could not fetch or parse advisories ({type(exc).__name__}: {exc}); "
                          f"failing closed")
            rows.append((c, "UNKNOWN: advisory data unavailable", "-"))
            continue
        verdicts = {}
        for v in vulns:
            try:
                verdicts[v["id"]] = evaluate(v, adv["ecosystem"], adv["package"], c["version"])
            except Unknown as exc:
                verdicts[v["id"]] = f"unknown: {exc}"
        for vid in server:                                  # OSV's own matching: authoritative where it works
            verdicts[vid] = "affected"
        status = []
        for vid, verdict in sorted(verdicts.items()):
            if verdict == "not affected":
                continue
            if (c["name"], vid) in excepted:
                seen_exceptions.add((c["name"], vid))
                status.append(f"excepted {vid}")
                continue
            if verdict == "affected":
                errors.append(f"{c['name']} {c['version']} is affected by {vid} (https://osv.dev/vulnerability/{vid})")
                status.append(vid)
            else:
                errors.append(f"{c['name']} {c['version']}: {vid} could not be evaluated ({verdict[9:]}); review it "
                              f"by hand and record an exception if it does not apply "
                              f"(https://osv.dev/vulnerability/{vid})")
                status.append(f"UNKNOWN {vid}")
        try:
            newest = latest_release(c, ls)
        except Exception as exc:  # noqa: BLE001 - informational only
            newest = None
            warnings.append(f"{c['name']}: could not list upstream releases ({type(exc).__name__})")
        if newest and parse_version(newest) > parse_version(c["version"]):
            warnings.append(f"{c['name']} {c['version']} is pinned; {newest} is released ({c['updates']})")
        rows.append((c, ", ".join(status) or "none", newest or "?"))
    for e in exceptions:
        if (e.get("component"), e.get("id")) not in seen_exceptions:
            warnings.append(f"vulnerability-exceptions.json: {e.get('id')} no longer affects {e.get('component')}; "
                            f"remove the exception")
    if binaries is not None:
        cache: dict = {}
        by_name = {c["name"]: c for c in components}
        for c in components:
            if c.get("binary") and c["name"] not in binaries:
                errors.append(f"{c['name']}: binary {c['binary']} not found, so its compiled-in code was not checked")
        for name, path in sorted(binaries.items()):
            try:
                report = embedded_report(scan(path))
            except Exception as exc:  # noqa: BLE001 - a scan that did not run is not a clean scan
                errors.append(f"{name}: govulncheck could not scan {path.name} ({type(exc).__name__}: {exc})")
                continue
            for a in report["advisories"]:
                if a["level"] == "symbol":
                    a["severity"] = severity(a["aliases"], get, cache)
            embedded[name] = report
            sym = [a for a in report["advisories"] if a["level"] == "symbol" and not a["main_module"]]
            if sym:
                worst = min((a["severity"] for a in sym), key=SEVERITY_ORDER.index)
                std = sum(a["module"] == "stdlib" for a in sym)
                creds = " (runs with AWS credentials)" if by_name[name]["aws_credentials"] else ""
                warnings.append(f"{name}{creds}: {len(sym)} advisories with a vulnerable function compiled in "
                                f"({std} in the Go {report['go']} standard library; highest GitHub severity "
                                f"{worst}). Not proven reachable; fixed only by a new {name} release. "
                                f"IDs and fixed versions in the job summary.")
    return errors, warnings, rows, embedded


def summary_markdown(rows, embedded, errors, warnings) -> str:
    out = ["## Pinned components: known vulnerabilities", "",
           "| Component | Pinned | Latest release | AWS credentials | Advisories affecting the pinned version |",
           "|---|---|---|---|---|"]
    for c, status, newest in rows:
        out.append(f"| {c['name']} | {c['version']} | {newest} | {'yes' if c['aws_credentials'] else 'no'} | {status} |")
    if embedded:
        out += ["", "### Go code compiled into the binaries (govulncheck, binary mode)", "",
                "*symbol*: a vulnerable function is compiled into the binary. *package* / *module*: only the "
                "dependency version matches. Neither proves the code is reachable with attacker input. Advisories "
                "on the tool's own module are covered by the table above (its version is not recorded in the "
                "binary). Only a new release of the tool fixes these.", "",
                "| Binary | Go | Modules | symbol | package | module |", "|---|---|---|---|---|---|"]
        for name, r in sorted(embedded.items()):
            count = {lv: sum(a["level"] == lv and not a["main_module"] for a in r["advisories"]) for lv in LEVELS}
            out.append(f"| {name} | {r['go']} | {r['modules']} | {count['symbol']} | {count['package']} | "
                       f"{count['module']} |")
        for name, r in sorted(embedded.items()):
            sym = [a for a in r["advisories"] if a["level"] == "symbol" and not a["main_module"]]
            if not sym:
                continue
            out += ["", f"<details><summary>{name}: {len(sym)} with a vulnerable function compiled in</summary>", "",
                    "| Advisory | Severity | Module | Version | Fixed in | Summary |", "|---|---|---|---|---|---|"]
            for a in sorted(sym, key=lambda a: (SEVERITY_ORDER.index(a["severity"]), a["id"])):
                summary = a["summary"].replace("|", "/")[:90]
                out.append(f"| [{a['id']}](https://pkg.go.dev/vuln/{a['id']}) | {a['severity']} | {a['module']} | "
                           f"{a['version']} | {a['fixed']} | {summary} |")
            out += ["", "</details>"]
    if errors:
        out += ["", "### Failures", ""] + [f"- {e}" for e in errors]
    if warnings:
        out += ["", "### Warnings", ""] + [f"- {w}" for w in warnings]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--inventory", "--offline", action="store_true", dest="inventory",
                   help="inventory consistency only, no network")
    p.add_argument("--binaries", nargs="*", help="directories holding the installed binaries")
    p.add_argument("--govulncheck", help="govulncheck executable, to scan the binaries")
    p.add_argument("--summary", help="append a Markdown summary to this file (GITHUB_STEP_SUMMARY)")
    a = p.parse_args(argv)
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    components = load_inventory()
    errors = inventory_errors()
    exceptions = load_exceptions()
    errors += exception_errors(exceptions, None)
    if a.inventory:
        for e in errors:
            print(f"::error::{e}" if gha else e, file=sys.stderr)
        if not errors:
            print(f"security/components.json matches the {len(components)} pinned components; no unreviewed "
                  f"downloads.")
        return 1 if errors else 0
    if a.binaries is not None and not a.govulncheck:
        p.error("--binaries needs --govulncheck")
    binaries = find_binaries(a.binaries, components) if a.binaries is not None else None
    on_errors, warnings, rows, embedded = online(
        components, exceptions, dt.date.today(), binaries=binaries,
        scan=lambda path: run_govulncheck(a.govulncheck, path))
    errors += on_errors
    for c, status, newest in rows:
        print(f"{c['name']:40} {c['version']:10} latest {newest:10} advisories: {status}")
    for name, r in sorted(embedded.items()):
        count = {lv: sum(x["level"] == lv and not x["main_module"] for x in r["advisories"]) for lv in LEVELS}
        print(f"{name:40} Go {r['go']}: {r['modules']} modules; advisories by evidence: "
              f"symbol {count['symbol']}, package {count['package']}, module {count['module']}")
    for w in warnings:
        print(f"::warning::{w}" if gha else f"warning: {w}")
    for e in errors:
        print(f"::error::{e}" if gha else f"error: {e}", file=sys.stderr)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as fh:
            fh.write(summary_markdown(rows, embedded, errors, warnings))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
