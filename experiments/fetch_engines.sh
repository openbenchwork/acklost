#!/usr/bin/env bash
# Fetch the pinned Qdrant and Weaviate server binaries from Docker images.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="${ACKLOST_TOOLS_DIR:-$ROOT/.runtime/tools}"
BINS="$TOOLS/bins"
QDRANT_IMAGE="qdrant/qdrant:v1.21.0"
WEAVIATE_IMAGE="semitechnologies/weaviate:1.40.1"
mkdir -p "$BINS"

if [ ! -x "$BINS/qdrant" ]; then
  echo "pulling $QDRANT_IMAGE..."
  docker pull "$QDRANT_IMAGE" >/dev/null
  docker rm -f acklost-qdrant-extract >/dev/null 2>&1 || true
  docker create --name acklost-qdrant-extract "$QDRANT_IMAGE" >/dev/null
  docker cp acklost-qdrant-extract:/qdrant/qdrant "$BINS/qdrant"
  docker rm acklost-qdrant-extract >/dev/null
  chmod +x "$BINS/qdrant"
fi

if [ ! -x "$BINS/weaviate" ]; then
  echo "pulling $WEAVIATE_IMAGE..."
  docker pull "$WEAVIATE_IMAGE" >/dev/null
  docker rm -f acklost-weaviate-extract >/dev/null 2>&1 || true
  docker create --name acklost-weaviate-extract "$WEAVIATE_IMAGE" >/dev/null
  docker cp acklost-weaviate-extract:/bin/weaviate "$BINS/weaviate"
  docker rm acklost-weaviate-extract >/dev/null
  chmod +x "$BINS/weaviate"
fi

"$BINS/qdrant" --version 2>&1 | head -1 || true
ls -lh "$BINS/qdrant" "$BINS/weaviate"
