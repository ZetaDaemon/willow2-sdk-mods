# ruff: noqa: INP001  # Standalone workflow script.
import itertools
import tomllib
from argparse import ArgumentParser, ArgumentTypeError
from pathlib import Path
from typing import Any, cast
from zipfile import ZIP_DEFLATED, ZipFile

from build_packages import build_packages

REPO_ROOT = Path(__file__).resolve().parents[2]


def dir_path_arg(arg: str) -> Path:
    """Argparse type converter which ensures the arg is a valid directory.

    Args:
        arg: The arg to try parse.

    Returns:
        The corresponding path.

    """
    path = Path(arg)
    if not path.is_dir():
        msg = f"'{path}' is not a valid directory"
        raise ArgumentTypeError(msg)
    return path.resolve()


if __name__ == "__main__":
    parser = ArgumentParser(description="Prepare the release zips.")
    parser.add_argument(
        "folders",
        nargs="*",
        type=dir_path_arg,
        help="The mod folders to zip. Leave empty to try all.",
    )
    args = parser.parse_args()
    mod_folders = cast("list[Path]", args.folders) or (x for x in REPO_ROOT.iterdir() if x.is_dir())

    for mod_folder in mod_folders:
        if mod_folder.name.startswith("."):
            continue
        if not (mod_folder / "pyproject.toml").exists():
            continue

        data: dict[str, dict[str, Any]] = tomllib.load(
            (mod_folder / "pyproject.toml").open("rb"),
        )
        sdkmod_release_script: dict = data.get("tool", {}).get(
            "sdkmod_release_script",
            {},
        )
        as_zip = sdkmod_release_script.get("as_zip", False)
        file_types = sdkmod_release_script.get("files", [])

        output_file = mod_folder.with_suffix(".zip" if as_zip else ".sdkmod")

        with (
            build_packages(mod_folder, data) as packages,
            ZipFile(output_file, "w", ZIP_DEFLATED, compresslevel=9) as zip_file,
        ):
            zip_file.write(
                mod_folder / "pyproject.toml",
                f"{mod_folder.name}/pyproject.toml",
            )

            for file in itertools.chain.from_iterable(mod_folder.glob(pattern) for pattern in file_types):
                zip_file.write(file, mod_folder.name / file.relative_to(mod_folder))

            for source, destination in packages.items():
                zip_file.write(source, destination)

        with ZipFile(output_file) as archive:
            if corrupt_file := archive.testzip():
                msg = f"Corrupt file in {output_file.name}: {corrupt_file}"
                raise ValueError(msg)

            if f"{mod_folder.name}/__init__.py" not in archive.namelist():
                msg = f"Missing __init__.py in {output_file.name}"
                raise ValueError(msg)
