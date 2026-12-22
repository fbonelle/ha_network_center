#!/usr/bin/env bash
# Inventory and scan the image of the passive Wi-Fi listener, saved as an archive.
#
# The Listener workflow and release qualification both run this script, so the image is
# checked the same way when the listener changes (a new base image included) and when a
# version is qualified.
#
# It writes, beside the archive's name given as a repository-relative path:
#   listener-sbom.cdx.json         the packages of the image, as a CycloneDX inventory
#   listener-vulnerabilities.json  what Trivy reports, as it reports it
# and fails when the image carries a HIGH or CRITICAL vulnerability a newer version fixes.
# Each one is listed with the file of the image that brings the package, which is what tells
# a package of the base image from one of the listener's own dependencies.
#
# Usage, from the root of the repository:
#   scripts/scan_listener_image.sh listener-image.tar.gz
# Trivy runs from the image pinned in .github/qualification-images.json and downloads its
# advisory database; the archive must lie inside the repository, which is copied into the
# container (scripts/in_image.sh).
set -euo pipefail

if [[ $# -ne 1 || ! -f $1 ]]; then
  echo "usage: scan_listener_image.sh ARCHIVE (repository-relative path of the saved image)" >&2
  exit 2
fi
archive=$1
trivy=$(jq -er .trivy .github/qualification-images.json)

scripts/in_image.sh --network bridge --out listener-sbom.cdx.json --entrypoint trivy "$trivy" \
  image --input "$archive" --format cyclonedx --output listener-sbom.cdx.json
scripts/in_image.sh --network bridge --out listener-vulnerabilities.json --entrypoint trivy "$trivy" \
  image --input "$archive" --scanners vuln --ignore-unfixed --severity HIGH,CRITICAL \
  --format json --output listener-vulnerabilities.json

# A report that cannot be read is a failed scan, never a clean image.
found=$(jq -r '
  [.Results[]? | .Target as $target | .Vulnerabilities[]?
   | "\(.Severity) \(.VulnerabilityID): \(.PkgName) \(.InstalledVersion), fixed in \(.FixedVersion), from \(.PkgPath // $target)"]
  | unique | .[]' listener-vulnerabilities.json)
if [[ -n $found ]]; then
  echo "The image of the listener carries vulnerabilities a newer version fixes:" >&2
  echo "$found" >&2
  echo "::error::The image of the listener carries $(wc -l <<<"$found" | tr -d ' ') fixed HIGH or CRITICAL vulnerability(ies)."
  exit 1
fi
echo "No fixed HIGH or CRITICAL vulnerability in the image of the listener."
