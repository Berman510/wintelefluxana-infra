import datetime as dt
import unittest

from helpers import ROOT
import check_exceptions as ce

TODAY = dt.date(2026, 12, 12)
TRIVY = """misconfigurations:
  - id: AWS-0010
    paths: ["main.tf"]
    statement: >-
      Logging off on purpose.
    expired_at: 2027-12-31
"""


def report(*findings):
    return {"Results": [{"Target": t, "Misconfigurations": [{"ID": i, "Status": s}]} for t, i, s in findings]}


class ExceptionReviewTests(unittest.TestCase):
    def test_current_exception_passes(self):
        errors, warnings = ce.review(TRIVY, report(("main.tf", "AWS-0010", "FAIL")), "", None, TODAY)
        self.assertEqual((errors, warnings), ([], []))

    def test_stale_exception_fails(self):
        errors, _ = ce.review(TRIVY, report(("main.tf", "AWS-0011", "FAIL")), "", None, TODAY)
        self.assertTrue(any("no longer matches" in e for e in errors))
        errors, _ = ce.review(TRIVY, report(("other.tf", "AWS-0010", "FAIL")), "", None, TODAY)
        self.assertTrue(any("no longer matches" in e for e in errors), "a finding elsewhere does not count")

    def test_expiry(self):
        found = report(("main.tf", "AWS-0010", "FAIL"))
        errors, _ = ce.review(TRIVY, found, "", None, dt.date(2028, 1, 1))
        self.assertTrue(any("expired" in e for e in errors))
        _, warnings = ce.review(TRIVY, found, "", None, dt.date(2027, 12, 1))
        self.assertTrue(any("expires on 2027-12-31" in w for w in warnings))

    def test_unjustified_or_unscoped_exception_fails(self):
        bare = "misconfigurations:\n  - id: AWS-0010\n    expired_at: 2027-12-31\n"
        errors, _ = ce.review(bare, report(("main.tf", "AWS-0010", "FAIL")), "", None, TODAY)
        self.assertTrue(any("no statement" in e for e in errors))
        self.assertTrue(any("not scoped" in e for e in errors))

    def test_stale_gitleaks_fingerprint_fails(self):
        ignore = "# fixture\nabc123:tests/x.py:aws-access-token:4\n"
        errors, _ = ce.review(TRIVY, report(("main.tf", "AWS-0010", "FAIL")), ignore, [], TODAY)
        self.assertTrue(any(".gitleaksignore" in e for e in errors))
        errors, _ = ce.review(TRIVY, report(("main.tf", "AWS-0010", "FAIL")), ignore,
                              [{"Fingerprint": "abc123:tests/x.py:aws-access-token:4"}], TODAY)
        self.assertEqual(errors, [])

    def test_repository_trivy_exceptions_parse(self):
        entries = ce.trivy_exceptions((ROOT / ".trivyignore.yaml").read_text(encoding="utf-8"))
        self.assertEqual(sorted(e["id"] for e in entries), ["AWS-0010", "AWS-0011", "AWS-0089", "AWS-0132"])
        for e in entries:
            self.assertEqual(e["paths"], ["main.tf"])
            self.assertTrue(e["statement"])
            self.assertLessEqual(dt.date.fromisoformat(e["expires"]) - TODAY, dt.timedelta(days=400))


if __name__ == "__main__":
    unittest.main()
