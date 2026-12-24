import json
import logging
import os
import tomllib
from pathlib import Path

LOGGER = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[2]


def discover_mods() -> list[str]:
    """Discover SDK mods in the repository."""
    mods: list[str] = []

    for path in sorted(REPO_ROOT.glob("*/pyproject.toml")):
        folder = path.parent

        if folder.name.startswith(".") or folder.is_symlink():
            continue

        try:
            with path.open("rb") as file:
                data = tomllib.load(file)
        except (tomllib.TOMLDecodeError, OSError) as exc:
            LOGGER.warning("::warning file=%s::%s", path.relative_to(REPO_ROOT), exc)
            continue

        if "sdkmod" in data.get("tool", {}):
            mods.append(folder.name)

    return mods


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    selected = os.getenv("SELECTED_MOD", "").strip()
    available = discover_mods()

    if selected and selected not in available:
        msg = f"Unknown mod folder: {selected}"
        raise SystemExit(msg)

    if os.getenv("FORCE_LATEST") == "true" and not selected:
        msg = "Force Latest requires a single mod folder."
        raise SystemExit(msg)

    mods = json.dumps([selected] if selected else available)
    LOGGER.info("Discovered mods: %s", mods)

    if output := os.getenv("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as file:
            file.write(f"mods={mods}\n")
