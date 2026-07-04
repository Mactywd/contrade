#!/usr/bin/env bash
set -euo pipefail

# Builda e pusha le immagini backend e frontend su GHCR.
# Uso: scripts/publish-images.sh [TAG]
#   TAG default = git short SHA. Applica anche il tag :latest.
# Env:
#   REGISTRY   default ghcr.io/goldenhourai
#   GHCR_USER, GHCR_TOKEN  se presenti, esegue il login automatico
# Requisiti: `docker login ghcr.io` gia' fatto (o GHCR_USER+GHCR_TOKEN).

REGISTRY="${REGISTRY:-ghcr.io/goldenhourai}"
TAG="${1:-$(git rev-parse --short HEAD)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -n "${GHCR_TOKEN:-}" ] && [ -n "${GHCR_USER:-}" ]; then
  echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
fi

echo "==> Build backend  $REGISTRY/contrade-backend:$TAG"
docker build -f backend/Dockerfile \
  -t "$REGISTRY/contrade-backend:$TAG" \
  -t "$REGISTRY/contrade-backend:latest" .

echo "==> Build frontend $REGISTRY/contrade-frontend:$TAG"
docker build -f frontend/Dockerfile \
  -t "$REGISTRY/contrade-frontend:$TAG" \
  -t "$REGISTRY/contrade-frontend:latest" .

echo "==> Push"
docker push "$REGISTRY/contrade-backend:$TAG"
docker push "$REGISTRY/contrade-backend:latest"
docker push "$REGISTRY/contrade-frontend:$TAG"
docker push "$REGISTRY/contrade-frontend:latest"

echo "==> Fatto. Tag: $TAG"
