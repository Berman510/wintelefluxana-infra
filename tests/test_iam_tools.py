"""iam/render.py and iam/simulate.py refuse the account root user before any other AWS call."""
import subprocess
import sys
import unittest

from helpers import ROOT

sys.path.insert(0, str(ROOT / "iam"))
import render  # noqa: E402


def runner(stdout, returncode=0):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, returncode, stdout, "denied")
    return run, calls


class RootRefusalTests(unittest.TestCase):
    def test_root_user_is_refused(self):
        run, calls = runner("arn:aws:iam::123456789012:root\n")
        with self.assertRaises(SystemExit) as ctx:
            render.refuse_root_caller(run)
        self.assertIn("root user", str(ctx.exception))
        self.assertEqual(calls, [["aws", "sts", "get-caller-identity", "--query", "Arn", "--output", "text"]])

    def test_non_root_identities_pass(self):
        for arn in ("arn:aws:sts::123456789012:assumed-role/AWSReservedSSO_Admin_0123/owner",
                    "arn:aws:iam::123456789012:user/owner-admin"):
            run, _ = runner(arn + "\n")
            self.assertEqual(render.refuse_root_caller(run), arn)

    def test_unknown_caller_is_refused(self):
        run, _ = runner("", returncode=255)
        with self.assertRaises(SystemExit):
            render.refuse_root_caller(run)

    def test_both_tools_check_before_calling_aws(self):
        render_main = (ROOT / "iam/render.py").read_text(encoding="utf-8").split("def main(", 1)[1]
        self.assertLess(render_main.index("refuse_root_caller()"), render_main.index("\"accessanalyzer\""))
        simulate_main = (ROOT / "iam/simulate.py").read_text(encoding="utf-8").split("def main(", 1)[1]
        self.assertLess(simulate_main.index("refuse_root_caller()"), simulate_main.index("simulate("))

if __name__ == "__main__":
    unittest.main()
