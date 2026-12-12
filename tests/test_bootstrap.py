"""Refusal paths of scripts/bootstrap-state.sh, run against a fake `aws` command (no AWS access)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ACCOUNT, ROOT

FAKE_AWS = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$1 $2" in
  "sts get-caller-identity")
    case "$*" in
      *"--query Arn"*) echo "${FAKE_ARN:-arn:aws:sts::$FAKE_ACCOUNT:assumed-role/Admin/owner}" ;;
      *) echo "$FAKE_ACCOUNT" ;;
    esac ;;
  "s3api head-bucket")
    case "$FAKE_HEAD" in
      ok) exit 0 ;;
      404) echo "An error occurred (404) when calling the HeadBucket operation: Not Found" >&2; exit 254 ;;
      403) echo "An error occurred (403) when calling the HeadBucket operation: Forbidden" >&2; exit 254 ;;
    esac ;;
  *) exit 0 ;;
esac
"""

BASH = shutil.which("bash")


@unittest.skipUnless(BASH, "bash not available")
class BootstrapRefusalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        fake = self.tmp / "aws"
        fake.write_text(FAKE_AWS, newline="\n")
        fake.chmod(0o755)
        self.log = self.tmp / "calls.log"
        self.log.write_text("")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, answer="", **env):
        e = dict(os.environ)
        e.update({"PATH": f"{self.tmp}{os.pathsep}{e['PATH']}", "FAKE_LOG": str(self.log),
                  "FAKE_ACCOUNT": ACCOUNT, "FAKE_HEAD": "404", "AWS_ACCOUNT_ID": ACCOUNT, "AWS_REGION": "us-west-2"})
        e.update(env)
        proc = subprocess.run([BASH, "scripts/bootstrap-state.sh"], cwd=ROOT, input=(answer + "\n").encode(),
                              capture_output=True, env=e, timeout=60)
        proc.stderr = proc.stderr.decode(errors="replace")
        return proc, self.log.read_text()

    def assertRefused(self, proc, calls, contains):
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(contains, proc.stderr)
        self.assertNotIn("create-bucket", calls)
        self.assertNotIn("put-", calls)

    def test_refuses_root_user(self):
        proc, calls = self.run_script(FAKE_ARN=f"arn:aws:iam::{ACCOUNT}:root")
        self.assertRefused(proc, calls, "root user")
        self.assertNotIn("head-bucket", calls)

    def test_requires_expected_account(self):
        proc, calls = self.run_script(AWS_ACCOUNT_ID="")
        self.assertRefused(proc, calls, "AWS_ACCOUNT_ID")

    def test_refuses_us_east_1(self):
        proc, calls = self.run_script(AWS_REGION="us-east-1")
        self.assertRefused(proc, calls, "us-east-1")

    def test_refuses_wrong_account(self):
        proc, calls = self.run_script(FAKE_ACCOUNT="210987654321")
        self.assertRefused(proc, calls, "not " + ACCOUNT)

    def test_refuses_wrong_confirmation(self):
        proc, calls = self.run_script(answer="yes")
        self.assertRefused(proc, calls, "Confirmation did not match")

    def test_refuses_existing_bucket(self):
        proc, calls = self.run_script(answer=f"wtfa-tfstate-{ACCOUNT}-us-west-2", FAKE_HEAD="ok")
        self.assertRefused(proc, calls, "already exists")

    def test_refuses_bucket_owned_elsewhere(self):
        proc, calls = self.run_script(answer=f"wtfa-tfstate-{ACCOUNT}-us-west-2", FAKE_HEAD="403")
        self.assertRefused(proc, calls, "refusing")


if __name__ == "__main__":
    unittest.main()
