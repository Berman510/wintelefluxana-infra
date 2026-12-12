#!/usr/bin/env python3
"""Inventory and known-vulnerability check for every pinned component of CI and the deployment pipeline.

  check_dependencies.py --offline
      security/components.json must match the pins actually in the repository (install-tools.sh, workflow
      `uses:` lines and terraform_version, infra/versions.tf, the lock file, infra/.tflint.hcl). No network.
      Part of the required validate check.

  check_dependencies.py [--binaries DIR ...] [--summary FILE]
      Also, with current public advisory data (weekly Security workflow):
      - every component's pinned version against all OSV advisories for its package (GitHub Security
        Advisories, the Go vulnerability database, Hackage). Version ranges are evaluated here: the OSV API
        does not match versions for the GitHub Actions ecosystem, so a query by version silently misses them.
      - security/vulnerability-exceptions.json: an exception hides one advisory for one component until it
        expires; an expired exception fails.
      - newer upstream releases (git tags, no API): a warning, not a failure.
      - with --binaries: the Go toolchain and modules compiled into each pinned binary, and how many published
        advisories name them. Informational: module-level matches overstate (most are in code the tool never
        calls) and only the upstream project can rebuild; act on them by updating the tool.
      Fails (exit 1) on an advisory affecting a pinned version, an expired exception, an inventory mismatch,
      or advisory data that cannot be fetched (fail closed).

Only package names and versions are sent to api.osv.dev; nothing from the repository or the site.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import mmap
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
OSV_BATCH = "https://api.osv.dev/v1/querybatch"
SOURCES = {"install-tools", "workflow-terraform", "terraform-provider", "tflint-plugin", "github-action"}

Post = Callable[[str, dict], dict]


def http_post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "wtfa-site-ci"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


# ---------------------------------------------------------------- inventory against the repository

def actual_pins(root: Path = ROOT) -> dict[str, dict]:
    pins: dict[str, dict] = {}

    def add(name, version, where, sha=None, source=""):
        entry = pins.setdefault(name, {"versions": set(), "shas": set(), "where": set(), "source": source})
        entry["versions"].add(version)
        entry["where"].add(where)
        if sha:
            entry["shas"].add(sha)

    tools = (root / "scripts/ci/install-tools.sh").read_text(encoding="utf-8")
    for name, version in re.findall(r"^fetch (\S+) https://github\.com/[^/]+/[^/]+/releases/download/v?([^/]+)/",
                                    tools, re.M):
        add(name, version, "scripts/ci/install-tools.sh", source="install-tools")
    for wf in sorted((root / ".github/workflows").glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        rel = wf.relative_to(root).as_posix()
        for repo, sha, version in re.findall(
                r"uses:\s*([\w.-]+/[\w.-]+)(?:/[\w./-]+)?@([0-9a-f]{40})\s*#\s*v?(\d+(?:\.\d+)*)", text):
            add(repo, version, rel, sha, source="github-action")
        for line in re.findall(r"^\s*(?:-\s*)?uses:\s*['\"]?([^\s'\"]+)", text, re.M):
            if not re.search(r"@[0-9a-f]{40}$", line) and not line.startswith("./"):
                add(line, "unpinned", rel, source="github-action")
        for version in re.findall(r"terraform_version:\s*'([^']+)'", text):
            add("terraform", version, rel, source="workflow-terraform")
    versions_tf = (root / "infra/versions.tf").read_text(encoding="utf-8")
    m = re.search(r'aws\s*=\s*\{[^}]*version\s*=\s*"([^"]+)"', versions_tf)
    if m:
        add("terraform-provider-aws", m.group(1), "infra/versions.tf", source="terraform-provider")
    lock = (root / "infra/.terraform.lock.hcl").read_text(encoding="utf-8")
    m = re.search(r'provider "registry\.terraform\.io/hashicorp/aws" \{\s*version\s*=\s*"([^"]+)"', lock)
    if m:
        add("terraform-provider-aws", m.group(1), "infra/.terraform.lock.hcl", source="terraform-provider")
    tflint = (root / "infra/.tflint.hcl").read_text(encoding="utf-8")
    m = re.search(r'plugin "aws" \{[^}]*version\s*=\s*"([^"]+)"', tflint, re.S)
    if m:
        add("tflint-ruleset-aws", m.group(1), "infra/.tflint.hcl", source="tflint-plugin")
    return pins


def load_inventory(path: Path = INVENTORY) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["components"]


def consistency_errors(components: list[dict], pins: dict[str, dict]) -> list[str]:
    errors = []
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
    return errors


# ---------------------------------------------------------------- versions and OSV ranges

def parse_version(v: str) -> tuple:
    v = v.strip().lstrip("vV").split("+", 1)[0]
    main, _, pre = v.partition("-")
    nums = tuple(int(x) if x.isdigit() else -1 for x in re.split(r"[.]", main))
    nums = nums + (0,) * (6 - len(nums))
    pre_key = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")) if pre else ()
    return nums, 0 if pre else 1, pre_key


def range_affects(events: list[dict], version: str) -> bool:
    def key(ev):
        kind, value = next(iter(ev.items()))
        return (parse_version("0") if value == "0" else parse_version(value), kind != "introduced")
    v = parse_version(version)
    status = False
    for ev in sorted(events, key=key):
        kind, value = next(iter(ev.items()))
        threshold = parse_version("0") if value == "0" else parse_version(value)
        if kind == "introduced":
            if v < threshold:
                break
            status = True
        elif kind == "fixed":
            if v < threshold:
                break
            status = False
        elif kind == "last_affected":
            if v <= threshold:
                break
            status = False
    return status


def affects(vuln: dict, ecosystem: str, package: str, version: str) -> bool:
    if vuln.get("withdrawn"):
        return False
    same = (lambda a: a.lower() == package.lower()) if ecosystem == "GitHub Actions" else (lambda a: a == package)
    for aff in vuln.get("affected", []):
        pkg = aff.get("package", {})
        if pkg.get("ecosystem") != ecosystem or not same(pkg.get("name", "")):
            continue
        if any(parse_version(x) == parse_version(version) for x in aff.get("versions", [])):
            return True
        bound = (aff.get("database_specific") or {}).get("last_known_affected_version_range", "")
        for rng in aff.get("ranges", []):
            if rng.get("type") not in ("SEMVER", "ECOSYSTEM"):
                continue
            events = rng.get("events", [])
            if not range_affects(events, version):
                continue
            # GitHub advisories for a branch without a fix ("< 3.0.0") reach OSV as an open-ended range; the
            # bound is kept in database_specific. Without it every later major version would match.
            open_ended = not any("fixed" in e or "last_affected" in e for e in events)
            if open_ended and not within_bound(version, bound):
                continue
            return True
    return False


def within_bound(version: str, bound: str) -> bool:
    """last_known_affected_version_range such as '< 3.0.0' or '<= 3.28.2'; no bound means affected."""
    m = re.fullmatch(r"\s*(<=?)\s*v?([0-9][0-9A-Za-z.+-]*)\s*", bound or "")
    if not m:
        return True
    v, limit = parse_version(version), parse_version(m.group(2))
    return v <= limit if m.group(1) == "<=" else v < limit


def advisories_for(ecosystem: str, package: str, post: Post = http_post) -> list[dict]:
    body: dict = {"package": {"ecosystem": ecosystem, "name": package}}
    vulns: list[dict] = []
    while True:
        page = post(OSV_QUERY, body)
        vulns += page.get("vulns", [])
        token = page.get("next_page_token")
        if not token:
            return vulns
        body["page_token"] = token


# ---------------------------------------------------------------- exceptions

def load_exceptions(path: Path = EXCEPTIONS) -> list[dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc.get("exceptions", [])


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


# ---------------------------------------------------------------- upstream releases (no API, no token)

def latest_release(repo: str) -> str | None:
    out = subprocess.run(["git", "ls-remote", "--tags", "--refs", f"https://github.com/{repo}.git"],
                         capture_output=True, text=True, timeout=120, check=True).stdout
    tags = [m.group(1) for m in re.finditer(r"refs/tags/v?(\d+\.\d+\.\d+)$", out, re.M)]
    return max(tags, key=parse_version) if tags else None


# ---------------------------------------------------------------- Go build information in binaries

BUILDINFO_MAGIC = b"\xff Go buildinf:"


def _varint(buf, i):
    value = shift = 0
    while True:
        b = buf[i]
        i += 1
        value |= (b & 0x7F) << shift
        if b < 0x80:
            return value, i
        shift += 7


def go_buildinfo(path: Path) -> dict | None:
    """The Go version and module list embedded by the Go 1.18+ linker (what `go version -m` prints)."""
    with open(path, "rb") as fh:
        try:
            mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            return None
        with mm:
            at = mm.find(BUILDINFO_MAGIC)
            if at < 0 or not mm[at + 15] & 0x2:          # only the inline (Go 1.18+) format
                return None
            i = at + 32
            n, i = _varint(mm, i)
            go_version = mm[i:i + n].decode()
            i += n
            n, i = _varint(mm, i)
            mod = mm[i:i + n].decode("utf-8", "replace")
    if len(mod) >= 33 and mod[-17] == "\n":
        mod = mod[16:-16]
    deps, main = {}, None
    for line in mod.splitlines():
        parts = line.split("\t")
        if parts[0] == "mod" and len(parts) >= 3:
            main = (parts[1], parts[2])
        elif parts[0] == "dep" and len(parts) >= 3:
            deps[parts[1]] = parts[2]
        elif parts[0] == "=>" and len(parts) >= 3 and deps:
            deps[list(deps)[-1]] = parts[2]                # replacement applies to the previous dep
    return {"go": go_version.removeprefix("go"), "main": main, "deps": deps}


def embedded_counts(info: dict, post: Post = http_post) -> tuple[int, int]:
    queries = [{"package": {"ecosystem": "Go", "name": "stdlib"}, "version": info["go"]}]
    queries += [{"package": {"ecosystem": "Go", "name": p}, "version": v.lstrip("v")}
                for p, v in sorted(info["deps"].items()) if not v.startswith("v0.0.0-")]
    ids_std, ids_dep = set(), set()
    for start in range(0, len(queries), 500):
        chunk = queries[start:start + 500]
        res = post(OSV_BATCH, {"queries": chunk}).get("results", [])
        for q, r in zip(chunk, res):
            ids = {v["id"] for v in r.get("vulns", [])}
            (ids_std if q["package"]["name"] == "stdlib" else ids_dep).update(ids)
    return len(ids_std), len(ids_dep)


def find_binaries(dirs: list[str], components: list[dict]) -> dict[str, Path]:
    import fnmatch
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
           latest: Callable[[str], str | None] = latest_release, binaries: dict[str, Path] | None = None):
    errors, warnings, rows, embedded = [], [], [], []
    errors += [e for e in exception_errors(exceptions, today) if "expire" in e]
    excepted = {(e.get("component"), e.get("id")) for e in exceptions}
    seen_exceptions = set()
    for c in components:
        adv = c["advisories"]
        try:
            vulns = advisories_for(adv["ecosystem"], adv["package"], post)
        except Exception as exc:  # noqa: BLE001 - any failure to fetch advisory data must fail the run
            errors.append(f"{c['name']}: could not fetch advisories ({type(exc).__name__}); failing closed")
            rows.append((c, "unknown", "-"))
            continue
        hits = sorted({v["id"] for v in vulns if affects(v, adv["ecosystem"], adv["package"], c["version"])})
        open_hits = []
        for vid in hits:
            if (c["name"], vid) in excepted:
                seen_exceptions.add((c["name"], vid))
            else:
                open_hits.append(vid)
        for vid in open_hits:
            errors.append(f"{c['name']} {c['version']} is affected by {vid} (https://osv.dev/vulnerability/{vid})")
        try:
            newest = latest(c["upstream"])
        except Exception as exc:  # noqa: BLE001 - informational only
            newest = None
            warnings.append(f"{c['name']}: could not list upstream releases ({type(exc).__name__})")
        if newest and parse_version(newest) > parse_version(c["version"]):
            warnings.append(f"{c['name']} {c['version']} is pinned; {newest} is released ({c['updates']})")
        status = ", ".join(open_hits) if open_hits else ("excepted: " + ", ".join(hits) if hits else "none")
        rows.append((c, status, newest or "?"))
    for e in exceptions:
        if (e.get("component"), e.get("id")) not in seen_exceptions:
            warnings.append(f"vulnerability-exceptions.json: {e.get('id')} no longer affects {e.get('component')}; "
                            f"remove the exception")
    for name, path in sorted((binaries or {}).items()):
        info = go_buildinfo(path)
        if not info:
            warnings.append(f"{name}: no Go build information in {path.name}")
            continue
        try:
            std, deps = embedded_counts(info, post)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: could not fetch advisories for embedded modules ({type(exc).__name__})")
            continue
        embedded.append((name, info["go"], len(info["deps"]), std, deps))
    return errors, warnings, rows, embedded


def summary_markdown(rows, embedded, errors, warnings) -> str:
    out = ["## Pinned components: known vulnerabilities", "",
           "| Component | Pinned | Latest release | AWS credentials | Advisories affecting the pinned version |",
           "|---|---|---|---|---|"]
    for c, status, newest in rows:
        out.append(f"| {c['name']} | {c['version']} | {newest} | {'yes' if c['aws_credentials'] else 'no'} | {status} |")
    if embedded:
        out += ["", "### Compiled into the binaries (informational)", "",
                "Module-level matches: most are in code the tool never calls. Only a new upstream release fixes "
                "them; act by updating the tool when one is available.", "",
                "| Binary | Built with Go | Modules | Go standard library advisories | Module advisories |",
                "|---|---|---|---|---|"]
        out += [f"| {n} | {go} | {mods} | {std} | {deps} |" for n, go, mods, std, deps in embedded]
    if errors:
        out += ["", "### Failures", ""] + [f"- {e}" for e in errors]
    if warnings:
        out += ["", "### Warnings", ""] + [f"- {w}" for w in warnings]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--offline", action="store_true", help="inventory consistency only, no network")
    p.add_argument("--binaries", nargs="*", default=[], help="directories holding the installed binaries")
    p.add_argument("--summary", help="append a Markdown summary to this file (GITHUB_STEP_SUMMARY)")
    a = p.parse_args(argv)
    components = load_inventory()
    errors = consistency_errors(components, actual_pins())
    exceptions = load_exceptions()
    errors += exception_errors(exceptions, None)
    if a.offline:
        for e in errors:
            print(f"::error::{e}" if os.environ.get("GITHUB_ACTIONS") else e, file=sys.stderr)
        if not errors:
            print(f"security/components.json matches the {len(components)} pinned components.")
        return 1 if errors else 0
    binaries = find_binaries(a.binaries, components) if a.binaries else {}
    on_errors, warnings, rows, embedded = online(components, exceptions, dt.date.today(), binaries=binaries)
    errors += on_errors
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    for c, status, newest in rows:
        print(f"{c['name']:40} {c['version']:10} latest {newest:10} advisories: {status}")
    for n, go, mods, std, deps in embedded:
        print(f"{n:40} built with Go {go}: {mods} modules; advisories naming stdlib {std}, modules {deps} (informational)")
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
