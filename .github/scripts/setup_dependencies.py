# ruff: noqa: INP001  # Standalone workflow script.
import tomllib
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[2]
GAMESTUBS = REPO_ROOT / ".gamestubs"
DEPENDENCIES = REPO_ROOT / ".dependencies"

gamestubs_url = "https://raw.githubusercontent.com/Justin99x/bl-py-stubs/HEAD/gamestubs.zip"

if not GAMESTUBS.exists():
    with urlopen(gamestubs_url, timeout=30) as response, ZipFile(BytesIO(response.read())) as archive:
        for member in archive.infolist():
            member.filename = member.filename.removeprefix("gamestubs/")
            if member.filename:
                archive.extract(member, GAMESTUBS)

with (REPO_ROOT / "pyproject.toml").open("rb") as config:
    dependencies = tomllib.load(config)["tool"]["sdkmod_release_script"]["dependencies"]

for name, dependency in dependencies.items():
    destination = DEPENDENCIES / name
    if destination.exists():
        continue

    url = f"https://codeload.github.com/{dependency['repository']}/zip/{dependency['ref']}"
    prefix = dependency["path"].rstrip("/") + "/"

    with urlopen(url, timeout=60) as response, ZipFile(BytesIO(response.read())) as archive:
        for member in archive.infolist():
            relative = member.filename.partition("/")[2]

            if relative.startswith(prefix) and not member.is_dir():
                member.filename = relative.removeprefix(prefix)
                archive.extract(member, destination)

    if not (destination / "__init__.py").is_file():
        msg = f"Could not find {name} in {url}"
        raise FileNotFoundError(msg)
