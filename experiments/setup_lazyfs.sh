#!/usr/bin/env bash
# Build the pinned LazyFS fault-injection filesystem and the fallocate shim.
#
# LazyFS is cloned at a pinned commit and patched (see experiments/lazyfs.patch)
# to accept RENAME_NOREPLACE (needed by zvec) and fallocate preallocation hints.
# The fallocate LD_PRELOAD shim is needed because libfuse's subdir module does
# not forward fallocate on the tested libfuse version.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="${ACKLOST_TOOLS_DIR:-$ROOT/.runtime/tools}"
SRC="$TOOLS/lazyfs-src"
BIN="$TOOLS/lazyfs-bin"
REPO_URL="https://github.com/dsrhaslab/lazyfs.git"
COMMIT="3edad01aa936b81fed9bd64e47e725fc5ef6c977"

mkdir -p "$TOOLS" "$BIN"

if [ ! -d "$SRC/.git" ]; then
  git clone "$REPO_URL" "$SRC"
fi
git -C "$SRC" fetch --quiet origin "$COMMIT" 2>/dev/null || true
git -C "$SRC" checkout --quiet "$COMMIT"
if git -C "$SRC" apply --reverse --check "$ROOT/experiments/lazyfs.patch" >/dev/null 2>&1; then
  echo "lazyfs patch already applied"
else
  git -C "$SRC" apply "$ROOT/experiments/lazyfs.patch"
fi

echo "building LazyFS in Ubuntu 24.04 container..."
timeout 900 docker run --rm \
  -v "$SRC:/src" \
  -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
  -w /src ubuntu:24.04 sh -lc '
    set -e
    apt-get update -qq >/dev/null 2>&1
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
      build-essential cmake libfuse3-dev fuse3 libfuse3-3 pkg-config ca-certificates git >/dev/null 2>&1
    cd libs/libpcache && ./build.sh >/tmp/libpcache-build.log 2>&1
    cd /src/lazyfs && ./build.sh >/tmp/lazyfs-build.log 2>&1
    chown -R "$HOST_UID:$HOST_GID" /src
  '

cp "$SRC/lazyfs/build/lazyfs" "$BIN/lazyfs.new"
mv "$BIN/lazyfs.new" "$BIN/lazyfs"
cp "$SRC/libs/libpcache/build/libpcache.so.0" "$BIN/libpcache.so.0"
if [ ! -f "$BIN/libfuse3.so.3" ]; then
  echo "extracting libfuse3.so.3 for the built binary..."
  timeout 180 docker run --rm ubuntu:24.04 sh -lc '
    set -e
    apt-get update -qq >/dev/null 2>&1
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libfuse3-3 >/dev/null 2>&1
    cat /usr/lib/x86_64-linux-gnu/libfuse3.so.3
  ' > "$BIN/libfuse3.so.3"
fi

if command -v gcc >/dev/null 2>&1; then
  gcc -shared -fPIC -O2 -o "$TOOLS/fallocate_shim.so" \
    "$ROOT/experiments/fallocate_shim.c" -ldl
else
  echo "host gcc not found; building fallocate shim in container..."
  timeout 300 docker run --rm -v "$TOOLS:/out" -v "$ROOT/experiments:/src:ro" ubuntu:24.04 sh -lc '
    set -e
    apt-get update -qq >/dev/null 2>&1
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gcc libc6-dev >/dev/null 2>&1
    gcc -shared -fPIC -O2 -o /out/fallocate_shim.so /src/fallocate_shim.c -ldl
  '
fi

LD_LIBRARY_PATH="$BIN" ldd "$BIN/lazyfs" | grep -E 'fuse|pcache|not found' || true
ls -lh "$BIN" "$TOOLS/fallocate_shim.so"
echo "LazyFS ready under $BIN"
