# ruff: noqa: D103
from __future__ import annotations

from contextlib import ExitStack
from copy import copy
from typing import TYPE_CHECKING, Any, cast

import unrealsdk
from unrealsdk import logging
from unrealsdk.hooks import Block, Type

from .inventory_tools import (
    clear_pending_warning,
    collect_item_codes,
    collect_storage_codes,
    collect_weapon_codes,
    is_pending_warning,
    remove_backed_up_bank_codes,
    remove_backed_up_inv_codes,
    restore_item_codes,
    restore_storage_codes,
    restore_unloadable_items,
    restore_unloadable_weapons,
    restore_weapon_codes,
)
from .item_codes import ItemCodeDecodeError, apply_modded_item_code, get_item_code, portable_save_definition
from .sanity_saver_importer import find_sanity_saver_saves, import_bank, import_inventory, import_stash
from .saves import PlayerSaveData, load_player_save, load_stash_save, save_player_save, save_stash_save
from .settings import IGNORE_LOAD_WARNING, PROTECT_ITEMS, REFRESH_VENDORS, REMOVE_MODDED_GROUND_ITEMS
from .typed_hook import hook
from .ui import LOAD_WARNING_BOX

if TYPE_CHECKING:
    from bl2.WillowGame import (
        PlayerSaveGame,
        PlayerStandIn,
        WillowInventoryManager,
        WillowInventoryStorage,
        WillowItemTypes,
        WillowPickup,
        WillowPlayerController,
        WillowPlayerPawnDataManager,
        WillowSaveGameManager,
        WillowVendingMachine,
        WillowWeaponTypes,
    )
    from common.Engine import Actor, WillowInventoryDefinition
    from unrealsdk.unreal import BoundFunction, WrappedStruct

    ItemDefinitionData = WillowItemTypes.ItemDefinitionData
    WeaponDefinitionData = WillowWeaponTypes.WeaponDefinitionData
    DefinitionData = ItemDefinitionData | WeaponDefinitionData

    WeaponSaveGameData = PlayerSaveGame.WeaponSaveGameData
    InventorySaveGameData = PlayerSaveGame.InventorySaveGameData

    EPlayerDroppability = WillowInventoryDefinition.EPlayerDroppability
    ENetRole = Actor.ENetRole
else:
    EPlayerDroppability = unrealsdk.find_enum("EPlayerDroppability")
    ENetRole = unrealsdk.find_enum("ENetRole")


WILLOW_INVENTORY_MANGER_CLASS = unrealsdk.find_class("WillowInventoryManager")
_disk_saves: list[ExitStack] = []


@hook("WillowGame.WillowPlayerController:GeneratePlayerSaveGame")
def generate_save(obj: WillowPlayerController, _args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    inv_manager = obj.GetPawnInventoryManager()
    if inv_manager is None:
        return

    previous = load_player_save(obj.SaveGameFileId)
    save_data: PlayerSaveData = {
        "weapons": collect_weapon_codes(inv_manager),
        "items": collect_item_codes(obj, inv_manager),
        "bank": previous["bank"],
        "backup": previous["backup"],
    }

    remove_backed_up_inv_codes(save_data)

    save_player_save(obj.SaveGameFileId, save_data)


@hook("WillowGame.WillowSaveGameManager:SaveGame")
def prepare_disk_save(
    _obj: WillowSaveGameManager,
    args: WillowSaveGameManager.SaveGame.args,
    _ret: WillowSaveGameManager.SaveGame.ret,
    _func: WillowSaveGameManager.SaveGame,
) -> None:
    """Remove registered modded assets before disk serialization."""
    restore = ExitStack()
    _disk_saves.append(restore)

    save = args.SaveGame
    if save is None or save.SaveGameId < 0:
        return

    try:
        records = load_player_save(save.SaveGameId)
    except (OSError, ValueError) as exc:
        logging.warning(f"Leaving inventory unchanged for save {save.SaveGameId}: {exc}")
        return

    for entries, field, codes in (
        (save.WeaponData, "WeaponDefinitionData", records["weapons"]),
        (save.ItemData, "DefinitionData", records["items"]),
    ):
        for entry in entries:
            current = getattr(entry, field)
            record = codes.get(str(current.UniqueId))

            if record is None:
                continue

            try:
                portable = portable_save_definition(current, record["code"])
            except (ValueError, RuntimeError) as exc:
                logging.warning(f"Leaving inventory entry {current.UniqueId} unchanged: {exc}")
                continue

            if portable is not None:
                restore.callback(setattr, entry, field, copy(current))
                setattr(entry, field, portable)


@hook("WillowGame.WillowSaveGameManager:SaveGame", Type.POST_UNCONDITIONAL)
def finish_disk_save(*_: Any) -> None:
    """Restore the original definitions after disk serialization."""
    if _disk_saves:
        _disk_saves.pop().close()


@hook("WillowGame.WillowPlayerController:LoadPlayerSaveGame")
def load_save(
    obj: WillowPlayerController,
    args: WillowPlayerController.LoadPlayerSaveGame.args,
    _ret: Any,
    _func: BoundFunction,
) -> None:
    save = args.NewSaveGame
    if save is None:
        return

    if not obj.IsLocalPlayerController():
        restore_unloadable_weapons(save)
        restore_unloadable_items(save)
        return

    if save.SaveGameId < 0:
        return

    save_data = load_player_save(save.SaveGameId)

    try:
        ss_path = find_sanity_saver_saves()
        if ss_path is not None:
            import_inventory(save, save_data, ss_path)
    except (ValueError, OSError, EOFError) as exc:
        logging.error(f"Sanity Saver import failed: {exc}")

    restore_weapon_codes(save, save_data)
    restore_item_codes(save, save_data)
    save_player_save(save.SaveGameId, save_data)


@hook("WillowGame.WillowInventoryStorage:Close")
def close_storage(obj: WillowInventoryStorage, _args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    if not obj.ChestIsOpen:
        return

    outer = cast("WillowInventoryManager | None", obj.Outer)

    if outer is None or not outer.Class._inherits(WILLOW_INVENTORY_MANGER_CLASS):  # noqa: SLF001
        return

    owner = cast("WillowPlayerController | None", outer.GetOwningPlayerController())
    if owner is None or not owner.IsLocalPlayerController():
        return

    if obj == outer.TheBank:
        save_data = load_player_save(owner.SaveGameFileId)
        saver = lambda the_save: save_player_save(owner.SaveGameFileId, the_save)  # noqa: E731

    elif obj == outer.TheStash:
        save_data = load_stash_save()
        saver = save_stash_save

    else:
        return

    save_data["bank"] = collect_storage_codes(obj)
    remove_backed_up_bank_codes(save_data)
    saver(save_data)


@hook("WillowGame.WillowInventoryStorage:Open", Type.POST)
def open_storage(
    obj: WillowInventoryStorage,
    _args: WrappedStruct,
    ret: WillowInventoryStorage.Open.ret,
    _func: BoundFunction,
) -> None:

    if not obj.ChestIsOpen or not ret:
        return

    outer = cast("WillowInventoryManager | None", obj.Outer)

    if outer is None or not outer.Class._inherits(WILLOW_INVENTORY_MANGER_CLASS):  # noqa: SLF001
        return

    owner = cast("WillowPlayerController | None", outer.GetOwningPlayerController())
    if owner is None or not owner.IsLocalPlayerController():
        return

    if obj == outer.TheBank:
        save_data = load_player_save(owner.SaveGameFileId)

        def saver(the_save: PlayerSaveData) -> None:
            save_player_save(owner.SaveGameFileId, the_save)

        try:
            ss_path = find_sanity_saver_saves()
            if ss_path is not None:
                import_bank(obj, owner.SaveGameFileId, save_data, ss_path)
        except (ValueError, OSError, EOFError) as exc:
            logging.error(f"Sanity Saver import failed: {exc}")

    elif obj == outer.TheStash:
        save_data = load_stash_save()
        saver = save_stash_save

        try:
            ss_path = find_sanity_saver_saves()
            if ss_path is not None:
                import_stash(obj, save_data, ss_path)
        except (ValueError, OSError, EOFError) as exc:
            logging.error(f"Sanity Saver import failed: {exc}")

    else:
        return

    restore_storage_codes(obj, save_data)
    saver(save_data)


@hook("WillowGame.WillowPlayerController:ValidateItemDefinition")
@hook("WillowGame.WillowPlayerController:ValidateWeaponDefinition")
def validate_definition(*_: Any) -> tuple[type[Block], bool]:
    return Block, True


@hook("WillowGame.WillowVendingMachine:SetFeaturedItem")
def refresh_vendor(
    obj: WillowVendingMachine,
    _args: WrappedStruct,
    _ret: Any,
    _func: BoundFunction,
) -> type[Block] | None:

    if not REFRESH_VENDORS.value:
        return None
    if obj.Role != ENetRole.ROLE_Authority:
        return None

    refresh_vendor.disable()
    try:
        obj.ResetInventory()
    finally:
        refresh_vendor.enable()

    return Block


@hook("WillowGame.WillowPlayerController:LoadPlayerSaveGame", Type.POST)
def post_load_save(
    obj: WillowPlayerController,
    _args: WillowPlayerController.LoadPlayerSaveGame.args,
    _ret: Any,
    _func: BoundFunction,
) -> None:
    if not obj.IsLocalPlayerController() or not is_pending_warning():
        return
    if not PROTECT_ITEMS.value or IGNORE_LOAD_WARNING.value:
        return
    LOAD_WARNING_BOX.show()
    clear_pending_warning()


@hook("WillowGame.WillowPickup:ShouldSaveInPopulationSystem")
def skip_unserializable_pickup(
    obj: WillowPickup,
    _args: WrappedStruct,
    _ret: Any,
    _func: BoundFunction,
) -> tuple[type[Block], bool] | None:
    if not REMOVE_MODDED_GROUND_ITEMS.value or not obj.bCanBeSavedAcrossLevelTransition:
        return None

    item = obj.Inventory
    try:
        if item is not None and get_item_code(item) is not None:
            return Block, False
    except ItemCodeDecodeError as exc:
        unrealsdk.logging.error(f"Could not check ground pickup for serialization: {exc}")

    return None


@hook("WillowGame.WillowPlayerPawnDataManager:LoadPlayerPawnDataAsync")
def load_data_async(  # noqa: C901, PLR0912
    _obj: WillowPlayerPawnDataManager,
    args: WillowPlayerPawnDataManager.LoadPlayerPawnDataAsync.args,
    _ret: Any,
    _func: BoundFunction,
) -> None:
    if args.Payload is None or not args.Payload.Class._inherits(unrealsdk.find_class("PlayerStandIn")):  # noqa: SLF001
        return
    standin = cast("PlayerStandIn", args.Payload)
    if standin.WorldInfo.GetStreamingPersistentMapName() != "menumap":
        return

    save = standin.SaveGame
    if save is None or save.SaveGameId < 0:
        return

    try:
        save_data = load_player_save(save.SaveGameId)
    except (ValueError, OSError):
        return

    for weapon in save.WeaponData:
        if weapon.QuickSlot == 0:
            continue
        record = save_data["weapons"].get(str(weapon.WeaponDefinitionData.UniqueId))
        if record is None:
            continue

        try:
            def_data, missing = apply_modded_item_code(record["code"], weapon.WeaponDefinitionData, warn_missing=False)
            def_data = cast("WeaponDefinitionData", def_data)
        except ItemCodeDecodeError:
            continue

        if not missing:
            weapon.WeaponDefinitionData = def_data

    for item in save.ItemData:
        if not item.bEquipped:
            continue
        record = save_data["items"].get(str(item.DefinitionData.UniqueId))
        if record is None:
            continue

        try:
            def_data, missing = apply_modded_item_code(record["code"], item.DefinitionData, warn_missing=False)
            def_data = cast("ItemDefinitionData", def_data)
        except ItemCodeDecodeError:
            continue

        if not missing:
            item.DefinitionData = def_data
