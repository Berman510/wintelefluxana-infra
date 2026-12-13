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


class StatisticsPolicyOfflineTests(unittest.TestCase):
    """The statistics role's simulation cases, checked offline against the policy text.

    A minimal evaluator that understands only what stats-policy.json uses (Allow, exact actions, Resource *,
    StringEquals on aws:RequestedRegion). It is not IAM; `iam/simulate.py` with a non-root caller is the real
    check (docs/website-statistics.md, owner steps).
    """

    def test_cases_match_the_policy(self):
        import json
        import string
        sys.path.insert(0, str(ROOT / "iam"))
        import simulate
        doc = json.loads(string.Template((ROOT / "iam" / "stats-policy.json.tmpl").read_text(encoding="utf-8"))
                         .substitute({}))
        for st in doc["Statement"]:
            self.assertEqual(set(st), {"Sid", "Effect", "Action", "Resource", "Condition"})
            self.assertEqual(set(st["Condition"]), {"StringEquals"})

        def decide(action, resource, context):
            ctx = {c["ContextKeyName"]: c["ContextKeyValues"] for c in context}
            for st in doc["Statement"]:
                actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
                if action not in actions or st["Resource"] not in ("*", resource):
                    continue
                if all(ctx.get(k, [None])[0] == v for k, v in st["Condition"]["StringEquals"].items()):
                    return "allowed"
            return "implicitDeny"

        params = {"account": "123456789012", "site_bucket": "wtfa-site-123456789012-us-west-2",
                  "state_bucket": "wtfa-tfstate-123456789012-us-west-2"}
        cases = simulate.stats_cases(params)
        self.assertGreaterEqual(len(cases), 10)
        for role, desc, action, resource, context in cases:
            self.assertEqual(role, "stats")
            self.assertEqual(decide(action, resource, context) == "allowed", desc.startswith("ALLOW"), desc)
