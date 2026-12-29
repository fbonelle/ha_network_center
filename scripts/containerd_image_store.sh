#!/usr/bin/env bash
# Have the Docker of a CI machine keep its images in the store of containerd, its default
# since Docker 29: an image is then saved, loaded and pushed as it was built, its layers
# compressed. The former store writes the image anew each time, uncompressed when it is
# loaded elsewhere, and in a format that takes no annotation.
set -euo pipefail

if ! docker info --format '{{ .DriverStatus }}' | grep -q io.containerd.snapshotter.v1; then
  settings=$(mktemp)
  # The other settings of the machine stay as they are.
  { sudo cat /etc/docker/daemon.json 2>/dev/null || echo '{}'; } | jq '.features["containerd-snapshotter"] = true' > "$settings"
  sudo install -D -m 0644 "$settings" /etc/docker/daemon.json
  rm "$settings"
  sudo systemctl restart docker
fi
docker info --format '{{ .DriverStatus }}' | grep io.containerd.snapshotter.v1
