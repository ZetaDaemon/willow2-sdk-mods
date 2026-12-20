# I dont want to support constructor as a whole, you should be using command extenstions.
# But snowbound is cool, and it's a bit late for it to port now so it gets support.

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Any

import legacy_compat

from .object_management import initialise_cloned_package, register_asset_for_netsync

if TYPE_CHECKING:
    from collections.abc import Generator

    from unrealsdk.unreal import UObject


class _ConstructorSDK:
    """Delegate SDK calls while recording successful constructions in this scope."""

    def __init__(self, sdk: Any, created: list[UObject]) -> None:
        self._sdk = sdk
        self._created = created

    def __getattr__(self, name: str) -> Any:
        return getattr(self._sdk, name)

    def ConstructObject(self, *args: Any, **kwargs: Any) -> UObject | None:  # noqa: N802
        """Preserve the legacy calling convention and its None failure result."""
        obj = self._sdk.ConstructObject(*args, **kwargs)
        if obj is not None:
            self._created.append(obj)
        return obj


@contextmanager
def _capture_constructor() -> Generator[None]:
    # The SDK imports Mods.Constructor after modern libraries have loaded.
    mod = getattr(legacy_compat.Mods, "Snowbound", None)
    if mod is None:
        yield
        return

    created: list[UObject] = []
    with ExitStack() as restore:
        for name in ("constructor", "pawns"):
            module = getattr(mod, name, None)
            if module is None:
                continue
            sdk = module.unrealsdk
            restore.callback(setattr, module, "unrealsdk", sdk)
            module.unrealsdk = _ConstructorSDK(sdk, created)
        yield

    # Legacy UObject overrides have been removed by the time we get here.
    for obj in created:
        initialise_cloned_package(obj)
        register_asset_for_netsync(obj)


def install() -> None:
    """Enter first so registration runs after the SDK restores modern UObject access."""
    if not legacy_compat.ENABLED:
        return

    handlers = legacy_compat.compat_handlers
    if _capture_constructor not in handlers:
        handlers.insert(0, _capture_constructor)
