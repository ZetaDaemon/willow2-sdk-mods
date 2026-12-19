from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from hashlib import sha256
from typing import TYPE_CHECKING, Self, cast, overload

import unrealsdk
from mods_base import ENGINE, Game, ObjectFlags
from unrealsdk import logging

from . import bl2_net_index
from .bl2_guid_cache import register_package_guid
from .package_reader import (
    initialise_package_net_data,
    read_package_net_data_wrapped,
    refresh_package_maps,
    write_package_net_data_wrapped,
)

if TYPE_CHECKING:
    from bl2.Core import Object
    from bl2.WillowGame import (
        AssetLibraryManager,
        DownloadableAssetLibraryDefinition,
        DownloadableItemSetDefinition,
        DownloadablePackageDefinition,
        PackageAssetLibrary,
        PackageAssetSublibrary,
        WillowDownloadableContentManager,
        WillowGlobals,
    )
    from unrealsdk.unreal import UClass, UObject

    NameBasedObjectPath = Object.NameBasedObjectPath

    SKURuntimeLibrarySet = AssetLibraryManager.SKURuntimeLibrarySet

register_net_index = bl2_net_index.register_net_index if Game.get_current() == Game.BL2 else None


class EAssetLibrary(IntEnum):
    """WillowGame.AssetLibraryManager:EAssetLibrary."""

    AL_WeaponTypes = 0
    AL_WeaponParts = 1
    AL_ItemTypes = 2
    AL_ItemParts = 3
    AL_Manufacturer = 4
    AL_Balance = 5


@dataclass
class ModDlc:
    """Keep the generated package, serial libraries and item set together for one mod SKU."""

    sku_id: int
    library: DownloadableAssetLibraryDefinition
    package: DownloadablePackageDefinition
    item_set: DownloadableItemSetDefinition

    @classmethod
    def build_mod_dlc(cls, mod_name: str, used_skus: set[int]) -> Self:
        """Construct a new mod dlc."""
        sku_id = _choose_sku(mod_name, used_skus)

        library_package = unrealsdk.find_object("Package", ASSET_LIB_PACKAGE_NAME)

        package_def = cast(
            "DownloadablePackageDefinition",
            unrealsdk.construct_object(
                "DownloadablePackageDefinition",
                library_package,
                f"{mod_name}_DownloadablePackageDefinition",
                ObjectFlags.ALLOW_CROSS_PACKAGE_REFERENCES | ObjectFlags.KEEP_ALIVE,
            ),
        )
        library = cast(
            "DownloadableAssetLibraryDefinition",
            unrealsdk.construct_object(
                "DownloadableAssetLibraryDefinition",
                package_def,
                "DownloadableAssetLibraryDefinition",
                ObjectFlags.ALLOW_CROSS_PACKAGE_REFERENCES | ObjectFlags.KEEP_ALIVE,
            ),
        )
        item_set = cast(
            "DownloadableItemSetDefinition",
            unrealsdk.construct_object(
                "DownloadableItemSetDefinition",
                package_def,
                "DownloadableItemSetDefinition",
                ObjectFlags.ALLOW_CROSS_PACKAGE_REFERENCES | ObjectFlags.KEEP_ALIVE,
            ),
        )
        package_def.PackageId = sku_id
        package_def.DLCName = mod_name
        package_def.PackageDisplayName = mod_name

        asset_libraries: list[PackageAssetLibrary] = []

        for library_type in EAssetLibrary:
            asset_lib = unrealsdk.construct_object(
                "PackageAssetLibrary",
                library,
                library_type.name,
                ObjectFlags.ALLOW_CROSS_PACKAGE_REFERENCES | ObjectFlags.KEEP_ALIVE,
            )
            asset_libraries.append(cast("PackageAssetLibrary", asset_lib))

        library.Libraries = tuple(asset_libraries)

        library.PackageDef = package_def
        item_set.PackageDef = package_def

        dlc_manager = _get_dlc_manager()
        if library not in dlc_manager.AssetLibraries:
            dlc_manager.AssetLibraries.append(library)

        return cls(sku_id, library, package_def, item_set)


type PackageAssetLibrarySet = tuple[
    PackageAssetLibrary,
    PackageAssetLibrary,
    PackageAssetLibrary,
    PackageAssetLibrary,
    PackageAssetLibrary,
    PackageAssetLibrary,
]

MAX_SKU = 255
RESERVED_SKUS = {Game.BL2: set(range(25)), Game.TPS: set(range(8))}
MAINGAME_SKU_ID = 0


# Counts, so valid indices are 0 through limit - 1.
# Each tuple is (max sublibraries, max entries per sublibrary).
ASSET_LIBRARY_LIMITS: dict[int, tuple[int, int]] = {
    EAssetLibrary.AL_WeaponTypes: (63, 64),
    EAssetLibrary.AL_WeaponParts: (31, 2048),
    EAssetLibrary.AL_ItemTypes: (255, 256),
    EAssetLibrary.AL_ItemParts: (31, 1024),
    EAssetLibrary.AL_Manufacturer: (7, 128),
    EAssetLibrary.AL_Balance: (511, 1024),
}

PKG_CLASS = unrealsdk.find_class("Package")
WEAPON_TYPE_CLASS = unrealsdk.find_class("WeaponTypeDefinition")
WEAPON_PART_CLASS = unrealsdk.find_class("WeaponPartDefinition")
ITEM_TYPE_CLASS = unrealsdk.find_class("ItemDefinition")
ITEM_PART_CLASS = unrealsdk.find_class("ItemPartDefinition")
MANUFACTURER_CLASS = unrealsdk.find_class("ManufacturerDefinition")
BALANCE_CLASS = unrealsdk.find_class("InventoryBalanceDefinition")

LIBRARY_CLASSES: dict[int, UClass] = {
    EAssetLibrary.AL_WeaponTypes: WEAPON_TYPE_CLASS,
    EAssetLibrary.AL_WeaponParts: WEAPON_PART_CLASS,
    EAssetLibrary.AL_ItemTypes: ITEM_TYPE_CLASS,
    EAssetLibrary.AL_ItemParts: ITEM_PART_CLASS,
    EAssetLibrary.AL_Manufacturer: MANUFACTURER_CLASS,
    EAssetLibrary.AL_Balance: BALANCE_CLASS,
}

_SUBLIBRARY_ASSETS: dict[UObject, set[str]] = {}

WILLOW_GLOBALS_DEFAULT = cast("WillowGlobals", unrealsdk.find_class("WillowGlobals").ClassDefaultObject)

TRANSIENT_NAME = "Transient"
ASSET_LIB_PACKAGE_NAME = "GD_AssetLibraries"

_MOD_DLCS: dict[str, ModDlc] = {}

_PACKAGE_MODS: dict[UObject, str] = {}
_PENDING_ASSET_OBJECTS: dict[UObject, set[UObject]] = {}
_PENDING_NET_OBJECTS: dict[UObject, set[UObject]] = {}
_MODDED_ASSET_PATHS: set[str] = set()
_EXTENDED_PACKAGES: dict[UObject, int] = {}

_SUBLIBRARY_CACHE: dict[PackageAssetLibrary, dict[UObject, PackageAssetSublibrary]] = {}


def is_modded_asset(asset: UObject | None) -> bool:
    """Identify registered assets even before their runtime serial slots exist."""
    return asset is not None and asset._path_name().casefold() in _MODDED_ASSET_PATHS


def _is_asset_object(obj: UObject) -> bool:
    """Check if an object should be registed in the asset library."""
    obj_cls = obj.Class

    if obj == obj_cls.ClassDefaultObject:
        return False

    if obj_cls._inherits(WEAPON_TYPE_CLASS):
        return True

    if obj_cls._inherits(WEAPON_PART_CLASS):
        return True

    if obj_cls._inherits(ITEM_TYPE_CLASS):
        return True

    if obj_cls._inherits(ITEM_PART_CLASS):
        return True

    if obj_cls._inherits(MANUFACTURER_CLASS):
        return True

    return obj_cls._inherits(BALANCE_CLASS)


def _get_outermost_package(obj: UObject) -> UObject | None:
    while obj.Outer is not None:
        obj = obj.Outer
    if not obj.Class._inherits(PKG_CLASS):
        return None
    return obj


def add_pending_net_object(obj: UObject) -> None:
    """Register an object to pending net objects."""
    outer = _get_outermost_package(obj)
    if outer is None:
        return
    if outer.Name == TRANSIENT_NAME:
        return
    if obj.NetIndex != -1:
        return
    if outer not in _PENDING_NET_OBJECTS:
        _PENDING_NET_OBJECTS[outer] = set()
    _PENDING_NET_OBJECTS[outer].add(obj)


def _get_asset_manager() -> AssetLibraryManager:
    glbls = WILLOW_GLOBALS_DEFAULT.GetWillowGlobals()
    return glbls.AssLibMan


def _get_dlc_manager() -> WillowDownloadableContentManager:
    return ENGINE.GetDLCManager()


def _choose_sku(lib_name: str, used_ids: set[int]) -> int:
    start = int.from_bytes(sha256(lib_name.encode("utf-8")).digest()[:8], "big") % 255

    for offset in range(255):
        sku = 1 + (start + offset) % 255
        if sku not in used_ids:
            return sku

    msg = "No free SKU IDs"
    raise ValueError(msg)


def register_asset_for_netsync(obj: UObject) -> None:
    """Register an asset for netsync with a NetId and the AssetLibrary."""
    add_pending_net_object(obj)
    if not _is_asset_object(obj):
        return

    outer = _get_outermost_package(obj)
    if outer is None:
        return
    if outer not in _PENDING_ASSET_OBJECTS:
        _PENDING_ASSET_OBJECTS[outer] = set()
    _PENDING_ASSET_OBJECTS[outer].add(obj)
    _MODDED_ASSET_PATHS.add(obj._path_name().casefold())


def _get_new_objects(objects: set[UObject], existing_slots: dict[int, int], reserved_count: int) -> list[UObject]:
    """Get the list of new objects to add to the asset library."""
    new_objects: list[UObject] = []
    for obj in sorted(objects, key=lambda obj: obj._path_name()):
        existing_index = existing_slots.get(obj._get_address())

        if existing_index is not None:
            if obj.NetIndex != existing_index:
                msg = f"{obj._path_name()} is in slot {existing_index} but has NetIndex {obj.NetIndex}"
                raise ValueError(msg)
            if existing_index >= reserved_count:
                msg = (
                    f"{obj._path_name()} is in slot {existing_index}, "
                    f"outside the package's {reserved_count} reserved slots"
                )
                raise ValueError(msg)
            continue

        if obj.NetIndex != -1:
            msg = f"{obj._path_name()} has NetIndex {obj.NetIndex} but no matching slot"
            raise ValueError(msg)

        new_objects.append(obj)

    return new_objects


def gen_net_ids() -> None:
    """Commit pending objects in full-path order within each outermost package.

    Both peers must collect the same objects before this call. NetIndex is local
    to a package. Asset library indices are assigned separately by build_asset_library.
    """
    if register_net_index is None:
        return
    for package, objects in _PENDING_NET_OBJECTS.items():
        if not objects:
            continue

        count_donor, object_donor = read_package_net_data_wrapped(package)
        counts = list(count_donor.BoneToTrackTable)
        reserved_count = max(counts, default=0)
        slots: list[UObject | None] = list(object_donor.Contexts)
        existing_slots = {obj._get_address(): index for index, obj in enumerate(slots) if obj is not None}

        new_objects = _get_new_objects(objects, existing_slots, reserved_count)

        if not new_objects:
            continue

        # Preserve unloaded exports and any slots beyond the last published generation.
        first_index = max(reserved_count, len(slots))
        new_count = first_index + len(new_objects)
        # Reserve empty slots. Only the native setter should occupy them.
        slots.extend([None] * (new_count - len(slots)))

        count_donor.BoneToTrackTable = [*counts, new_count]
        object_donor.Contexts = slots  # ty: ignore[invalid-assignment]
        write_package_net_data_wrapped(package, count_donor, object_donor)

        for index, obj in enumerate(new_objects, start=first_index):
            register_net_index(obj, index)

        _EXTENDED_PACKAGES[package] = len(counts) + 1

    if _EXTENDED_PACKAGES:
        refresh_package_maps(_EXTENDED_PACKAGES)

    _PENDING_NET_OBJECTS.clear()


NAME_PATH_MAX_COMPONENTS = 6


def _get_object_path(obj: UObject) -> NameBasedObjectPath:
    """Get a NameBasedObjectPath for an object, exluding the outermost package."""
    components = []
    current = obj

    while current.Outer is not None:
        components.append(current)
        current = current.Outer

    if len(components) > NAME_PATH_MAX_COMPONENTS:
        msg = f"{obj._path_name()} exceeds the six-component asset path limit."
        raise ValueError(msg)

    components.reverse()
    start = NAME_PATH_MAX_COMPONENTS - len(components)

    names = ["None"] * start + [component.Name for component in components]

    mask = sum(
        1 << index
        for index, component in enumerate(components[:-1], start)
        if component.Class != PKG_CLASS and component.Outer.Class == PKG_CLASS  # ty: ignore[missing-union-attribute]
    )

    return cast(
        "NameBasedObjectPath",
        unrealsdk.make_struct("NameBasedObjectPath", PathComponentNames=names, IsSubobjectMask=mask),
    )


def _get_string_from_path(path: NameBasedObjectPath) -> str:
    object_default = unrealsdk.find_class("Object").ClassDefaultObject
    return object_default.GetStringForNameBasedObjectPath(path)


def _is_object_in_sublibrary(obj: UObject, sublibrary: PackageAssetSublibrary) -> bool:
    obj_path = _get_string_from_path(_get_object_path(obj))

    if (path_set := _SUBLIBRARY_ASSETS.get(sublibrary)) is None:
        path_set = {_get_string_from_path(path) for path in sublibrary.AssetPaths}
        _SUBLIBRARY_ASSETS[sublibrary] = path_set

    return obj_path in path_set


def _lookup_sublibrary(
    library: PackageAssetLibrary,
    package: UObject,
    library_type: EAssetLibrary,
    max_sublibraries: int,
) -> PackageAssetSublibrary | None:
    """Lookup a sublibray.

    Creates a sublibrary for a package where none is found.
    """
    cached_sublibraries = _SUBLIBRARY_CACHE.setdefault(library, {})
    if (cached := cached_sublibraries.get(package)) is not None:
        return cached

    for idx, sublibrary_path in enumerate(library.Sublibraries):
        if idx >= len(library.SublibraryLinks) or (sublibrary := library.SublibraryLinks[idx]) is None:
            try:
                sublibrary = cast(
                    "PackageAssetSublibrary",
                    unrealsdk.find_object("PackageAssetSublibrary", sublibrary_path),
                )
            except ValueError:
                package_name, separator, _ = str(sublibrary_path).partition(".")
                if separator and package_name.casefold() == str(package.Name).casefold():
                    logging.error(f"{package} has an existing sublibrary {sublibrary_path} but it is not loaded.")
                    return None
                continue

        if sublibrary is None:
            continue
        if sublibrary.CachedPackageName == package.Name:
            break
    else:
        if len(library.Sublibraries) >= max_sublibraries:
            logging.error(f"{library} has no free sublibrary slots for {package}")
            return None

        sublibrary = cast(
            "PackageAssetSublibrary",
            unrealsdk.construct_object(
                "PackageAssetSublibrary",
                package,
                flags=ObjectFlags.ALLOW_CROSS_PACKAGE_REFERENCES | ObjectFlags.KEEP_ALIVE,
            ),
        )
        sublibrary.LibraryType = LIBRARY_CLASSES[library_type]  # ty: ignore[invalid-assignment]
        sublibrary.CachedPackageName = package.Name
        idx = len(library.Sublibraries)
        library.Sublibraries.append(sublibrary._path_name())
        library.SublibraryLinks.extend([None] * max(0, idx + 1 - len(library.SublibraryLinks)))  # ty: ignore[invalid-argument-type]
        library.SublibraryLinks[idx] = sublibrary

    cached_sublibraries[package] = sublibrary
    return sublibrary


def _get_runtime_library_set(manager: AssetLibraryManager, sku_id: int) -> SKURuntimeLibrarySet | None:
    for runtime in manager.RuntimeAssetLibraries:
        if runtime.Id == sku_id:
            return runtime
    return None


def _get_asset_type(obj: UObject) -> EAssetLibrary:
    obj_cls = obj.Class
    if obj_cls._inherits(WEAPON_TYPE_CLASS):
        return EAssetLibrary.AL_WeaponTypes

    if obj_cls._inherits(WEAPON_PART_CLASS):
        return EAssetLibrary.AL_WeaponParts

    if obj_cls._inherits(ITEM_TYPE_CLASS):
        return EAssetLibrary.AL_ItemTypes

    if obj_cls._inherits(ITEM_PART_CLASS):
        return EAssetLibrary.AL_ItemParts

    if obj_cls._inherits(MANUFACTURER_CLASS):
        return EAssetLibrary.AL_Manufacturer

    if obj_cls._inherits(BALANCE_CLASS):
        return EAssetLibrary.AL_Balance

    msg = f"{obj} is not a valid asset object."
    raise ValueError(msg)


@overload
def _update_asset_library(
    library: PackageAssetLibrary,
    package: UObject,
    obj: UObject,
    library_type: EAssetLibrary,
) -> None: ...
@overload
def _update_asset_library(
    library: PackageAssetLibrary,
    package: UObject,
    obj: UObject,
    library_type: EAssetLibrary,
    item_set: DownloadableItemSetDefinition,
) -> None: ...
def _update_asset_library(
    library: PackageAssetLibrary,
    package: UObject,
    obj: UObject,
    library_type: EAssetLibrary,
    item_set: DownloadableItemSetDefinition | None = None,
) -> None:
    max_sublibraries, max_sublibrary_objects = ASSET_LIBRARY_LIMITS[library_type]
    sublibrary = _lookup_sublibrary(library, package, library_type, max_sublibraries)
    if sublibrary is None:
        return
    if _is_object_in_sublibrary(obj, sublibrary):
        return
    if len(sublibrary.AssetPaths) >= max_sublibrary_objects:
        logging.error(f"{sublibrary} has no more room for {obj}")
        return

    if library_type == EAssetLibrary.AL_Balance and obj.Class._inherits(BALANCE_CLASS) and item_set is not None:
        obj.DlcItemSet = item_set

    path = _get_object_path(obj)
    sublibrary.AssetPaths.append(path)
    _SUBLIBRARY_ASSETS[sublibrary].add(_get_string_from_path(path))


@overload
def _update_libraries(
    library_set: PackageAssetLibrarySet,
    package: UObject,
    objects: set[UObject],
) -> None: ...
@overload
def _update_libraries(
    library_set: PackageAssetLibrarySet,
    package: UObject,
    objects: set[UObject],
    item_set: DownloadableItemSetDefinition,
) -> None: ...
def _update_libraries(
    library_set: PackageAssetLibrarySet,
    package: UObject,
    objects: set[UObject],
    item_set: DownloadableItemSetDefinition | None = None,
) -> None:
    for obj in sorted(objects, key=lambda o: o._path_name()):
        asset_type = _get_asset_type(obj)
        library = library_set[asset_type]
        if library is None:
            logging.error(f"No {asset_type.name} library available for {package}.")
            continue
        if asset_type == EAssetLibrary.AL_Balance and item_set is not None:
            _update_asset_library(library, package, obj, asset_type, item_set)
        else:
            _update_asset_library(library, package, obj, asset_type)


def _get_package_skus(manager: AssetLibraryManager) -> dict[str, int]:
    """Get the SKU associated with each existing asset package."""
    package_skus: dict[str, int] = {}

    for runtime in manager.RuntimeAssetLibraries:
        for library in runtime.Libraries:
            if library is None:
                continue

            for path in library.Sublibraries:
                package_name = path.split(".", 1)[0].casefold()
                package_skus[package_name] = runtime.Id

    return package_skus


def build_asset_library() -> None:
    """Update the base game asset library set and build any mod library sets."""
    _SUBLIBRARY_CACHE.clear()
    _SUBLIBRARY_ASSETS.clear()

    manager = _get_asset_manager()

    used_skus = (
        RESERVED_SKUS[Game.get_current()]
        | {runtime.Id for runtime in manager.RuntimeAssetLibraries}
        | {dlc.sku_id for dlc in _MOD_DLCS.values() if dlc.sku_id != -1}
    )

    package_skus = _get_package_skus(manager)

    for package, objects in sorted(_PENDING_ASSET_OBJECTS.items(), key=lambda i: i[0]._path_name()):
        package_name = package._path_name().casefold()
        existing_sku = package_skus.get(package_name)
        mod_name = _PACKAGE_MODS.get(package)

        if mod_name is None:
            sku_id = existing_sku if existing_sku is not None else MAINGAME_SKU_ID
            runtime_set = _get_runtime_library_set(manager, sku_id)
            if runtime_set is not None:
                _update_libraries(runtime_set.Libraries, package, objects)
            continue

        mod_dlc = _MOD_DLCS.get(mod_name)
        if existing_sku is not None and (mod_dlc is None or mod_dlc.sku_id != existing_sku):
            logging.error(f"Cannot assign {package} to {mod_name} as it already belongs to SKU {existing_sku}.")
            continue

        if mod_dlc is None:
            mod_dlc = ModDlc.build_mod_dlc(mod_name, used_skus)
            _MOD_DLCS[mod_name] = mod_dlc
            used_skus.add(mod_dlc.sku_id)

        _update_libraries(mod_dlc.library.Libraries, package, objects, mod_dlc.item_set)

        runtime_set = _get_runtime_library_set(manager, mod_dlc.sku_id)
        if runtime_set is None:
            runtime_set = unrealsdk.make_struct(
                "SKURuntimeLibrarySet",
                Id=mod_dlc.sku_id,
                Libraries=mod_dlc.library.Libraries,
            )
            manager.RuntimeAssetLibraries.append(runtime_set)  # ty: ignore[invalid-argument-type]
        else:
            runtime_set.Libraries = mod_dlc.library.Libraries

    _PENDING_ASSET_OBJECTS.clear()


def register_asset_package(package: UObject, mod_name: str) -> None:
    """Assign an outermost package to a mod's asset library."""
    if not package.Class._inherits(PKG_CLASS) or package.Outer is not None:
        logging.error(f"{package} is not an outermost package.")
        return

    existing = _PACKAGE_MODS.get(package)
    if existing is not None and existing != mod_name:
        logging.error(f"Cannot assign {package} to {mod_name} as it is already assigned to {existing}.")
        return

    _PACKAGE_MODS[package] = mod_name


def is_mod_item_set(item_set: DownloadableItemSetDefinition) -> bool:
    """Check if a dlc item set belong to a mod."""
    return any(dlc.item_set == item_set for dlc in _MOD_DLCS.values())


def is_mod_sku(sku_id: int) -> bool:
    """Check if an SKU belongs to a registered mod."""
    return sku_id > 0 and any(dlc.sku_id == sku_id for dlc in _MOD_DLCS.values())


def initialise_cloned_package(package: UObject) -> None:
    """Initialise and register a freshly cloned outermost package."""
    if Game.get_current() != Game.BL2:
        return
    if package.Outer is not None:
        return
    if not package.Class._inherits(PKG_CLASS):
        return
    if package.Name == TRANSIENT_NAME:
        return

    package_name = package._path_name().casefold()
    # This namespace is shared by every peer. It identifies a name, not a content
    # version. Both peers must still run matching mods and collect the same objects.
    guid = sha256(f"CoopLib/BL2/v1/{package_name}".encode()).digest()[:16]

    initialise_package_net_data(package, guid)
    register_package_guid(package)
