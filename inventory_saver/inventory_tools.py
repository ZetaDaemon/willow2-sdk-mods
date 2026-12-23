from __future__ import annotations

from typing import TYPE_CHECKING, cast

import unrealsdk
from unrealsdk import logging

from .item_codes import (
    SERIAL_SKU_OFFSET,
    SERIAL_TYPE_OFFSET,
    WEAPON_SERIAL_FLAG,
    WILLOW_ITEM_CLASS,
    WILLOW_WEAPON_CLASS,
    ItemCodeDecodeError,
    apply_modded_item_code,
    decode_modded_item_code,
    get_item_code,
    unpack_mod_serial,
)
from .saves import InvItemSaveData, ItemSaveData, PlayerSaveData, PlayerSaveItems, WeaponSaveData
from .settings import PROTECT_ITEMS

if TYPE_CHECKING:
    from collections.abc import Callable

    from bl2.WillowGame import WillowInventoryManager as Bl2_WillowInventoryManager
    from common.Engine import WillowInventoryDefinition
    from common.WillowGame import (
        PlayerSaveGame,
        WillowInventoryStorage,
        WillowItem,
        WillowItemTypes,
        WillowPlayerController,
        WillowWeapon,
        WillowWeaponTypes,
    )
    from tps.WillowGame import WillowInventoryManager as Tps_WillowInventoryManager

    type WillowInventoryManager = Bl2_WillowInventoryManager | Tps_WillowInventoryManager

    WeaponDefinitionData = WillowWeaponTypes.WeaponDefinitionData
    ItemDefinitionData = WillowItemTypes.ItemDefinitionData
    WeaponSaveGameData = PlayerSaveGame.WeaponSaveGameData
    InventorySaveGameData = PlayerSaveGame.InventorySaveGameData

    ItemDefinitionData = WillowItemTypes.ItemDefinitionData
    WeaponDefinitionData = WillowWeaponTypes.WeaponDefinitionData
    DefinitionData = ItemDefinitionData | WeaponDefinitionData

    WeaponSaveGameData = PlayerSaveGame.WeaponSaveGameData
    InventorySaveGameData = PlayerSaveGame.InventorySaveGameData

    EPlayerDroppability = WillowInventoryDefinition.EPlayerDroppability
else:
    EPlayerDroppability = unrealsdk.find_enum("EPlayerDroppability")

pending_missing_parts_warning: bool = False


def clear_pending_warning() -> None:  # noqa: D103
    global pending_missing_parts_warning
    pending_missing_parts_warning = False


def is_pending_warning() -> bool:  # noqa: D103
    return pending_missing_parts_warning


def collect_weapon_codes(inv_manager: WillowInventoryManager) -> dict[str, WeaponSaveData]:
    """Get all weapon codes."""
    weapons: dict[str, WeaponSaveData] = {}
    if inv_manager is None:
        return weapons

    *_, weapon_list = inv_manager.GetWeaponList([], True, True, EPlayerDroppability.EPD_CannotDropOrSell, True)  # noqa: FBT003

    for weapon in weapon_list:
        if weapon is None or not weapon.CanBeSaved():
            continue
        code = get_item_code(weapon)
        if code is None:
            continue

        weapons[str(weapon.GetUniqueID())] = {
            "code": code,
            "mark": weapon.Mark,
            "quantity": weapon.Quantity,
            "quick_slot": weapon.QuickSelectSlot,
        }

    return weapons


def collect_item_codes(pc: WillowPlayerController, inv_manager: WillowInventoryManager) -> dict[str, InvItemSaveData]:
    """Get all item codes."""
    items: dict[str, InvItemSaveData] = {}
    if inv_manager is None:
        return items

    *_, item_list = inv_manager.GetItemList(
        [],
        EPlayerDroppability.EPD_CannotDropOrSell,
        bIncludeBackpackTransitions=True,
    )
    *_, item_list = pc.FixAllItemsList(item_list)

    for item in item_list:
        if item is None:
            continue
        code = get_item_code(item)
        if code is None:
            continue
        items[str(item.GetUniqueID())] = {
            "code": code,
            "mark": item.Mark,
            "quantity": item.Quantity,
            "readied": item.bReadied,
        }

    return items


def collect_storage_codes(the_bank: WillowInventoryStorage) -> dict[str, ItemSaveData]:
    """Get all weapon/item codes from a storage."""
    items: dict[str, ItemSaveData] = {}

    item_list = [data.Inventory for data in the_bank.TheChest if data.Inventory is not None]

    for item in item_list:
        if item is None:
            continue
        code = get_item_code(item)
        if code is None:
            continue
        items[str(item.GetUniqueID())] = {
            "code": code,
            "mark": item.Mark,
            "quantity": item.Quantity,
        }

    return items


def remove_backed_up_inv_codes(data: PlayerSaveData) -> None:
    """Remove any backup codes from the save inventory."""
    for weapon_id in data["backup"]["weapons"]:
        if weapon_id in data["weapons"]:
            del data["weapons"][weapon_id]

    for item_id in data["backup"]["items"]:
        if item_id in data["items"]:
            del data["items"][item_id]


def remove_backed_up_bank_codes(data: PlayerSaveData) -> None:
    """Remove any backup codes from the save bank."""
    for item_id in data["backup"]["bank"]:
        if item_id in data["bank"]:
            del data["bank"][item_id]


def _restore_existing_entry[Record: ItemSaveData](
    current: DefinitionData,
    active: dict[str, Record],
    pending: dict[str, Record],
    next_backup: dict[str, Record],
    *,
    protect: bool,
) -> tuple[DefinitionData | None, Record | None]:
    global pending_missing_parts_warning
    item_id = str(current.UniqueId)

    source = active
    record = active.get(item_id)
    if record is None and protect:
        source = pending
        record = pending.get(item_id)
    if record is None:
        return None, None

    try:
        definition, missing = apply_modded_item_code(record["code"], current)
    except ItemCodeDecodeError as exc:
        logging.error(f"Could not decode inventory item {item_id}: {exc}")
        del source[item_id]
        return None, None

    if missing and protect:
        next_backup[item_id] = record
        pending_missing_parts_warning = True
        del source[item_id]
        return None, None

    del source[item_id]
    return definition, record


def _restore_unmatched_backups[Record: ItemSaveData](
    pending: dict[str, Record],
    active: dict[str, Record],
    append_entry: Callable[[DefinitionData, Record], None],
    *,
    protect: bool,
) -> None:
    global pending_missing_parts_warning
    for item_id, record in list(pending.items()):
        try:
            definition, missing = decode_modded_item_code(record["code"])
        except ItemCodeDecodeError as exc:
            logging.error(f"Could not decode inventory item {item_id}: {exc}")
            del pending[item_id]
            continue

        if missing:
            if not protect:
                del pending[item_id]
            else:
                pending_missing_parts_warning = True
            continue

        definition.UniqueId = int(item_id)
        append_entry(definition, record)
        active[item_id] = record
        del pending[item_id]


def restore_weapon_codes(save: PlayerSaveGame, save_data: PlayerSaveData) -> None:
    """Restore weapons from the save.

    Existing item parts are prioritised to allow save editing legitimate parts.
    """

    def append_weapon(definition: DefinitionData, record: WeaponSaveData) -> None:
        save.WeaponData.append(
            cast(
                "WeaponSaveGameData",
                unrealsdk.make_struct(
                    "WeaponSaveGameData",
                    WeaponDefinitionData=definition,
                    QuickSlot=record["quick_slot"],
                    Mark=record["mark"],
                ),
            ),
        )

    new_backups: PlayerSaveItems = {
        "weapons": {},
        "items": save_data["backup"]["items"],
        "bank": save_data["backup"]["bank"],
    }
    new_weapons: dict[str, WeaponSaveData] = {}
    protect = PROTECT_ITEMS.value

    for entry in save.WeaponData:
        current = entry.WeaponDefinitionData

        restored, record = _restore_existing_entry(
            current,
            save_data["weapons"],
            save_data["backup"]["weapons"],
            new_backups["weapons"],
            protect=protect,
        )
        if restored is not None:
            entry.WeaponDefinitionData = cast("WeaponDefinitionData", restored)
            if record is not None:
                new_weapons[str(entry.WeaponDefinitionData.UniqueId)] = record

    pending = save_data["weapons"].copy()
    if protect:
        pending = {**save_data["backup"]["weapons"], **pending}

    _restore_unmatched_backups(pending, new_weapons, append_weapon, protect=protect)

    if protect:
        new_backups["weapons"] |= pending
    save_data["backup"] = new_backups
    save_data["weapons"] = new_weapons


def restore_item_codes(save: PlayerSaveGame, save_data: PlayerSaveData) -> None:
    """Restore items from the save.

    Existing item parts are prioritised to allow save editing legitimate parts.
    """

    def append_item(definition: DefinitionData, record: InvItemSaveData) -> None:
        save.ItemData.append(
            cast(
                "InventorySaveGameData",
                unrealsdk.make_struct(
                    "InventorySaveGameData",
                    DefinitionData=definition,
                    Quantity=record["quantity"],
                    bEquipped=record["readied"],
                    Mark=record["mark"],
                ),
            ),
        )

    new_backups: PlayerSaveItems = {
        "weapons": save_data["backup"]["weapons"],
        "items": {},
        "bank": save_data["backup"]["bank"],
    }
    new_items: dict[str, InvItemSaveData] = {}

    protect = PROTECT_ITEMS.value

    for entry in save.ItemData:
        current = entry.DefinitionData

        restored, record = _restore_existing_entry(
            current,
            save_data["items"],
            save_data["backup"]["items"],
            new_backups["items"],
            protect=protect,
        )
        if restored is not None:
            entry.DefinitionData = cast("ItemDefinitionData", restored)
            if record is not None:
                new_items[str(entry.DefinitionData.UniqueId)] = record

    pending = save_data["items"].copy()
    if protect:
        pending = {**save_data["backup"]["items"], **pending}

    _restore_unmatched_backups(pending, new_items, append_item, protect=protect)

    if protect:
        new_backups["items"] |= pending
    save_data["backup"] = new_backups
    save_data["items"] = new_items


def _restore_storage_chest(
    storage: WillowInventoryStorage,
    save_data: PlayerSaveData,
) -> tuple[set[str], dict[str, ItemSaveData], dict[str, ItemSaveData]]:
    protect = PROTECT_ITEMS.value
    pawn = cast("WillowInventoryManager", storage.Outer).Owner
    live_ids: set[str] = set()
    active = save_data["bank"]
    pending = save_data["backup"]["bank"]
    new_bank: dict[str, ItemSaveData] = {}
    next_backup: dict[str, ItemSaveData] = {}

    for entry in storage.TheChest:
        item = entry.Inventory
        if item is None:
            continue

        is_weapon = item.Class._inherits(WILLOW_WEAPON_CLASS)  # noqa: SLF001
        if not is_weapon and not item.Class._inherits(WILLOW_ITEM_CLASS):  # noqa: SLF001
            continue

        item = cast("WillowWeapon | WillowItem", item)
        current = item.DefinitionData
        item_id = str(current.UniqueId)
        live_ids.add(item_id)

        restored, record = _restore_existing_entry(current, active, pending, next_backup, protect=protect)
        if restored is None or record is None:
            continue

        mark = item.GetMark()
        quantity = item.Quantity
        item.InitializeFromDefinitionData(restored, pawn, False)  # ty: ignore[invalid-argument-type]  # noqa: FBT003
        item.Quantity = quantity
        item.SetMark(mark)
        new_bank[item_id] = record

    return live_ids, new_bank, next_backup


def restore_storage_codes(storage: WillowInventoryStorage, save_data: PlayerSaveData) -> None:
    """Restore bank items from the save.

    This is used for both the per save bank and the global stash.
    Existing item parts are prioritised to allow save editing legitimate parts.
    """
    global pending_missing_parts_warning
    active = save_data["bank"]
    pending = save_data["backup"]["bank"]
    protect = PROTECT_ITEMS.value
    pawn = cast("WillowInventoryManager", storage.Outer).Owner

    # _restore_storage_chest
    live_ids, new_bank, next_backup = _restore_storage_chest(storage, save_data)

    unmatched = {**pending, **active} if protect else active
    for item_id, record in unmatched.items():
        if item_id in live_ids:
            continue

        try:
            definition, missing = decode_modded_item_code(record["code"])
        except ItemCodeDecodeError as exc:
            logging.error(f"Could not decode inventory item {item_id}: {exc}")
            continue

        if missing:
            if protect:
                next_backup[item_id] = record
                pending_missing_parts_warning = True
            continue

        retry = next_backup if protect else new_bank
        if storage.GetSizeIncludingUnloadable() >= storage.GetMaxSize():
            retry[item_id] = record
            continue

        definition.UniqueId = int(item_id)
        if definition._type.Name == "WeaponDefinitionData":  # noqa: SLF001
            recovered = WILLOW_WEAPON_CLASS.ClassDefaultObject.CreateWeaponFromDef(
                definition,
                pawn,
                bForceSelectNameParts=False,
            )
            put = storage.PutWeapon
        else:
            recovered = WILLOW_ITEM_CLASS.ClassDefaultObject.CreateItemFromDef(
                definition,
                pawn,
                record["quantity"],
                bForceSelectNameParts=False,
            )
            put = storage.PutItem

        if recovered is None:
            retry[item_id] = record
            continue

        recovered.SetMark(record["mark"])
        if not put(recovered, bOwned=False):
            recovered.Destroy()
            retry[item_id] = record
            continue

        new_bank[item_id] = record

    save_data["bank"] = new_bank
    save_data["backup"]["bank"] = next_backup


def _matches_sku(definition: WeaponDefinitionData | ItemDefinitionData, raw: bytes) -> bool:
    balance = definition.BalanceDefinition
    item_set = balance.DlcItemSet if balance is not None else None
    package = item_set.PackageDef if item_set is not None else None
    return package is not None and package.PackageId == raw[SERIAL_SKU_OFFSET]


def restore_unloadable_weapons(save: PlayerSaveGame) -> None:
    """Recover incoming custom SKU weapons and preserve unresolved records."""
    pending = save.UnloadableDlcWeaponData
    active = {entry.WeaponDefinitionData.UniqueId for entry in save.WeaponData}
    occupied = {entry.QuickSlot for entry in save.WeaponData if int(entry.QuickSlot)}
    recovered: set[tuple[bytes, int]] = set()
    remove: list[int] = []

    # Prefer an equipped copy over a stale backpack copy of the same serial.
    for index in sorted(range(len(pending)), key=lambda n: int(pending[n].QuickSlot) == 0):
        entry = pending[index]
        raw = bytes(entry.SerialNumber.Buffer)
        if len(raw) <= SERIAL_SKU_OFFSET or not (raw[SERIAL_TYPE_OFFSET] & WEAPON_SERIAL_FLAG):
            continue
        key = (raw, int(entry.Mark))
        if key in recovered:
            remove.append(index)
            continue

        try:
            definition = cast(
                "WeaponDefinitionData | None",
                unpack_mod_serial(entry.SerialNumber, WILLOW_WEAPON_CLASS),
            )
        except (ItemCodeDecodeError, RuntimeError, ValueError) as exc:
            logging.warning(f"Could not recover unloadable weapon {index}: {exc}")
            continue

        if definition is None or definition.WeaponTypeDefinition is None or not _matches_sku(definition, raw):
            continue
        if definition.UniqueId in active or entry.QuickSlot in occupied:
            continue

        save.WeaponData.append(
            cast(
                "WeaponSaveGameData",
                unrealsdk.make_struct(
                    "WeaponSaveGameData",
                    WeaponDefinitionData=definition,
                    QuickSlot=entry.QuickSlot,
                    Mark=entry.Mark,
                ),
            ),
        )
        active.add(definition.UniqueId)
        if int(entry.QuickSlot):
            occupied.add(entry.QuickSlot)
        recovered.add(key)
        remove.append(index)

    for index in sorted(remove, reverse=True):
        del pending[index]


def restore_unloadable_items(save: PlayerSaveGame) -> None:
    """Recover incoming custom SKU items and preserve unresolved records."""
    pending = save.UnloadableDlcItemData
    active = {entry.DefinitionData.UniqueId for entry in save.ItemData}
    recovered: set[tuple[bytes, int, bool, int]] = set()
    remove: list[int] = []

    for index, entry in enumerate(pending):
        raw = bytes(entry.SerialNumber.Buffer)
        if len(raw) <= SERIAL_SKU_OFFSET or raw[SERIAL_TYPE_OFFSET] & WEAPON_SERIAL_FLAG:
            continue
        key = (raw, entry.Quantity, entry.bEquipped, int(entry.Mark))
        if key in recovered:
            remove.append(index)
            continue

        try:
            definition = cast(
                "ItemDefinitionData | None",
                unpack_mod_serial(entry.SerialNumber, WILLOW_ITEM_CLASS),
            )
        except (ItemCodeDecodeError, RuntimeError, ValueError) as exc:
            logging.warning(f"Could not recover unloadable item {index}: {exc}")
            continue

        if definition is None or definition.ItemDefinition is None or not _matches_sku(definition, raw):
            continue
        if definition.UniqueId in active:
            continue

        save.ItemData.append(
            cast(
                "InventorySaveGameData",
                unrealsdk.make_struct(
                    "InventorySaveGameData",
                    DefinitionData=definition,
                    Quantity=entry.Quantity,
                    bEquipped=entry.bEquipped,
                    Mark=entry.Mark,
                ),
            ),
        )
        active.add(definition.UniqueId)
        recovered.add(key)
        remove.append(index)

    for index in reversed(remove):
        del pending[index]
