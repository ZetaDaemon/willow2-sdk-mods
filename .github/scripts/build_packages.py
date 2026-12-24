"""Compile WPB packages for a release, or preview archive paths from the CLI."""

import logging
import subprocess
import tomllib
from argparse import ArgumentParser
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
REFERENCES = REPO_ROOT / ".references"
LOGGER = logging.getLogger(__name__)


def _names(values: object, key: str) -> list[str]:
    if not isinstance(values, list) or not values or not all(isinstance(v, str) and v.strip() for v in values):
        msg = f"WPB requires a non-empty list of strings for {key}"
        raise ValueError(msg)
    return values


def _relative(value: str) -> Path:
    path = Path(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        msg = f"Expected a mod-relative WPB path, got {value!r}"
        raise ValueError(msg)
    return path


def _targets(folder: Path, packages: list[str]) -> dict[str, Path]:
    targets: dict[str, Path] = {}
    for package in packages:
        source = (folder / _relative(package)).resolve()
        if not source.is_relative_to(folder):
            msg = f"Package outside mod directory: {source}"
            raise ValueError(msg)
        with (source / "package.toml").open("rb") as stream:
            name = tomllib.load(stream)["name"]
        if not isinstance(name, str) or not name.isidentifier() or name.casefold() in targets:
            msg = f"Invalid or duplicate WPB package name: {name!r}"
            raise ValueError(msg)
        targets[name.casefold()] = source
    return targets


def _compile(game: str, targets: dict[str, Path], dest: Path, *, compress: bool) -> list[Path]:
    refs = REFERENCES / game
    if not refs.is_dir():
        msg = f"Missing WPB references: {refs}"
        raise FileNotFoundError(msg)
    dest.mkdir()
    command = [
        "willow-package-builder",
        game,
        *map(str, targets.values()),
        "--reference-path",
        str(refs),
        "--output",
        str(dest),
        "--ignore-warning",
        "invalid-reference-default",
    ]
    if compress:
        command.append("--compress")
    LOGGER.info("Building %s for %s", ", ".join(targets), game)
    subprocess.run(command, cwd=dest, check=True)  # noqa: S603

    packages = sorted(dest.glob("*.upk"))
    missing = targets.keys() - {p.stem.casefold() for p in packages}
    if missing:
        msg = f"WPB produced no UPK for {game}: {sorted(missing)}"
        raise FileNotFoundError(msg)
    files = []
    for package in packages:
        for path in (package, package.with_suffix(".manifest.json")):
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                msg = f"Missing or invalid WPB output: {path}"
                raise ValueError(msg)
            files.append(path)
    return files


@contextmanager
def build_packages(mod_folder: Path, data: dict[str, Any]) -> Generator[dict[Path, Path]]:
    """Yield temporary file paths mapped to archive paths, including the mod folder."""
    folder = mod_folder.resolve()
    tools = data.get("tool", {})
    release = tools.get("sdkmod_release_script", {})
    if "wpb" not in release:
        yield {}
        return

    config = release["wpb"]
    default_games = tools.get("sdkmod", {}).get("supported_games")
    games = [g.lower() for g in _names(config.get("games", default_games), "games")]
    if set(games) - {"bl2", "tps"} or len(set(games)) != len(games):
        msg = f"Expected distinct WPB games from bl2 and tps, got {games}"
        raise ValueError(msg)
    targets = _targets(folder, _names(config.get("packages"), "packages"))
    output = Path(folder.name) / _relative(config.get("output", "Packages"))
    compress = config.get("compress", False)
    if not isinstance(compress, bool):
        msg = "WPB compress must be a boolean"
        raise TypeError(msg)

    with TemporaryDirectory(prefix="wpb-") as tmp:
        assets = {}
        for game in games:
            directory = output / game if len(games) > 1 else output
            for source in _compile(game, targets, Path(tmp) / game, compress=compress):
                assets[source] = directory / source.name
        yield assets


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mod", type=Path, help="Mod directory containing pyproject.toml")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with (args.mod / "pyproject.toml").open("rb") as stream:
        metadata = tomllib.load(stream)
    with build_packages(args.mod, metadata) as built:
        for destination in built.values():
            LOGGER.info("Archive entry: %s", destination)
        LOGGER.info("%d generated files verified. Preview only.", len(built))
