# Identifiers only. They are needed to render the pinned IAM policies (iam/render.py), to publish, and to
# decommission. None of them is a secret.

output "website_url" {
  value = "https://${var.domain_name}"
}

output "redirect_url" {
  value = "https://${var.redirect_domain_name}"
}

output "redirect_function_arn" {
  value = aws_cloudfront_function.redirect.arn
}

output "website_bucket" {
  value = aws_s3_bucket.site.id
}

output "distribution_id" {
  value = aws_cloudfront_distribution.site.id
}

output "distribution_arn" {
  value = aws_cloudfront_distribution.site.arn
}

output "distribution_domain" {
  value = aws_cloudfront_distribution.site.domain_name
}

output "origin_access_control_id" {
  value = aws_cloudfront_origin_access_control.site.id
}

output "cache_policy_id" {
  value = aws_cloudfront_cache_policy.site.id
}

output "response_headers_policy_id" {
  value = aws_cloudfront_response_headers_policy.site.id
}

output "certificate_arn" {
  value = aws_acm_certificate.site.arn
}

output "hosted_zone_id" {
  value = local.zone_id
}

output "account_id" {
  value = data.aws_caller_identity.current.account_id
}
