#!/bin/sh
# Pull the published image and restart the site.
# If the pull fails, this script exits and the container that is already running stays up.
# It does not restart Pi-hole or change DNS.

set -eu

cd "$(dirname "$0")/.." || exit 1

if [ ! -f docker-compose.yml ]; then
  echo "docker-compose.yml not found in $(pwd)" >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "docker is not installed" >&2
  exit 1
fi

# Tag the running image as :previous so a bad update can be undone.
# docker image prune will not delete a tag that still has a name.
cid="$(docker compose ps -q web 2>/dev/null || true)"
if [ -n "$cid" ]; then
  img="$(docker inspect -f '{{.Image}}' "$cid" 2>/dev/null || true)"
  if [ -n "$img" ]; then
    docker tag "$img" ghcr.io/garrett-keeler/portfolio:previous
  fi
fi

export IMAGE_TAG=latest
docker compose pull
docker compose up -d --remove-orphans

docker image prune -f
