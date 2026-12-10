# Credential-free regression tests for the configuration's safety guards (run: terraform -chdir=infra test).
# Mock providers: nothing here talks to AWS.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  override_data {
    target = data.aws_route53_zone.site
    values = {
      name         = "bermanoc.net"
      name_servers = ["ns-1.awsdns-01.org"]
      zone_id      = "Z0123456789ABC"
    }
  }
}

mock_provider "aws" {
  alias = "use1"
}

variables {
  aws_account_id = "123456789012"
  hosted_zone_id = "Z0123456789ABC"
}

run "intended_public_zone_plans" {
  command = plan

  assert {
    condition     = aws_s3_bucket.site.bucket == "wtfa-site-123456789012-us-west-2"
    error_message = "Unexpected website bucket name."
  }
  assert {
    condition     = aws_s3_bucket.site.force_destroy == false
    error_message = "The website bucket must never be force-destroyed."
  }
  assert {
    condition     = aws_cloudfront_distribution.site.aliases == toset(["wtfa.bermanoc.net"])
    error_message = "The distribution must serve exactly the production hostname."
  }
  assert {
    condition     = aws_route53_record.site["A"].allow_overwrite == false && aws_route53_record.certificate.allow_overwrite == false
    error_message = "DNS records must never overwrite existing records."
  }
  assert {
    condition     = aws_cloudfront_origin_access_control.site.signing_behavior == "always" && aws_cloudfront_origin_access_control.site.signing_protocol == "sigv4"
    error_message = "OAC must always sign with SigV4."
  }
  assert {
    condition     = aws_s3_bucket_versioning.site.versioning_configuration[0].status == "Enabled"
    error_message = "Website bucket versioning (rollback) must be enabled."
  }
}

# A private zone (or any zone without a public delegation set) must never be used, even with the right name.
run "private_zone_with_same_name_is_rejected" {
  command = plan
  override_data {
    target = data.aws_route53_zone.site
    values = {
      name         = "bermanoc.net"
      name_servers = []
      zone_id      = "Z0123456789ABC"
    }
  }
  expect_failures = [data.aws_route53_zone.site]
}

run "zone_id_of_another_zone_is_rejected" {
  command = plan
  override_data {
    target = data.aws_route53_zone.site
    values = {
      name         = "deploy.bermanoc.net"
      name_servers = ["ns-1.awsdns-01.org"]
      zone_id      = "Z0123456789ABC"
    }
  }
  expect_failures = [data.aws_route53_zone.site]
}

run "credentials_for_another_account_are_rejected" {
  command = plan
  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "210987654321"
    }
  }
  expect_failures = [aws_s3_bucket.site]
}

run "hostname_outside_the_zone_is_flagged" {
  command = plan
  variables {
    domain_name = "wtfa.example.org"
  }
  expect_failures = [check.hostname_inside_zone]
}

run "malformed_zone_id_is_rejected" {
  command = plan
  variables {
    hosted_zone_id = "/hostedzone/Z0123456789ABC"
  }
  expect_failures = [var.hosted_zone_id]
}

run "malformed_account_id_is_rejected" {
  command = plan
  variables {
    aws_account_id = "12345"
  }
  expect_failures = [var.aws_account_id]
}
