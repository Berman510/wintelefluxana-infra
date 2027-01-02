data "aws_caller_identity" "current" {}

# Look the zone up by its explicit ID and prove it is the intended public zone before any record is planned.
data "aws_route53_zone" "site" {
  zone_id = var.hosted_zone_id

  lifecycle {
    postcondition {
      # private_zone is a lookup input, not a returned fact; only public zones have a delegation set (name servers).
      condition     = trimsuffix(self.name, ".") == var.hosted_zone_name && length(coalesce(self.name_servers, [])) > 0
      error_message = "hosted_zone_id must be the public ${var.hosted_zone_name} zone."
    }
  }
}

check "hostname_inside_zone" {
  assert {
    condition     = endswith(var.domain_name, ".${var.hosted_zone_name}")
    error_message = "domain_name must be a name inside hosted_zone_name."
  }
  assert {
    condition     = endswith(var.redirect_domain_name, ".${var.hosted_zone_name}") && var.redirect_domain_name != var.domain_name
    error_message = "redirect_domain_name must be another name inside hosted_zone_name."
  }
}

locals {
  # Where redirect_domain_name sends visitors. Keep false until site/linux.html is published: until then a
  # temporary redirect to the home page, afterwards a permanent one to the Linux page. Browsers remember a
  # permanent redirect, so it must not point at a page that does not exist yet.
  linux_page_published = false
  redirect = local.linux_page_published ? {
    status_code        = 301
    status_description = "Moved Permanently"
    location           = "https://${var.domain_name}/linux.html"
    } : {
    status_code        = 302
    status_description = "Found"
    location           = "https://${var.domain_name}/"
  }
}

resource "aws_s3_bucket" "site" {
  bucket        = local.bucket_name
  force_destroy = false

  lifecycle {
    # Decommissioning is a deliberate, reviewed code change (docs/decommission.md), never a side effect.
    prevent_destroy = true
    precondition {
      condition     = data.aws_caller_identity.current.account_id == var.aws_account_id
      error_message = "Credentials belong to a different AWS account than aws_account_id."
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Versioning keeps replaced/deleted website objects for a bounded time: a cheap content rollback path.
resource "aws_s3_bucket_versioning" "site" {
  bucket = aws_s3_bucket.site.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "site" {
  bucket = aws_s3_bucket.site.id

  rule {
    id     = "bounded-rollback-history"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_version_retention_days
    }
    expiration {
      expired_object_delete_marker = true
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  depends_on = [aws_s3_bucket_versioning.site]
}

resource "aws_acm_certificate" "site" {
  provider                  = aws.use1
  domain_name               = var.domain_name
  subject_alternative_names = [var.redirect_domain_name]
  validation_method         = "DNS"
  key_algorithm             = "RSA_2048"

  lifecycle {
    create_before_destroy = true
  }
}

# One validation record per certificate name, looked up by that name (known at plan time). ACM gives an account the
# same record for a name in every certificate, so each is created once and never changed: without ignore_changes,
# replacing the certificate makes these values unknown, Terraform plans to replace the record and prevent_destroy
# stops the plan. If a record ever differed, the certificate validation below would fail and nothing would change
# on the distribution. ACM managed renewal re-uses these records, so they must outlive every renewal.
locals {
  certificate_validation = { for o in aws_acm_certificate.site.domain_validation_options : o.domain_name => o }
}

resource "aws_route53_record" "certificate" {
  zone_id         = local.zone_id
  name            = local.certificate_validation[var.domain_name].resource_record_name
  type            = local.certificate_validation[var.domain_name].resource_record_type
  records         = [local.certificate_validation[var.domain_name].resource_record_value]
  ttl             = 300
  allow_overwrite = false

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [name, type, records]
  }
}

resource "aws_route53_record" "certificate_redirect" {
  zone_id         = local.zone_id
  name            = local.certificate_validation[var.redirect_domain_name].resource_record_name
  type            = local.certificate_validation[var.redirect_domain_name].resource_record_type
  records         = [local.certificate_validation[var.redirect_domain_name].resource_record_value]
  ttl             = 300
  allow_overwrite = false

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [name, type, records]
  }
}

resource "aws_acm_certificate_validation" "site" {
  provider                = aws.use1
  certificate_arn         = aws_acm_certificate.site.arn
  validation_record_fqdns = [aws_route53_record.certificate.fqdn, aws_route53_record.certificate_redirect.fqdn]
}

# Runs on every request to the distribution and passes all but redirect_domain_name straight through.
resource "aws_cloudfront_function" "redirect" {
  name    = "wtfa-site-${data.aws_caller_identity.current.account_id}"
  runtime = "cloudfront-js-2.0"
  comment = "Redirect the second WTFA hostname to the website"
  publish = true
  code = templatefile("${path.module}/redirect.js.tftpl", {
    host               = var.redirect_domain_name
    status_code        = local.redirect.status_code
    status_description = local.redirect.status_description
    location           = local.redirect.location
  })
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "wtfa-site-${data.aws_caller_identity.current.account_id}"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
  description                       = "Private WTFA website origin"
}

resource "aws_cloudfront_cache_policy" "site" {
  name        = "wtfa-site-${data.aws_caller_identity.current.account_id}"
  comment     = "Honor object Cache-Control; no cookies, headers or query strings in cache key"
  min_ttl     = 0
  default_ttl = 300
  max_ttl     = 86400
  parameters_in_cache_key_and_forwarded_to_origin {
    enable_accept_encoding_brotli = true
    enable_accept_encoding_gzip   = true
    cookies_config {
      cookie_behavior = "none"
    }
    headers_config {
      header_behavior = "none"
    }
    query_strings_config {
      query_string_behavior = "none"
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "site" {
  name = "wtfa-site-${data.aws_caller_identity.current.account_id}"
  security_headers_config {
    # Keep in sync with scripts/wtfa_common.py (EXPECTED_HEADERS); tests/test_repository.py enforces it.
    content_security_policy {
      content_security_policy = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
      override                = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = false
      preload                    = false
      override                   = true
    }
  }
  custom_headers_config {
    items {
      header   = "Permissions-Policy"
      value    = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
      override = true
    }
    items {
      header   = "Cross-Origin-Opener-Policy"
      value    = "same-origin"
      override = true
    }
  }
}

resource "aws_cloudfront_distribution" "site" {
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "WTFA project website (Berman510/wintelefluxana-infra)"
  aliases             = [var.domain_name, var.redirect_domain_name]
  default_root_object = "index.html"
  price_class         = var.price_class
  http_version        = "http2and3"
  wait_for_deployment = true
  retain_on_delete    = false

  origin {
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_id                = local.origin_id
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  default_cache_behavior {
    target_origin_id           = local.origin_id
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = aws_cloudfront_cache_policy.site.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.site.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.redirect.arn
    }
  }

  # Private S3 origins return 403 for absent objects when ListBucket is not granted.
  custom_error_response {
    error_code            = 403
    response_code         = 404
    response_page_path    = "/404.html"
    error_caching_min_ttl = 10
  }
  custom_error_response {
    error_code            = 404
    response_code         = 404
    response_page_path    = "/404.html"
    error_caching_min_ttl = 10
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.site.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  lifecycle {
    prevent_destroy = true
  }
}

# Only this CloudFront distribution may read the site's objects, via OAC.
resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowCloudFrontRead"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.site.arn}/*"
        Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.site.arn } }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      }
    ]
  })
  depends_on = [aws_s3_bucket_public_access_block.site]
}

resource "aws_route53_record" "site" {
  for_each        = toset(["A", "AAAA"])
  zone_id         = local.zone_id
  name            = var.domain_name
  type            = each.value
  allow_overwrite = false
  alias {
    name                   = aws_cloudfront_distribution.site.domain_name
    zone_id                = aws_cloudfront_distribution.site.hosted_zone_id
    evaluate_target_health = false
  }
  depends_on = [aws_s3_bucket_policy.site]
}

# Same distribution: its function answers every request for this name with a redirect.
resource "aws_route53_record" "redirect" {
  for_each        = toset(["A", "AAAA"])
  zone_id         = local.zone_id
  name            = var.redirect_domain_name
  type            = each.value
  allow_overwrite = false
  alias {
    name                   = aws_cloudfront_distribution.site.domain_name
    zone_id                = aws_cloudfront_distribution.site.hosted_zone_id
    evaluate_target_health = false
  }
  depends_on = [aws_s3_bucket_policy.site]
}
