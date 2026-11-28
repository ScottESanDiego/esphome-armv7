# scotte/esphome-armv7

arm/v7 builds of [ESPHome](https://esphome.io), which upstream stopped
shipping in 2025.2 ([esphome#8194](https://github.com/esphome/esphome/pull/8194)).

Published automatically by GitHub Actions to
[`ghcr.io/scottesandiego/esphome-armv7`](https://github.com/users/ScottESanDiego/packages)
for every upstream ESPHome release (weekly check + manual trigger).

```sh
docker pull ghcr.io/scottesandiego/esphome-armv7:latest
docker run -d --net=host -v $PWD/esphome-config:/config \
  --restart=always ghcr.io/scottesandiego/esphome-armv7:latest
# Device Builder dashboard at :6052
```

CLI: `docker run --rm -v $PWD/esphome-config:/config ghcr.io/scottesandiego/esphome-armv7:latest compile livingroom.yaml`
— with the compile caveat below.

## What works on armv7

- Device Builder dashboard (healthcheck-verified)
- `esphome config`, validation, secrets, YAML management
- OTA flashing of already-built firmware, logs, adoption
- All native Python extensions verified: Pillow (jpeg+zlib), cryptography,
  cffi, cbor2, resvg-py, zeroconf, aiohttp

## Compile caveat (the reason upstream dropped armv7)

`esphome compile` does **not** work on armv7. ESPHome's ESP8266 toolchain
ships only for `darwin_arm64/x86_64, linux_aarch64/x86_64, windows_amd64`;
ESP-IDF toolchains likewise have no `linux_armv7l`. This is a hardware-vendor
distribution gap, not something this image can fix. The armv7 container is a
dashboard/controller; build firmware on an x86/ARM64 machine and point the
Device Builder at it as a remote build server (Settings → Send builds).

## How CI works (`.github/workflows/build.yml`)

- Weekly cron + `workflow_dispatch`: compares upstream's latest release tag
  against published ghcr tags; builds only what is missing. No secrets — the
  workflow pushes with its built-in `GITHUB_TOKEN`.
- Builds on the free `ubuntu-24.04-arm` hosted runner: its Neoverse CPU
  executes 32-bit armhf natively, so no QEMU slowdown. A probe falls back to
  `docker/setup-qemu-action` if a future runner image ever drops AArch32.
- The vendored base image is rebuilt only when upstream bumps
  `BUILD_BASE_VERSION`; layer caches persist between runs as `:buildcache`
  tags in ghcr (the GHA cache's 7-day TTL is useless for monthly releases).
- Smoke test (`esphome version` + importing every native extension) gates
  the publish step.

## Rebuilding locally

```sh
./build-armv7.sh 2026.12.0    # pins that tag, builds, smoke-tests
```

Everything runs in containers via docker-in-docker (`docker:dind` on btrfs +
QEMU user-mode emulation registered by `dind-qemu-setup.sh`). Requirements:
docker on the host and a kernel with `CONFIG_BINFMT_MISC`.

## Divergences from upstream (see `Dockerfile.armv7`, `docker-base/Dockerfile`)

- Base image built from the vendored `docker-base/` (upstream publishes it
  for amd64/arm64 only); two apt pins corrected for the armhf pool.
- piwheels as an extra uv index + `--index-strategy unsafe-best-match`.
- Build deps added so no armv7 wheel gap blocks us: rustup stable (Rust-only
  sdists: cbor2, resvg-py, ...), libffi-dev, zlib1g-dev, libjpeg62-turbo-dev,
  cmake — all installed, used, and purged inside a single layer so the
  ~700MB toolchain never persists in the image (the -dev headers stay;
  installed extensions link against their runtimes).
- `BUILD_JOBS` build-arg sizes `CARGO_BUILD_JOBS`/`MAKEFLAGS` (local default
  12, CI passes 4).

## Files

- `.github/workflows/build.yml` — the CI described above
- `Dockerfile.armv7` — patched ESPHome Dockerfile (copied into the clone at build time)
- `docker-base/Dockerfile` — vendored, armhf-patched base image
- `build-armv7.sh` — one-shot local build script (default: latest release)
- `dind-qemu-setup.sh` — QEMU registration inside the dind container
