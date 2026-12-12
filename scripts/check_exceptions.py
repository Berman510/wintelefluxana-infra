#!/usr/bin/env python3
"""Review the security scanners' exceptions against what the scanners actually find today.

  check_exceptions.py --trivy-json FILE [--gitleaks-json FILE]

FILE inputs are reports of scans run *without* the exceptions (trivy config without --ignorefile; gitleaks with
an empty ignore path). Fails when an exception:
  - in .trivyignore.yaml lacks a statement, a path scope or an expiry date, or has expired;
  - no longer matches anything (the misconfiguration was fixed, or the check renamed): remove it;
  - in .gitleaksignore names a fingerprint the full-history scan no longer reports.
Warns when a Trivy exception expires within 45 days, so it is reviewed before it starts failing pull requests.
Vulnerability exceptions for pinned components are checked by check_dependencies.py.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WARN_DAYS = 45


def trivy_exceptions(text: str) -> list[dict]:
    entries = []
    for block in re.split(r"\n(?=\s*- id:)", text):
        m = re.search(r"- id:\s*(\S+)", block)
        if not m:
            continue
        paths = re.search(r"paths:\s*\[([^\]]*)\]", block)
        expires = re.search(r"expired_at:\s*(\S+)", block)
        entries.append({
            "id": m.group(1),
            "paths": [p.strip().strip("'\"") for p in paths.group(1).split(",")] if paths else [],
            "statement": "statement:" in block,
            "expires": expires.group(1) if expires else None,
        })
    return entries


def trivy_findings(report: dict) -> set[tuple[str, str]]:
    return {(r.get("Target", ""), m.get("ID", ""))
            for r in report.get("Results", []) or [] for m in r.get("Misconfigurations", []) or []
            if m.get("Status") == "FAIL"}


def review(trivy_text: str, trivy_report: dict, gitleaks_ignore: str, gitleaks_report: list | None,
           today: dt.date) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    found = trivy_findings(trivy_report)
    for e in trivy_exceptions(trivy_text):
        if not e["statement"]:
            errors.append(f".trivyignore.yaml: {e['id']} has no statement (why it is accepted)")
        if not e["paths"]:
            errors.append(f".trivyignore.yaml: {e['id']} is not scoped to paths")
        try:
            expires = dt.date.fromisoformat(e["expires"] or "")
        except ValueError:
            errors.append(f".trivyignore.yaml: {e['id']} has no valid expired_at date")
        else:
            if expires < today:
                errors.append(f".trivyignore.yaml: {e['id']} expired on {expires}: review it (docs/security-review.md)")
            elif (expires - today).days <= WARN_DAYS:
                warnings.append(f".trivyignore.yaml: {e['id']} expires on {expires}; review it before then, "
                                f"or every pull request will fail")
        if not any(fid == e["id"] and target in e["paths"] for target, fid in found):
            errors.append(f".trivyignore.yaml: {e['id']} no longer matches a finding in {', '.join(e['paths'])}: "
                          f"remove the exception")
    fingerprints = [ln.strip() for ln in gitleaks_ignore.splitlines() if ln.strip() and not ln.startswith("#")]
    if fingerprints and gitleaks_report is not None:
        reported = {f.get("Fingerprint") for f in gitleaks_report}
        for fp in fingerprints:
            if fp not in reported:
                errors.append(f".gitleaksignore: {fp.split(':')[0][:12]}... is no longer reported by the "
                              f"full-history scan: remove it")
    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--trivy-json", required=True)
    p.add_argument("--gitleaks-json")
    a = p.parse_args(argv)
    trivy_text = (ROOT / ".trivyignore.yaml").read_text(encoding="utf-8")
    ignore_path = ROOT / ".gitleaksignore"
    gitleaks_ignore = ignore_path.read_text(encoding="utf-8") if ignore_path.exists() else ""
    with open(a.trivy_json, encoding="utf-8") as fh:
        trivy_report = json.load(fh)
    gitleaks_report = None
    if a.gitleaks_json:
        with open(a.gitleaks_json, encoding="utf-8") as fh:
            gitleaks_report = json.load(fh)
    errors, warnings = review(trivy_text, trivy_report, gitleaks_ignore, gitleaks_report, dt.date.today())
    gha = bool(os.environ.get("GITHUB_ACTIONS"))
    for w in warnings:
        print(f"::warning::{w}" if gha else f"warning: {w}")
    for e in errors:
        print(f"::error::{e}" if gha else f"error: {e}", file=sys.stderr)
    if not errors:
        print(f"{len(trivy_exceptions(trivy_text))} Trivy exception(s) still match their findings and are in date; "
              f"{len([x for x in gitleaks_ignore.splitlines() if x.strip() and not x.startswith('#')])} "
              f"Gitleaks exception(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
