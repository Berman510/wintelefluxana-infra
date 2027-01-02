variable "aws_account_id" {
  description = "The only AWS account this configuration may run against (both providers enforce it)."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "aws_account_id must be a 12-digit AWS account ID."
  }
}

variable "aws_region" {
  description = "Region for the private website bucket. CloudFront is global; the certificate is always us-east-1."
  type        = string
  default     = "us-west-2"
  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]$", var.aws_region))
    error_message = "aws_region must be an AWS region name such as us-west-2."
  }
}

variable "domain_name" {
  description = "Fully qualified website hostname (not a URL). Must sit directly inside hosted_zone_name."
  type        = string
  default     = "wtfa.bermanoc.net"
  validation {
    condition     = can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.domain_name))
    error_message = "Supply a lowercase DNS hostname without a scheme, wildcard or trailing dot."
  }
}

variable "redirect_domain_name" {
  description = "Second hostname on the same certificate and distribution. Every request for it is redirected to domain_name."
  type        = string
  default     = "ltfa.bermanoc.net"
  validation {
    condition     = can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.redirect_domain_name))
    error_message = "Supply a lowercase DNS hostname without a scheme, wildcard or trailing dot."
  }
}

variable "hosted_zone_name" {
  description = "Existing public Route 53 hosted zone; never created, changed or deleted here."
  type        = string
  default     = "bermanoc.net"
}

variable "hosted_zone_id" {
  description = "ID of the existing public hosted zone. Required so a same-named private or delegated zone can never be picked."
  type        = string
  validation {
    condition     = can(regex("^Z[A-Z0-9]{4,32}$", var.hosted_zone_id))
    error_message = "hosted_zone_id must be a Route 53 hosted zone ID such as Z0123456789ABC (no /hostedzone/ prefix)."
  }
}

variable "price_class" {
  description = "CloudFront edge coverage. PriceClass_100 covers the least expensive regions."
  type        = string
  default     = "PriceClass_100"
  validation {
    condition     = contains(["PriceClass_100", "PriceClass_200", "PriceClass_All"], var.price_class)
    error_message = "Choose a supported CloudFront price class."
  }
}

variable "noncurrent_version_retention_days" {
  description = "Days to keep replaced or deleted website objects for rollback (S3 versioning)."
  type        = number
  default     = 30
  validation {
    condition     = var.noncurrent_version_retention_days >= 7 && var.noncurrent_version_retention_days <= 365
    error_message = "Keep noncurrent versions between 7 and 365 days."
  }
}

locals {
  tags = {
    Project     = "wtfa-site"
    Environment = "production"
    ManagedBy   = "terraform"
    Repository  = "Berman510/wintelefluxana-infra"
  }
  # Account ID makes the bucket globally distinctive without relying on the hostname alone.
  bucket_name = "wtfa-site-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  zone_id     = data.aws_route53_zone.site.zone_id
  origin_id   = "wtfa-private-s3"
}
