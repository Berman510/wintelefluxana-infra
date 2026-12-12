#!/usr/bin/env bash
# Install pinned, checksum-verified CI tools into a private directory (Linux x86_64 runners only).
# Update deliberately: change version AND sha256 together, from the project's release checksums.
# Dependabot does not track these: the weekly Security workflow reports advisories and newer releases
# (security/components.json lists every pin; docs/security-scanning.md has the update steps).
set -euo pipefail

dest="${1:?usage: install-tools.sh DEST_DIR [TOOL...]}"
shift
wanted=" $* "   # empty: install every tool
mkdir -p "$dest"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fetch() { # name url sha256 archive-member ("-" for a bare binary)
  local name="$1" url="$2" sum="$3" member="$4" file
  [ "$wanted" = "  " ] || [[ "$wanted" == *" $name "* ]] || return 0
  file="$work/$(basename "$url")"
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 -o "$file" "$url"
  echo "$sum  $file" | sha256sum --check --quiet - || { echo "Checksum mismatch for $name" >&2; exit 1; }
  if [ "$member" = "-" ]; then install -m 0755 "$file" "$dest/$name"; return 0; fi
  case "$file" in
    *.zip) unzip -q -o "$file" "$member" -d "$work/x-$name" ;;
    *) mkdir -p "$work/x-$name" && tar -xzf "$file" -C "$work/x-$name" "$member" ;;
  esac
  install -m 0755 "$work/x-$name/$member" "$dest/$name"
}

# rhysd/actionlint v1.7.12
fetch actionlint https://github.com/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz \
  8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 actionlint
# koalaman/shellcheck v0.12.0 (no upstream checksum file; hash recorded from the release asset 2026-12-09)
fetch shellcheck https://github.com/koalaman/shellcheck/releases/download/v0.12.0/shellcheck-v0.12.0.linux.x86_64.tar.gz \
  11b3672390576d2dc9d7172d52d51a90f917100b07e0f840a1a96bcc6bc9294e shellcheck-v0.12.0/shellcheck
# gitleaks/gitleaks v8.30.1
fetch gitleaks https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
  551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb gitleaks
# terraform-linters/tflint v0.66.0 (the AWS ruleset plugin is pinned in infra/.tflint.hcl and signature-verified by tflint)
fetch tflint https://github.com/terraform-linters/tflint/releases/download/v0.66.0/tflint_linux_amd64.zip \
  22be11cadc25cd02401e94c0ccc91aa63467debb8485c2a755d98f4c0a9d1e2e tflint
# gruntwork-io/terragrunt v1.2.4 (bare binary; hash from the release's SHA256SUMS)
fetch terragrunt https://github.com/gruntwork-io/terragrunt/releases/download/v1.2.4/terragrunt_linux_amd64 \
  333353b0cf5de257062f8794028f6dafe3c321782776b3ae8462954afa740bf7 -
# aquasecurity/trivy v0.77.0: released after the March 2026 ecosystem compromise (GHSA-69fq-xp46-6x23).
# Run only with --skip-check-update and embedded checks, so no policy bundle is fetched at run time.
fetch trivy https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz \
  c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6 trivy

for tool in "$dest"/*; do
  case "$(basename "$tool")" in
    actionlint) "$tool" -version | sed -n 1p ;;
    shellcheck) "$tool" --version | sed -n 2p ;;
    gitleaks) "$tool" version ;;
    *) "$tool" --version | sed -n 1p ;;
  esac
done
