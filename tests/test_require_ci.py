import unittest

from helpers import ROOT  # noqa: F401
import require_ci_passed as rc

SHA = "a" * 40
API = "https://api.github.com"


def run(**kw):
    r = {"path": ".github/workflows/ci.yml", "head_sha": SHA, "head_branch": "master", "event": "push",
         "status": "completed", "conclusion": "success"}
    r.update(kw)
    return r


class RequireCiTests(unittest.TestCase):
    def check(self, *pages, wait=60):
        pages = list(pages)
        urls, sleeps = [], []

        def get(url):
            urls.append(url)
            return {"workflow_runs": pages.pop(0) if len(pages) > 1 else pages[0]}
        result = rc.check(get, API, "o/r", SHA, sleep=sleeps.append, wait=wait)
        return result, urls, sleeps

    def test_successful_validation_passes(self):
        result, urls, _ = self.check([run()])
        self.assertIn("passed", result)
        self.assertIn(f"head_sha={SHA}", urls[0])
        self.assertIn("event=push", urls[0])

    def test_refuses_unvalidated_failed_or_foreign_runs(self):
        cases = {
            "no run": [],
            "failure": [run(conclusion="failure")],
            "other workflow": [run(path=".github/workflows/fake.yml")],
            "pull request run": [run(event="pull_request")],
            "other branch": [run(head_branch="feature")],
            "other commit": [run(head_sha="b" * 40)],
        }
        for name, runs in cases.items():
            with self.subTest(name), self.assertRaises(SystemExit):
                self.check(runs)

    def test_waits_for_a_run_in_progress(self):
        result, _, sleeps = self.check([run(status="in_progress", conclusion=None)], [run()])
        self.assertIn("passed", result)
        self.assertEqual(len(sleeps), 1)

    def test_gives_up_after_waiting(self):
        with self.assertRaises(SystemExit) as ctx:
            self.check([run(status="in_progress", conclusion=None)], wait=40)
        self.assertIn("still running", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
