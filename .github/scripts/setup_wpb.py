"""Select and verify private WPB references for one SDK mod matrix job."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "ZetaDaemon/willow-class-references"


def games_for(folder: Path) -> list[str]:
    """Mirror build_packages.py, including its supported_games fallback."""
    with (folder / "pyproject.toml").open("rb") as stream:
        tools = tomllib.load(stream).get("tool", {})
    release = tools.get("sdkmod_release_script", {})
    if "wpb" not in release:
        return []
    values = release["wpb"].get("games", tools.get("sdkmod", {}).get("supported_games"))
    if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
        msg = "WPB requires games or tool.sdkmod.supported_games"
        raise ValueError(msg)
    games = [v.lower() for v in values]
    if set(games) - {"bl2", "tps"} or len(set(games)) != len(games):
        msg = f"Expected distinct WPB targets bl2 or tps, got {games}"
        raise ValueError(msg)
    return games


def download(folder: Path, filename: str) -> Path:
    """Fetch a single private release asset with the step's read-only credential."""
    subprocess.run(  # noqa: S603
        [  # noqa: S607
            "gh",
            "release",
            "download",
            "latest",
            "--repo",
            REPOSITORY,
            "--pattern",
            filename,
            "--dir",
            str(folder),
        ],
        check=True,
    )
    return folder / filename


def fetch(games: list[str]) -> str:
    """Check metadata and asset hashes before handing any cache to WPB."""
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        metadata = json.loads(download(folder, "metadata.json").read_text(encoding="utf-8"))["games"]
        python = f"{sys.version_info.major}.{sys.version_info.minor}"
        for game in games:
            if game not in metadata or metadata[game]["python_version"] != python:
                msg = f"Missing or incompatible {game} reference cache for Python {python}"
                raise ValueError(msg)
        tags = {metadata[game]["wpb_version"] for game in games}
        if len(tags) != 1:
            msg = f"Mixed WPB versions: {sorted(tags)}. Refresh the private caches first."
            raise ValueError(msg)
        tag = tags.pop()
        if not re.fullmatch(r"v?\d+(?:\.\d+)+", tag):
            msg = f"Invalid WPB release tag: {tag}"
            raise ValueError(msg)

        for game in games:
            path = download(folder, f"{game}.zip")
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != metadata[game]["sha256"]:
                msg = f"Checksum mismatch for {game}. Retry after the cache release finishes."
                raise ValueError(msg)
            with ZipFile(path) as archive:
                for entry in archive.namelist():
                    if not entry.startswith(f"{game}/") or ".." in Path(entry).parts or "\\" in entry:
                        msg = f"Unexpected cache entry: {entry}"
                        raise ValueError(msg)
                archive.extractall(ROOT / ".references")
        return tag


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("detect", "fetch"))
    parser.add_argument("mod", type=Path)
    args = parser.parse_args()
    games = games_for(args.mod)
    result = f"required={str(bool(games)).lower()}" if args.action == "detect" else f"tag={fetch(games)}"
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(result + "\n")
