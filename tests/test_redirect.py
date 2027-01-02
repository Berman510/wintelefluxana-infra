"""The CloudFront function that redirects the second hostname (infra/redirect.js.tftpl), run with node."""
import json
import re
import shutil
import subprocess
import unittest

from helpers import HOST, REDIRECT_HOST, ROOT

TEMPLATE = (ROOT / "infra" / "redirect.js.tftpl").read_text(encoding="utf-8")
MAIN_TF = (ROOT / "infra" / "main.tf").read_text(encoding="utf-8")
LINUX_PAGE = f"https://{HOST}/linux.html"


def linux_page_published() -> bool:
    return re.search(r"(?m)^  linux_page_published = (true|false)$", MAIN_TF).group(1) == "true"


def render(**values) -> str:
    code = re.sub(r"\$\{([a-z_]+)\}", lambda m: str(values[m.group(1)]), TEMPLATE)
    assert "${" not in code
    return code


def run(code: str, host: str | None, uri: str = "/download.html") -> dict:
    headers = {} if host is None else {"host": {"value": host}}
    event = {"request": {"method": "GET", "uri": uri, "headers": headers, "querystring": {}}}
    script = f"{code}\nprocess.stdout.write(JSON.stringify(handler({json.dumps(event)})));"
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


class TargetTests(unittest.TestCase):
    def test_target_is_only_the_linux_page_once_the_site_has_it(self):
        # A permanent redirect to a missing page would stay in visitors' browsers.
        if linux_page_published():
            self.assertTrue((ROOT / "site" / "linux.html").is_file())

    def test_both_targets_stay_on_the_site_over_https(self):
        self.assertIn('status_code        = 301', MAIN_TF)
        self.assertIn('location           = "https://${var.domain_name}/linux.html"', MAIN_TF)
        self.assertIn('status_code        = 302', MAIN_TF)
        self.assertIn('location           = "https://${var.domain_name}/"', MAIN_TF)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FunctionTests(unittest.TestCase):
    code = render(host=REDIRECT_HOST, status_code=301, status_description="Moved Permanently", location=LINUX_PAGE)

    def test_every_path_on_the_second_name_is_redirected(self):
        for uri in ("/", "/download.html", "/docs/", "/assets/site.css", "/no-such-page"):
            with self.subTest(uri):
                response = run(self.code, REDIRECT_HOST, uri)
                self.assertEqual(response["statusCode"], 301)
                self.assertEqual(response["headers"]["location"]["value"], LINUX_PAGE)
                self.assertEqual(response["headers"]["strict-transport-security"]["value"], "max-age=31536000")

    def test_host_variants_of_the_second_name_are_redirected(self):
        for host in (REDIRECT_HOST.upper(), REDIRECT_HOST + ".", REDIRECT_HOST + ":443"):
            with self.subTest(host):
                self.assertEqual(run(self.code, host)["statusCode"], 301)

    def test_the_site_and_other_names_pass_through_unchanged(self):
        for host in (HOST, "d111111abcdef8.cloudfront.net", "x" + REDIRECT_HOST, REDIRECT_HOST + ".example.org", None):
            with self.subTest(host=host):
                response = run(self.code, host)
                self.assertEqual(response["uri"], "/download.html")
                self.assertNotIn("statusCode", response)


if __name__ == "__main__":
    unittest.main()
