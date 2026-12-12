#!/usr/bin/env python3
"""Refuse to deploy a commit that has not passed the required validation workflow.

Requires a completed, successful run of .github/workflows/ci.yml (the `validate` check) for the push of exactly
GITHUB_SHA to master, as reported by the GitHub API at deployment time. A run still in progress (deploying right
after a merge) is waited for, up to WAIT_SECONDS. Runs in the deploy workflow's `verify` job, which has only
`contents: read` and `actions: read`, no id-token permission and no environment: it cannot obtain AWS credentials.

Guarantees: no deploy job starts for a commit whose validation failed, was cancelled or never ran on master
(for example after an administrator push, or while the required check was misconfigured).
Does not guarantee: anything against someone who can change deploy.yml or ci.yml on master (both come from the
commit being deployed), a re-run of a flaky validation until it passes, or a compromise of GitHub itself.

Settings (environment): GITHUB_REPOSITORY, GITHUB_SHA, GITHUB_TOKEN; optional GITHUB_API_URL.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from typing import Callable

WORKFLOW_PATH = ".github/workflows/ci.yml"
BRANCH = "master"
WAIT_SECONDS = 900
POLL_SECONDS = 20

Get = Callable[[str], dict]


def github_get(token: str) -> Get:
    def get(url: str) -> dict:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                                   "Accept": "application/vnd.github+json",
                                                   "X-GitHub-Api-Version": "2022-11-28"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    return get


def ci_runs(get: Get, api: str, repo: str, sha: str) -> list[dict]:
    query = urllib.parse.urlencode({"head_sha": sha, "event": "push", "branch": BRANCH, "per_page": 100})
    runs = get(f"{api}/repos/{repo}/actions/runs?{query}").get("workflow_runs", [])
    return [r for r in runs if r.get("path") == WORKFLOW_PATH and r.get("head_sha") == sha
            and r.get("head_branch") == BRANCH and r.get("event") == "push"]


def check(get: Get, api: str, repo: str, sha: str, sleep: Callable[[float], None] = time.sleep,
          wait: int = WAIT_SECONDS) -> str:
    waited = 0
    while True:
        runs = ci_runs(get, api, repo, sha)
        if any(r.get("status") == "completed" and r.get("conclusion") == "success" for r in runs):
            return f"{sha[:12]} passed {WORKFLOW_PATH} on {BRANCH}."
        pending = [r for r in runs if r.get("status") != "completed"]
        if not pending:
            seen = ", ".join(sorted({str(r.get("conclusion")) for r in runs})) or "no run"
            raise SystemExit(f"Refusing to deploy {sha[:12]}: {WORKFLOW_PATH} has not passed for this commit on "
                             f"{BRANCH} ({seen}). Deploy only commits that passed validation.")
        if waited >= wait:
            raise SystemExit(f"Refusing to deploy {sha[:12]}: {WORKFLOW_PATH} is still running after {wait} s.")
        print(f"Waiting for {WORKFLOW_PATH} on {sha[:12]} to finish...")
        sleep(POLL_SECONDS)
        waited += POLL_SECONDS


def main() -> int:
    env = os.environ
    missing = [k for k in ("GITHUB_REPOSITORY", "GITHUB_SHA", "GITHUB_TOKEN") if not env.get(k)]
    if missing:
        print(f"Missing settings: {', '.join(missing)}", file=sys.stderr)
        return 1
    try:
        print(check(github_get(env["GITHUB_TOKEN"]), env.get("GITHUB_API_URL", "https://api.github.com"),
                    env["GITHUB_REPOSITORY"], env["GITHUB_SHA"]))
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 - any failure to verify must stop the deployment
        print(f"Could not verify the validation status ({type(e).__name__}); refusing to deploy.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
