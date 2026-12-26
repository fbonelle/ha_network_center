#!/usr/bin/env bash
# Inventory and scan the image of the agent for one processor, saved as an archive.
#
# The Agent workflow runs this script on every change of the agent (a new base image
# included), every night, and when a version is qualified, so the image is always checked the
# same way.
#
# It writes, for an archive named agent-image-ARCH.tar.gz at the root of the repository:
#   agent-sbom-ARCH.cdx.json          the packages of the image, as a CycloneDX inventory
#   agent-vulnerabilities-ARCH.json   what Trivy reports, as it reports it
# and fails when the image carries a HIGH or CRITICAL vulnerability a newer version fixes.
# Each one is listed with the file of the image that brings the package, which is what tells
# a package of the base image from one of the agent's own dependencies.
#
# Usage, from the root of the repository:
#   scripts/scan_agent_image.sh agent-image-amd64.tar.gz
# Trivy runs from the image pinned in .github/qualification-images.json and downloads its
# advisory database; the archive must lie inside the repository, which is copied into the
# container (scripts/in_image.sh).
set -euo pipefail

if [[ $# -ne 1 || ! $1 =~ ^agent-image-([a-z0-9]+)\.tar\.gz$ || ! -f $1 ]]; then
  echo "usage: scan_agent_image.sh agent-image-ARCH.tar.gz (the saved image, at the root of the repository)" >&2
  exit 2
fi
archive=$1
sbom=agent-sbom-${BASH_REMATCH[1]}.cdx.json
report=agent-vulnerabilities-${BASH_REMATCH[1]}.json
trivy=$(jq -er .trivy .github/qualification-images.json)

scripts/in_image.sh --network bridge --out "$sbom" --entrypoint trivy "$trivy" \
  image --input "$archive" --format cyclonedx --output "$sbom"
scripts/in_image.sh --network bridge --out "$report" --entrypoint trivy "$trivy" \
  image --input "$archive" --scanners vuln --ignore-unfixed --severity HIGH,CRITICAL \
  --format json --output "$report"

# A report that cannot be read is a failed scan, never a clean image.
found=$(jq -r '
  [.Results[]? | .Target as $target | .Vulnerabilities[]?
   | "\(.Severity) \(.VulnerabilityID): \(.PkgName) \(.InstalledVersion), fixed in \(.FixedVersion), from \(.PkgPath // $target)"]
  | unique | .[]' "$report")
if [[ -n $found ]]; then
  echo "The image of the agent carries vulnerabilities a newer version fixes:" >&2
  echo "$found" >&2
  echo "::error::The image of the agent carries $(wc -l <<<"$found" | tr -d ' ') fixed HIGH or CRITICAL vulnerability(ies)."
  exit 1
fi
echo "No fixed HIGH or CRITICAL vulnerability in the image of the agent."
