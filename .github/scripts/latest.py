# ruff: noqa: INP001
import json
import logging
import os
import subprocess
import tomllib
from pathlib import Path
from zipfile import ZipFile

from packaging.version import Version

LOGGER = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[2]
DIST = REPO_ROOT / "dist"
MANIFEST = REPO_ROOT / "versions.json"


def get_mod_version(archive: Path) -> Version:
    """Read the project version from a packaged SDK mod."""
    with ZipFile(archive) as package:
        metadata = package.read(f"{archive.stem}/pyproject.toml")
        data = tomllib.loads(metadata.decode("utf-8"))

    return Version(data["project"]["version"])


def get_updates(versions: dict[str, str]) -> dict[Path, Version]:
    """Find successfully built mods requiring publication."""
    updates: dict[Path, Version] = {}

    selected = os.getenv("SELECTED_MOD", "").strip()
    force = os.getenv("FORCE_LATEST") == "true"

    for archive in sorted(DIST.iterdir()):
        if selected and archive.stem != selected:
            continue

        if archive.suffix not in {".sdkmod", ".zip"}:
            continue

        name = archive.stem
        version = get_mod_version(archive)
        previous = versions.get(name)

        if previous is None:
            LOGGER.info("New mod: %s v%s", name, version)
        elif version > Version(previous):
            LOGGER.info("Updating %s: %s -> %s", name, previous, version)
        elif force and name == selected and version == Version(previous):
            LOGGER.info("Force rebuilding %s v%s", name, version)
        else:
            LOGGER.info("Skipping %s: %s <= %s", name, version, previous)
            continue

        updates[archive] = version

    return updates


def gh(*args: str) -> str:
    """Execute a GitHub CLI command and return its output."""
    return subprocess.check_output(  # noqa: S603
        ["gh", *args],  # noqa: S607
        cwd=REPO_ROOT,
        text=True,
    ).strip()


def get_published_versions() -> dict[str, str]:
    """Retrieve the version manifest from the Latest release."""
    tags = gh(
        "api",
        "--paginate",
        "repos/{owner}/{repo}/releases?per_page=100",
        "--jq",
        ".[].tag_name",
    ).splitlines()

    if "latest" not in tags:
        LOGGER.info("No Latest release exists yet.")
        return {}

    manifest = gh(
        "release",
        "download",
        "latest",
        "--pattern",
        MANIFEST.name,
        "--output",
        "-",
    )

    versions = json.loads(manifest)

    if not isinstance(versions, dict) or not versions:
        msg = "Invalid version manifest on Latest release."
        raise ValueError(msg)

    LOGGER.info("Found %d published mods.", len(versions))
    return versions


def get_release_row(name: str, version: str) -> str:
    """Generate a Markdown table row with a direct download link."""
    metadata = REPO_ROOT / name / "pyproject.toml"

    with metadata.open("rb") as file:
        tools = tomllib.load(file)["tool"]

    display_name = tools["sdkmod"]["name"]
    as_zip = tools["sdkmod_release_script"].get("as_zip", False)
    extension = "zip" if as_zip else "sdkmod"

    repository = os.environ["GITHUB_REPOSITORY"]
    url = f"https://github.com/{repository}/releases/download/latest/{name}.{extension}"

    return f"| [{display_name}]({url}) | {version} |"


def publish_latest(versions: dict[str, str], updates: dict[Path, Version], sha: str) -> None:
    """Publish passing version bumps while retaining unchanged mods."""
    merged = versions | {path.stem: str(version) for path, version in updates.items()}
    MANIFEST.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assets = [str(path) for path in updates]

    notes = "\n".join(
        [
            "| Mod | Version |",
            "| --- | --- |",
            *(get_release_row(name, version) for name, version in sorted(merged.items())),
        ],
    )

    if not updates:
        if versions:
            LOGGER.info("Refreshing Latest release description.")
            gh("release", "edit", "latest", "--notes", notes)
        return

    if not versions:
        LOGGER.info("Creating Latest with %d mods.", len(assets))
        gh(
            "release",
            "create",
            "latest",
            "--target",
            sha,
            "--title",
            "Latest",
            "--notes",
            notes,
            "--latest",
            *assets,
            str(MANIFEST),
        )
        return

    LOGGER.info("Updating %d mods on Latest.", len(assets))
    gh("release", "upload", "latest", *assets, "--clobber")
    gh("release", "upload", "latest", str(MANIFEST), "--clobber")
    gh("release", "edit", "latest", "--notes", notes)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    published_versions = get_published_versions()
    pending_updates = get_updates(published_versions)

    publish_latest(published_versions, pending_updates, os.environ["GITHUB_SHA"])
