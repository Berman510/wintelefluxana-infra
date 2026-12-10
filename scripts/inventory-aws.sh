#!/usr/bin/env bash
# Read-only AWS inventory for this project (discovery and post-decommission verification).
# It never creates, modifies or deletes anything. See scripts/inventory_aws.py and docs/decommission.md.
#   scripts/inventory-aws.sh --account 123456789012 --zone-id Z0123456789ABC --pretty > inventory.json
set -euo pipefail
py="$(command -v python3 || command -v python)"
exec "$py" "$(dirname "$0")/inventory_aws.py" "$@"
