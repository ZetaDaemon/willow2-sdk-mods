from __future__ import annotations

import argparse
from functools import wraps
from typing import TYPE_CHECKING, Any, cast

import unrealsdk
from command_extensions import autoregister
from command_extensions.builtins import clone, obj_name_splitter, parse_object
from mods_base import Library, build_mod, command, hook
from unrealsdk.hooks import Block

# Inventory Saver is a requirement as otherwise item's in saves will break.
# for Coop Lib itself it doesnt use Inventory Saver, just ensure it's installed.
import inventory_saver  # noqa: F401

from . import object_management
from .object_management import (
    build_asset_library,
    gen_net_ids,
    initialise_cloned_package,
    is_mod_item_set,
    register_asset_for_netsync,
)
from .object_management import is_mod_sku as is_mod_sku
from .object_management import is_modded_asset as is_modded_asset

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from bl2.Engine import WillowInventory, WorldInfo
    from bl2.WillowGame import WillowPlayerController
    from unrealsdk.unreal import UObject

    ENetMode = WorldInfo.ENetMode
else:
    ENetMode = unrealsdk.find_enum("ENetMode")


def wrap_clone_object[**P](clone_object: Callable[P, UObject | None]) -> Callable[P, UObject | None]:
    """Wrap the clone object function for the CE command.

    Publish cloned package identities now, before the client starts travel.
    Defer slot assignment until all mods have had a chance to register objects.
    """

    @wraps(clone_object)
    def inner(*args: P.args, **kwargs: P.kwargs) -> UObject | None:
        cloned = clone_object(*args, **kwargs)
        if cloned is None:
            return None
        initialise_cloned_package(cloned)
        register_asset_for_netsync(cloned)
        return cloned

    return inner


clone.clone_object = wrap_clone_object(clone.clone_object)  # ty: ignore[invalid-assignment]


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
    balance = obj.DefinitionData.BalanceDefinition
    if balance is None:
        return None

    item_set = balance.DlcItemSet
    if item_set is None:
        return None

    if is_mod_item_set(item_set):
        return Block, True
    return None


class UObjectAction(argparse.Action):
    """Action that looks up a UObject."""

    def __call__(  # noqa: D102
        self,
        parser: argparse.ArgumentParser,  # noqa: ARG002
        namespace: argparse.Namespace,
        values: str | Sequence[Any] | None,
        option_string: str | None = None,  # noqa: ARG002
    ) -> None:
        obj = parse_object(cast("str", values))
        setattr(namespace, self.dest, obj)


@autoregister
@command(description="Register an object to be network synced.", splitter=obj_name_splitter)
def netsync(args: argparse.Namespace) -> None:  # noqa: D103
    if args.obj is None:
        return
    register_asset_for_netsync(args.obj)


netsync.add_argument("obj", help="The object to netsync.", action=UObjectAction)


@autoregister
@command(description="Register a package for a new entry in the asset database.", splitter=obj_name_splitter)
def register_asset_package(args: argparse.Namespace) -> None:  # noqa: D103
    if args.package is None:
        return
    object_management.register_asset_package(args.package, args.mod_name)


register_asset_package.add_argument("package", help="The object to netsync.", action=UObjectAction)
register_asset_package.add_argument("mod_name", help="The mod name to use for the package")

build_mod(cls=Library)
