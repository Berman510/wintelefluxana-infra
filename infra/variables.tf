variable "aws_region" {
  description = "Region for the private website bucket. CloudFront is global."
  type        = string
  default     = "us-west-2"
}

variable "domain_name" {
  description = "Fully qualified website hostname (not a URL)."
  type        = string
  default     = "wtfa.bermanoc.net"
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]+[a-z0-9]$", var.domain_name))
    error_message = "Supply a lowercase DNS hostname without a scheme or trailing dot."
  }
}

variable "hosted_zone_name" {
  description = "Existing public Route 53 hosted zone; the zone is not created or managed here."
  type        = string
  default     = "bermanoc.net"
}

variable "hosted_zone_id" {
  description = "Optional explicit public hosted zone ID if more than one zone has the same name."
  type        = string
  default     = null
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

locals {
  tags = {
    Project     = "wtfa-site"
    Environment = "production"
    ManagedBy   = "terraform"
  }
  # Account ID makes the bucket globally distinctive without relying on the hostname alone.
  bucket_name   = "wtfa-site-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  zone_id       = local.explicit_zone ? var.hosted_zone_id : data.aws_route53_zone.site[0].zone_id
  explicit_zone = var.hosted_zone_id != null && var.hosted_zone_id != ""
  origin_id     = "wtfa-private-s3"
}
