#!/usr/bin/env bash
# Deploys origin/main on the VPS. Run by the CD pipeline (forced command of its
# SSH key) or by hand. Rolls back to the previous commit if the new version
# does not answer its health check.
set -euo pipefail
cd "$(dirname "$0")/.."
compose="docker compose -f docker-compose.vps.yml"

healthy() {
  for _ in $(seq 1 30); do
    if docker exec finnova-review python -c \
      "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/api/reviews/CR-101', timeout=5)" 2>/dev/null; then
      return 0
    fi
    sleep 2
  done
  return 1
}

previous=$(git rev-parse HEAD)
git fetch --quiet origin main
git reset --hard --quiet origin/main
echo "deploying $(git rev-parse --short HEAD) (was ${previous:0:7})"
$compose up -d --build --remove-orphans

if healthy; then
  docker image prune -f >/dev/null
  echo "deployed $(git rev-parse --short HEAD)"
else
  echo "health check failed, rolling back to ${previous:0:7}" >&2
  docker logs --tail 40 finnova-review >&2 || true
  git reset --hard --quiet "$previous"
  $compose up -d --build --remove-orphans
  healthy && echo "rolled back to ${previous:0:7}" >&2
  exit 1
fi
