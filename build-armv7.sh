#!/bin/sh
# Build scotte/esphome-armv7:<version> — an arm/v7 build of ESPHome, which
# upstream stopped shipping in 2025.2. Runs entirely in containers via
# docker-in-docker (the host kernel here lacks overlayfs and, on older builds,
# binfmt_misc-friendly setup; dind keeps everything self-contained).
#
# CI (.github/workflows/build.yml) publishes ghcr.io builds of the same files;
# this script is for local builds, e.g. to test a patch before pushing.
#
# Usage: ./build-armv7.sh [version]     e.g. ./build-armv7.sh 2026.12.0
#        (default: the newest esphome release tag)
set -e
cd "$(dirname "$0")"

VERSION=${1:-$(curl -fsSL https://api.github.com/repos/esphome/esphome/releases/latest | sed -n 's/.*"tag_name": "\(.*\)".*/\1/p')}
BASE_IMG=esphome-docker-base-armv7:local
DIND=esphome-dind
IMAGE=scotte/esphome-armv7:${VERSION}

echo "== Building ${IMAGE} =="

# 1. Re-clone the pinned esphome source (the armv7 Dockerfile and docker-base/
#    are vendored in this repo, not sed-patched from upstream clones).
rm -rf esphome
git clone -q --depth 1 --branch "${VERSION}" https://github.com/esphome/esphome.git esphome
cp Dockerfile.armv7 esphome/docker/Dockerfile.armv7

# 2. Bring up the dind builder. --bridge/--iptables off: this kernel lacks the
# iptables-nft modules dockerd wants; builds run with host networking instead.
# btrfs storage: the host fs is btrfs and the kernel has no CONFIG_OVERLAY_FS.
docker rm -f "$DIND" >/dev/null 2>&1 || true
docker volume rm esphome-dind-data >/dev/null 2>&1 || true
docker volume create esphome-dind-data >/dev/null
docker run -d --privileged --name "$DIND" --restart=no \
    -v "$PWD":/work -v esphome-dind-data:/var/lib/docker \
    docker:dind --iptables=false --ip6tables=false --bridge=none \
    --storage-driver=btrfs --feature containerd-snapshotter=false >/dev/null
sleep 10
# Use the daemon's own builder (its image store must see the locally built
# base image) with host networking, since bridge/iptables are disabled.
docker exec "$DIND" docker buildx use default >/dev/null 2>&1 || true

# 3. Register QEMU for armv7 inside dind's init mount namespace.
sh dind-qemu-setup.sh

# 4. Base image (upstream publishes docker-base for amd64/arm64 only).
docker exec "$DIND" docker buildx build --platform linux/arm/v7 --network=host \
    --target base -t "$BASE_IMG" --load /work/docker-base

# 5. The image itself.
docker exec "$DIND" docker buildx build --platform linux/arm/v7 --network=host \
    -f /work/esphome/docker/Dockerfile.armv7 \
    --build-arg BUILD_TYPE=docker --build-arg BUILD_VERSION="$VERSION" \
    --build-arg BASE_IMAGE="$BASE_IMG" \
    -t "$IMAGE" -t "scotte/esphome-armv7:latest" --load /work/esphome

# 6. Smoke tests.
echo "== Smoke tests =="
docker exec "$DIND" docker run --rm --network=host --platform linux/arm/v7 "$IMAGE" version
docker exec "$DIND" docker run --rm --network=host --platform linux/arm/v7 \
    "$IMAGE" compile --help >/dev/null && echo "cli-ok"

echo
echo "Done: $IMAGE (in the $DIND daemon's store)."
echo "To export for the host docker:"
echo "  docker exec $DIND docker save $IMAGE -o /work/esphome-armv7-${VERSION}.tar"
echo "  docker load -i esphome-armv7-${VERSION}.tar"
