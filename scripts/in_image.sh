#!/usr/bin/env bash
# Run a command from a container image on a copy of the repository.
#
# The repository is copied into the container rather than bind-mounted, so the
# command cannot change the checkout, and the requested outputs are copied back
# once it has finished. The same script works on a hosted runner, on a runner
# that itself runs in a container, and on a workstation.
#
# Usage:
#   scripts/in_image.sh [options] IMAGE [ARGUMENT...]
# Options:
#   --entrypoint CMD Command to run instead of the image's entrypoint.
#   --workdir PATH   Where the repository is placed and the command runs (default: /repo).
#   --network NAME   Docker network for the container (default: none, no network).
#   --env NAME=VALUE Environment variable for the command; may be repeated.
#   --tmpfs PATH     Empty in-memory directory in the container; may be repeated.
#   --out PATH       Repository-relative file or directory to copy back; may be repeated.
# The copy includes the Git history.
set -euo pipefail

network=none
workdir=/repo
create_args=()
outputs=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --entrypoint) create_args+=(--entrypoint "$2"); shift 2 ;;
    --workdir) workdir=$2; shift 2 ;;
    --network) network=$2; shift 2 ;;
    --env) create_args+=(-e "$2"); shift 2 ;;
    --tmpfs) create_args+=(--tmpfs "$2"); shift 2 ;;
    --out) outputs+=("$2"); shift 2 ;;
    --) shift; break ;;
    -*) echo "in_image.sh: unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
if [[ $# -lt 1 ]]; then
  echo "usage: in_image.sh [options] IMAGE [ARGUMENT...]" >&2
  exit 2
fi
image=$1
shift

container=$(docker create --network "$network" --workdir "$workdir" "${create_args[@]}" "$image" "$@")
trap 'docker rm --force "$container" >/dev/null' EXIT
docker cp --quiet "$PWD/." "$container:$workdir"

status=0
docker start --attach "$container" || status=$?

# Outputs are copied back even after a failure, so reports stay available.
# The empty array is spelled out for Bash 3.2 (macOS), which treats "${outputs[@]}" of an
# empty array as an unbound variable under nounset.
for output in ${outputs[@]+"${outputs[@]}"}; do
  parent=$(dirname "$output")
  mkdir -p "$parent"
  docker cp "$container:$workdir/$output" - 2>/dev/null | tar -x -C "$parent" \
    || echo "in_image.sh: $output was not produced" >&2
done
exit "$status"
