from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import unrealsdk
from mods_base import Library, build_mod, hook
from unrealsdk.hooks import Block

# Inventory Saver is a requirement as otherwise item's in saves will break.
# for Coop Lib itself it doesnt use Inventory Saver, just ensure it's installed.
import inventory_saver  # noqa: F401

from .object_management import (
    build_asset_library,
    gen_net_ids,
    is_mod_item_set,
    is_mod_sku,
    is_modded_asset,
    register_asset_for_netsync,
)

if TYPE_CHECKING:
    from common.Engine import WillowInventory, WorldInfo
    from common.WillowGame import WillowItem, WillowPlayerController, WillowWeapon

    ENetMode = WorldInfo.ENetMode
else:
    ENetMode = unrealsdk.find_enum("ENetMode")


# Constructor is loaded later by the legacy mod loader.
try:
    from .snowbound_integration import install
except ModuleNotFoundError as exc:
    if exc.name != "legacy_compat":
        raise
else:
    install()

# Optionally wrap CE's clone_object function and provide commands.
try:
    from .ce_integration import netsync, register_asset_package
except ModuleNotFoundError as exc:
    if exc.name != "command_extensions":
        raise

    commands = []
else:
    commands = [netsync, register_asset_package]

__all__ = ["is_mod_sku", "is_modded_asset", "register_asset_for_netsync"]


@hook("WillowGame.WillowPlayerController:LoadPlayerSaveGame")  # ty: ignore[invalid-argument-type]
def load_player_save_game(
    obj: WillowPlayerController,
    args: WillowPlayerController.LoadPlayerSaveGame.args,
    *_: Any,
) -> None:
    """Register netsync objects during host or standalone loading."""
    if not obj.IsLocalPlayerController() or obj.WorldInfo.NetMode == ENetMode.NM_Client or args.NewSaveGame is None:
        return

    gen_net_ids()
    build_asset_library()


@hook("Engine.PlayerController:ClientTravel")
def client_travel(
    obj: WillowPlayerController,
    *_: Any,
) -> None:
    """Register netsync objects before travelling to a host."""
    if not obj.IsLocalPlayerController():
        return

    gen_net_ids()
    build_asset_library()


@hook("Engine.WillowInventory:IsDLCRequirementMet")
def is_dlc_requirement_met(
    obj: WillowInventory,
    *_: Any,
) -> tuple[type[Block], bool] | None:
    """Force dlc check true for mod dlcs."""
    balance = cast("WillowWeapon|WillowItem", obj).DefinitionData.BalanceDefinition
    if balance is None:
        return None

    item_set = balance.DlcItemSet
    if item_set is None:
        return None

    if is_mod_item_set(item_set):
        return Block, True
    return None


build_mod(cls=Library, commands=commands)
