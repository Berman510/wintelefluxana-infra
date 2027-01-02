import copy
import json
import os
import tempfile
import unittest

from helpers import ACCOUNT, HOST, REDIRECT_HOST, REGION, ZONE_ID

import plan_guard
from wtfa_common import GuardError

VARS = {"domain_name": HOST, "redirect_domain_name": REDIRECT_HOST, "hosted_zone_name": "bermanoc.net", "aws_account_id": ACCOUNT,
        "aws_region": REGION, "hosted_zone_id": ZONE_ID, "price_class": "PriceClass_100"}


def rc(address, actions, after=None, unknown=None, mode="managed", before=None):
    rtype = address.removeprefix("data.").split(".")[0]
    return {"address": address, "mode": mode, "type": rtype,
            "change": {"actions": actions, "before": before, "after": after or {}, "after_unknown": unknown or {}}}


def first_deploy_plan():
    creates = [rc(a, ["create"]) for a in sorted(plan_guard.ALLOWED_MANAGED)]
    for c in creates:
        if c["address"] == "aws_s3_bucket.site":
            c["change"]["after"] = {"bucket": f"wtfa-site-{ACCOUNT}-{REGION}", "force_destroy": False}
        if c["address"].startswith('aws_route53_record.site['):
            c["change"]["after"] = {"zone_id": ZONE_ID, "name": HOST, "type": c["address"][-4:-2].strip('"[') or "A",
                                    "allow_overwrite": False}
            c["change"]["after"]["type"] = "AAAA" if "AAAA" in c["address"] else "A"
        if c["address"].startswith('aws_route53_record.redirect['):
            c["change"]["after"] = {"zone_id": ZONE_ID, "name": REDIRECT_HOST, "allow_overwrite": False,
                                    "type": "AAAA" if "AAAA" in c["address"] else "A"}
        if c["address"] in ("aws_route53_record.certificate", "aws_route53_record.certificate_redirect"):
            c["change"]["after"] = {"zone_id": ZONE_ID, "allow_overwrite": False}
            c["change"]["after_unknown"] = {"name": True, "type": True}
        if c["address"] == "aws_cloudfront_distribution.site":
            c["change"]["after"] = {"aliases": [HOST, REDIRECT_HOST]}
        if c["address"] == "aws_acm_certificate.site":
            c["change"]["after"] = {"domain_name": HOST, "subject_alternative_names": [REDIRECT_HOST, HOST]}
    data = [rc("data.aws_caller_identity.current", ["read"], mode="data"),
            rc("data.aws_route53_zone.site", ["read"], mode="data")]
    return {"format_version": "1.2", "complete": True, "errored": False,
            "variables": {k: {"value": v} for k, v in VARS.items()}, "resource_changes": data + creates}


def no_change_plan():
    p = first_deploy_plan()
    for c in p["resource_changes"]:
        if c["mode"] == "managed":
            c["change"]["actions"] = ["no-op"]
    return p


def guard(plan, mode="apply"):
    return plan_guard.guard(plan, mode, ACCOUNT, REGION, ZONE_ID)


class PlanGuardTests(unittest.TestCase):
    def assertRejected(self, plan, contains, mode="apply"):
        with self.assertRaises(GuardError) as ctx:
            guard(plan, mode)
        self.assertIn(contains, str(ctx.exception))

    def _with(self, address, **change):
        p = first_deploy_plan()
        for c in p["resource_changes"]:
            if c["address"] == address:
                c["change"].update(change)
        return p

    def test_first_deploy_create_only_plan_passes(self):
        digest, summary = guard(first_deploy_plan())
        self.assertEqual(len(summary), len(plan_guard.ALLOWED_MANAGED))
        self.assertEqual(len(digest), 64)

    def test_digest_is_stable_and_order_independent(self):
        a, b = first_deploy_plan(), first_deploy_plan()
        b["resource_changes"].reverse()
        self.assertEqual(guard(a)[0], guard(b)[0])

    def test_digest_changes_when_the_change_set_changes(self):
        a = first_deploy_plan()
        b = self._with("aws_cloudfront_cache_policy.site", after={"default_ttl": 600})
        self.assertNotEqual(guard(a)[0], guard(b)[0])

    def test_digest_covers_prior_values(self):
        a = self._with("aws_cloudfront_distribution.site", actions=["update"], before={"comment": "x"})
        b = self._with("aws_cloudfront_distribution.site", actions=["update"], before={"comment": "y"})
        self.assertNotEqual(guard(a)[0], guard(b)[0])

    def test_bucket_guardrail_updates_are_admin_only(self):
        for address in sorted(plan_guard.ADMIN_ONLY_UPDATES):
            with self.subTest(address):
                plan = self._with(address, actions=["update"])
                self.assertRejected(plan, "administrative change")
                plan_guard.guard(plan, "apply", ACCOUNT, REGION, ZONE_ID, admin=True)

    def test_bucket_guardrails_may_be_created_by_ci(self):
        guard(first_deploy_plan())   # every address is a create here, including the guardrails

    def test_admin_only_set_is_the_bucket_guardrails(self):
        self.assertEqual(plan_guard.ADMIN_ONLY_UPDATES, {
            "aws_s3_bucket_policy.site", "aws_s3_bucket_lifecycle_configuration.site", "aws_s3_bucket_versioning.site",
            "aws_s3_bucket_public_access_block.site", "aws_s3_bucket_ownership_controls.site"})

    def test_delete_rejected(self):
        self.assertRejected(self._with("aws_cloudfront_distribution.site", actions=["delete"]), "not allowed")

    def test_replace_rejected(self):
        self.assertRejected(self._with("aws_acm_certificate.site", actions=["create", "delete"]), "not allowed")
        self.assertRejected(self._with("aws_s3_bucket.site", actions=["delete", "create"]), "not allowed")

    def test_forget_rejected(self):
        self.assertRejected(self._with("aws_s3_bucket_policy.site", actions=["forget"]), "not allowed")

    def test_import_rejected(self):
        p = self._with("aws_route53_record.certificate", importing={"id": "Z_x_CNAME"})
        self.assertRejected(p, "imports")

    def test_moved_resource_rejected(self):
        p = first_deploy_plan()
        p["resource_changes"][-1]["previous_address"] = "aws_s3_bucket.old"
        self.assertRejected(p, "moved")

    def test_unexpected_resource_rejected(self):
        p = first_deploy_plan()
        p["resource_changes"].append(rc("aws_iam_role.extra", ["create"]))
        self.assertRejected(p, "Unexpected resource")

    def test_unexpected_type_at_known_address_rejected(self):
        p = first_deploy_plan()
        p["resource_changes"][-1]["type"] = "aws_s3_object"
        self.assertRejected(p, "unexpected resource type")

    def test_module_resources_rejected(self):
        p = first_deploy_plan()
        p["resource_changes"][-1]["module_address"] = "module.x"
        self.assertRejected(p, "modules")

    def test_wrong_hostname_variable_rejected(self):
        p = first_deploy_plan()
        p["variables"]["domain_name"]["value"] = "www.bermanoc.net"
        self.assertRejected(p, "domain_name")

    def test_wrong_zone_variable_rejected(self):
        p = first_deploy_plan()
        p["variables"]["hosted_zone_id"]["value"] = "ZOTHER0000000"
        self.assertRejected(p, "hosted_zone_id")

    def test_wrong_account_variable_rejected(self):
        p = first_deploy_plan()
        p["variables"]["aws_account_id"]["value"] = "210987654321"
        self.assertRejected(p, "aws_account_id")

    def test_dns_record_in_other_zone_rejected(self):
        self.assertRejected(self._with('aws_route53_record.site["A"]',
                                       after={"zone_id": "ZOTHER0000000", "name": HOST, "type": "A"}), "another hosted zone")

    def test_dns_record_other_name_rejected(self):
        self.assertRejected(self._with('aws_route53_record.site["A"]',
                                       after={"zone_id": ZONE_ID, "name": "bermanoc.net", "type": "A"}), "record name")

    def test_dns_overwrite_rejected(self):
        self.assertRejected(self._with('aws_route53_record.site["A"]',
                                       after={"zone_id": ZONE_ID, "name": HOST, "type": "A", "allow_overwrite": True}),
                            "allow_overwrite")

    def test_validation_record_other_name_rejected(self):
        self.assertRejected(self._with("aws_route53_record.certificate", after_unknown={},
                                       after={"zone_id": ZONE_ID, "name": "_x.bermanoc.net.", "type": "CNAME"}),
                            "validation record")

    def test_bucket_name_and_force_destroy(self):
        self.assertRejected(self._with("aws_s3_bucket.site", after={"bucket": "other"}), "bucket name")
        self.assertRejected(self._with("aws_s3_bucket.site",
                                       after={"bucket": f"wtfa-site-{ACCOUNT}-{REGION}", "force_destroy": True}),
                            "force_destroy")

    def test_distribution_alias_rejected(self):
        self.assertRejected(self._with("aws_cloudfront_distribution.site", after={"aliases": [HOST, "evil.example"]}),
                            "aliases")

    def test_distribution_without_the_redirect_name_rejected(self):
        for aliases in ([HOST], [REDIRECT_HOST]):
            with self.subTest(aliases=aliases):
                self.assertRejected(self._with("aws_cloudfront_distribution.site", after={"aliases": aliases}), "aliases")

    def test_certificate_names(self):
        for sans in ([REDIRECT_HOST], [HOST, REDIRECT_HOST]):   # ACM may or may not list domain_name
            guard(self._with("aws_acm_certificate.site", after={"domain_name": HOST, "subject_alternative_names": sans}))
        for sans in ([HOST], [REDIRECT_HOST, "bermanoc.net"], ["*.bermanoc.net"]):
            with self.subTest(sans=sans):
                plan = self._with("aws_acm_certificate.site",
                                  after={"domain_name": HOST, "subject_alternative_names": sans})
                self.assertRejected(plan, "subject alternative")

    def test_each_record_keeps_to_its_own_name(self):
        for address, name in (('aws_route53_record.redirect["A"]', HOST), ('aws_route53_record.site["A"]', REDIRECT_HOST)):
            with self.subTest(address):
                plan = self._with(address, after={"zone_id": ZONE_ID, "name": name, "type": "A"})
                self.assertRejected(plan, "record name")
        for address, name in (("aws_route53_record.certificate_redirect", HOST),
                              ("aws_route53_record.certificate", REDIRECT_HOST)):
            with self.subTest(address):
                plan = self._with(address, after_unknown={},
                                  after={"zone_id": ZONE_ID, "name": f"_x.{name}.", "type": "CNAME"})
                self.assertRejected(plan, "validation record")

    def test_redirect_function_may_be_updated_in_ci_but_not_replaced(self):
        guard(self._with("aws_cloudfront_function.redirect", actions=["update"]))
        self.assertRejected(self._with("aws_cloudfront_function.redirect", actions=["delete", "create"]), "not allowed")

    def test_wrong_redirect_name_variable_rejected(self):
        p = first_deploy_plan()
        p["variables"]["redirect_domain_name"]["value"] = "shop.bermanoc.net"
        self.assertRejected(p, "redirect_domain_name")

    def test_certificate_domain_rejected(self):
        self.assertRejected(self._with("aws_acm_certificate.site", after={"domain_name": "*.bermanoc.net"}),
                            "certificate")

    def test_errored_and_incomplete_plans_rejected(self):
        p = first_deploy_plan()
        p["errored"] = True
        self.assertRejected(p, "errored")
        p = first_deploy_plan()
        p["complete"] = False
        self.assertRejected(p, "incomplete")

    def test_publish_mode_requires_no_infrastructure_changes(self):
        self.assertRejected(first_deploy_plan(), "apply", mode="publish")
        digest, summary = guard(no_change_plan(), mode="publish")
        self.assertEqual(summary, [])

    def test_unknown_mode_rejected(self):
        self.assertRejected(no_change_plan(), "mode", mode="destroy")

    def test_cli_expect_digest_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "plan.json")
            with open(path, "w") as fh:
                json.dump(first_deploy_plan(), fh)
            base = [path, "--mode", "apply", "--account", ACCOUNT, "--region", REGION, "--zone-id", ZONE_ID]
            out = os.path.join(d, "out")
            self.assertEqual(plan_guard.main(base + ["--github-output", out]), 0)
            digest = dict(line.split("=", 1) for line in open(out).read().split())["digest"]
            self.assertEqual(plan_guard.main(base + ["--expect-digest", digest]), 0)
            self.assertEqual(plan_guard.main(base + ["--expect-digest", "0" * 64]), 1)
            self.assertEqual(plan_guard.main(base + ["--expect-digest", ""]), 1)

    def test_sensitive_values_are_not_printed(self):
        p = self._with("aws_cloudfront_cache_policy.site", after={"comment": "TOP-SECRET-VALUE"})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "plan.json")
            with open(path, "w") as fh:
                json.dump(p, fh)
            import contextlib, io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                plan_guard.main([path, "--mode", "apply", "--account", ACCOUNT, "--region", REGION, "--zone-id", ZONE_ID])
            self.assertNotIn("TOP-SECRET-VALUE", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
