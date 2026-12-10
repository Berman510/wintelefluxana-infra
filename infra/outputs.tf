output "website_url" {
  value = "https://${var.domain_name}"
}

output "website_bucket" {
  value = aws_s3_bucket.site.id
}

output "distribution_id" {
  value = aws_cloudfront_distribution.site.id
}

output "distribution_domain" {
  value = aws_cloudfront_distribution.site.domain_name
}

output "account_id" {
  value = data.aws_caller_identity.current.account_id
}
