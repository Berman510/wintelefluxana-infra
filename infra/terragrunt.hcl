# Production website stack. Runs the Terraform module in this directory in place (no source copy), so the
# committed .terraform.lock.hcl and the state key in versions.tf are used unchanged.
include "root" {
  path = find_in_parent_folders("root.hcl")
}
