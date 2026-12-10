"""Shared constants and helpers for the WTFA deployment guards (standard library only).

The values here are the production invariants. Changing the hostname or zone is a deliberate change that
must update Terraform defaults, these constants, the IAM templates and docs together (tests enforce parts).
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Callable, Sequence

HOSTNAME = "wtfa.bermanoc.net"
ZONE_NAME = "bermanoc.net"
PROJECT_TAG_KEY = "Project"
PROJECT_TAG_VALUE = "wtfa-site"
STATE_KEY = "wtfa-site/production.tfstate"
MANIFEST_KEY = "deploy-manifest.json"

ACCOUNT_RE = re.compile(r"^[0-9]{12}$")
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]$")
ZONE_ID_RE = re.compile(r"^Z[A-Z0-9]{4,32}$")

# Response headers set by aws_cloudfront_response_headers_policy.site (infra/main.tf).
# tests/test_repository.py checks that main.tf still contains these exact values.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
    "connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
EXPECTED_HEADERS = {
    "content-security-policy": CSP,
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "cross-origin-opener-policy": "same-origin",
}


class GuardError(Exception):
    """A safety check failed. The message says what was expected; it never contains credentials."""


def site_bucket_name(account: str, region: str) -> str:
    return f"wtfa-site-{account}-{region}"


def state_bucket_name(account: str, region: str) -> str:
    return f"wtfa-tfstate-{account}-{region}"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise GuardError(message)


def require_env(env: dict, *names: str) -> dict:
    missing = [n for n in names if not env.get(n)]
    require(not missing, "Missing required setting(s): " + ", ".join(missing))
    return {n: env[n] for n in names}


def validate_identity_settings(account: str, region: str) -> None:
    require(bool(ACCOUNT_RE.match(account or "")), "AWS_ACCOUNT_ID must be a 12-digit account ID.")
    require(bool(REGION_RE.match(region or "")), "AWS region setting is not a valid region name.")


class AwsError(GuardError):
    def __init__(self, args: Sequence[str], returncode: int, stderr: str):
        self.code = _error_code(stderr)
        # stderr from the AWS CLI does not contain credentials; keep it short anyway.
        super().__init__(f"aws {' '.join(args[:2])} failed ({self.code or returncode}): {stderr.strip()[:300]}")


def _error_code(stderr: str) -> str:
    m = re.search(r"\(([A-Za-z0-9]+)\)", stderr or "")
    return m.group(1) if m else ""


Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def default_runner(cmd: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(list(cmd), capture_output=True, text=True, check=False)


class Aws:
    """Thin AWS CLI wrapper so the guards can be tested with a fake runner."""

    def __init__(self, runner: Runner = default_runner):
        self.runner = runner
        self.calls: list[list[str]] = []

    def run(self, *args: str) -> str:
        cmd = ["aws", *args, "--output", "json"]
        self.calls.append(list(args))
        proc = self.runner(cmd)
        if proc.returncode != 0:
            raise AwsError(list(args), proc.returncode, proc.stderr or "")
        return proc.stdout or ""

    def json(self, *args: str):
        out = self.run(*args)
        return json.loads(out) if out.strip() else {}


def terraform_outputs(runner: Runner = default_runner, chdir: str = "infra") -> dict:
    proc = runner(["terraform", f"-chdir={chdir}", "output", "-json"])
    if proc.returncode != 0:
        raise GuardError("terraform output failed; is the backend initialised and the stack deployed?")
    data = json.loads(proc.stdout or "{}")
    return {k: v.get("value") for k, v in data.items()}
