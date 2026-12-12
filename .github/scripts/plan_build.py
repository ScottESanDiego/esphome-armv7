"""Compare the upstream build inputs with the inputs recorded in GHCR."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys


ESPHOME = "esphome/esphome"
DOCKER_BASE = "esphome/docker-base"
LABEL_PREFIX = "io.github.esphome-armv7."


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def resolve_commit(repository, tag):
    return command("gh", "api", f"repos/{repository}/commits/tags/{tag}", "--jq", ".sha").strip()


def read_dockerfile(repository, path, commit):
    return command(
        "gh", "api", "-H", "Accept: application/vnd.github.raw+json",
        f"repos/{repository}/contents/{path}?ref={commit}",
    )


def base_revision(dockerfile):
    version = re.search(r"^ARG BUILD_BASE_VERSION=([\w.-]+)\s*$", dockerfile, re.MULTILINE)
    source = re.search(
        r"^FROM ghcr\.io/esphome/docker-base:debian-\$\{BUILD_BASE_VERSION\} AS base-source-docker\s*$",
        dockerfile,
        re.MULTILINE | re.IGNORECASE,
    )
    if not version or not source:
        raise ValueError("ESPHome changed its Docker base layout. Review the ARMv7 build.")
    return version[1]


def prepare_base(dockerfile):
    source = re.search(r"^FROM ([^\s$]+) AS base[ \t]*$", dockerfile, re.MULTILINE | re.IGNORECASE)
    if not source:
        raise ValueError("Could not find a literal upstream FROM image for the base stage.")
    remaining = dockerfile[source.end():]
    next_stage = re.search(r"^FROM[ \t]", remaining, re.MULTILINE | re.IGNORECASE)
    base_end = next_stage.start() if next_stage else len(remaining)
    # Let apt select a compatible package set from the Python parent's Debian repositories.
    base_stage = re.sub(
        r"(?<!\S)apt(?:-get)?[ \t]+install\b(?:[^&;\n\\]|\\\n)*",
        lambda install: re.sub(r"(?<!\S)([a-z0-9][a-z0-9+.:-]*)=[^\s\\]+", r"\1", install[0]),
        remaining[:base_end],
    )
    recipe = (
        dockerfile[:source.start()]
        + f"ARG BASE_PARENT={source[1]}\nFROM ${{BASE_PARENT}} AS base"
        + base_stage
        + remaining[base_end:]
    )
    return source[1], recipe


def inspect_image(reference, *, missing_ok=False):
    try:
        details = command(
            "docker", "buildx", "imagetools", "inspect", reference,
            "--format", "{{.Manifest.Digest}}\n{{json .Image}}",
        )
    except subprocess.CalledProcessError as error:
        if missing_ok and error.stderr.strip() == f"ERROR: {reference}: not found":
            return None, {}
        raise
    digest, config = details.split("\n", 1)
    return digest, json.loads(config)


def armv7_reference(reference):
    manifest = json.loads(command("docker", "buildx", "imagetools", "inspect", "--raw", reference))

    def is_armv7(platform):
        return (platform.get("os"), platform.get("architecture"), platform.get("variant")) == (
            "linux", "arm", "v7",
        )

    if "manifests" in manifest:
        for image in manifest["manifests"]:
            if is_armv7(image.get("platform", {})):
                return f"{reference.split('@', 1)[0]}@{image['digest']}"
    else:
        digest, config = inspect_image(reference)
        if is_armv7(config):
            return f"{reference.split('@', 1)[0]}@{digest}"
    raise ValueError(f"{reference} has no linux/arm/v7 image.")


def labels(config):
    return config.get("config", {}).get("Labels") or {}


def plan():
    repo = os.environ["GITHUB_REPOSITORY"].lower()
    image = f"ghcr.io/{repo}"
    release_tag = os.environ.get("INPUT_VERSION", "").strip()
    if not release_tag:
        release_tag = command("gh", "api", f"repos/{ESPHOME}/releases/latest", "--jq", ".tag_name").strip()
    version = release_tag.removeprefix("v")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+[a-zA-Z0-9_.-]*", version):
        raise ValueError(f"Invalid ESPHome version: {release_tag!r}")
    try:
        source_commit = resolve_commit(ESPHOME, release_tag)
    except subprocess.CalledProcessError as error:
        if release_tag == version or "HTTP 404" not in error.stderr:
            raise
        source_commit = resolve_commit(ESPHOME, version)

    base_version = base_revision(read_dockerfile(ESPHOME, "docker/Dockerfile", source_commit))
    base_commit = resolve_commit(DOCKER_BASE, base_version)
    parent, _ = prepare_base(read_dockerfile(DOCKER_BASE, "debian/Dockerfile", base_commit))
    parent = armv7_reference(parent)
    base = f"{image}/base:debian-{base_version}"

    force = os.environ.get("FORCE") == "true"
    base_digest, base_config = inspect_image(base, missing_ok=True)
    base_labels = labels(base_config)
    build_base = (
        force
        or base_labels.get(LABEL_PREFIX + "base-revision") != base_commit
        or base_labels.get(LABEL_PREFIX + "base-parent") != parent
    )
    _, app_config = inspect_image(f"{image}:{version}", missing_ok=True)
    app_labels = labels(app_config)
    should_build = (
        build_base
        or app_labels.get(LABEL_PREFIX + "esphome-revision") != source_commit
        or app_labels.get(LABEL_PREFIX + "base-digest") != base_digest
    )

    outputs = {
        "image": image,
        "version": version,
        "source_commit": source_commit,
        "base_commit": base_commit,
        "base": base,
        "base_digest": base_digest or "",
        "parent": parent,
        "build_base": str(build_base).lower(),
        "should_build": str(should_build).lower(),
    }
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        for key, value in outputs.items():
            print(f"{key}={value}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(f"- ESPHome `{version}`: {'build' if should_build else 'reuse'}", file=summary)
        print(f"- Base `debian-{base_version}`: {'build' if build_base else 'reuse'}", file=summary)
        print(f"- Upstream ARMv7 image: `{parent}`", file=summary)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 2:
            _, recipe = prepare_base(Path(sys.argv[1]).read_text())
            print(recipe, end="")
        else:
            plan()
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr.strip() or str(error))
    except ValueError as error:
        sys.exit(str(error))
