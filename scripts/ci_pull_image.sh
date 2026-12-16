#!/usr/bin/env bash
# Pull a Docker Hub image for CI from a mirror, and keep its Docker Hub name.
#
# GitHub runners share IP addresses, so Docker Hub often answers them with
# "429 Too Many Requests" or "authentication required", and a check fails with
# no code change behind it. mirror.gcr.io serves the same images (same tags,
# same digests) without that limit and without any key.
#
# The image is tagged with its Docker Hub name afterwards, so `docker run
# mongo:7.0` and actions that run `espressif/idf:<version>` find it locally and
# never contact Docker Hub. Docker Hub is only the last resort, with retries.
#
# Usage: scripts/ci_pull_image.sh mongo:7.0
set -euo pipefail

image="$1"
case "$image" in
  */*) path="$image" ;;          # espressif/idf:v6.0.1
  *)   path="library/$image" ;;  # mongo:7.0 is library/mongo:7.0
esac

for attempt in 1 2 3; do
  for source in "mirror.gcr.io/$path" "docker.io/$path"; do
    if docker pull -q "$source"; then
      [ "$source" = "$image" ] || docker tag "$source" "$image"
      echo "Pulled $image from $source"
      exit 0
    fi
  done
  sleep $((attempt * 10))
done

echo "Could not pull $image from the mirror or from Docker Hub" >&2
exit 1
