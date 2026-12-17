"""BL2 Win32 package and package map memory used on the game thread.

UPackage
    +0x5C  FGuid           Identity used by the client during package checks.
    +0x70  TArray<UObject*> NetObjects. A NetIndex is a slot within this package.
    +0x7C  int32           Number of occupied slots. The first insertion registers the package.
    +0x80  TArray<int32>   GenerationNetObjectCount. Counts include reserved empty slots.

A generation is one-based. Counts [100, 120] reserve indices 0..99 in generation
one and add 100..119 in generation two. Null slots can belong to unloaded exports.

UPackageMap +0x3C holds a TArray<PackageInfo>. A connection negotiates a range
for each package. For a mapped object with 0 <= NetIndex < ObjectCount, the
wire index is ObjectBase + NetIndex. The same range can occur at different
array positions on each peer. See NATIVE.md for the registration sequence.
"""

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING, cast

import unrealsdk
from mods_base import Game
from unrealsdk import logging

from .thiscall import POINTER_SIZE_32BIT

if TYPE_CHECKING:
    from bl2.Engine import AnimSet
    from bl2.WillowGame import Skill
    from unrealsdk.unreal import UObject, WrappedStruct

    AnimSetMeshLinkup = AnimSet.AnimSetMeshLinkup
    AppliedSkillEffect = Skill.AppliedSkillEffect


BL2_OBJECT_NAME_OFFSET = 0x2C
BL2_PACKAGE_GUID_SIZE = 16
BL2_PACKAGE_GUID_OFFSET = 0x5C
BL2_NET_OBJECT_OFFSET = 0x70
BL2_NET_OBJECT_COUNT_OFFSET = 0x7C
BL2_GENERATION_COUNT = 0x80
# SetNetIndex tests this bit on the outermost package. The flag's original name is unknown.
BL2_PACKAGE_FLAGS_OFFSET = 0xDC
BL2_NET_INDEX_DISABLED = 0x04

_retained_donors = []


class TArray32(ctypes.Structure):
    """Inline 12-byte array header. Num and capacity count elements, regardless of their type."""

    _fields_ = [("data", ctypes.c_uint32), ("num", ctypes.c_int32), ("capacity", ctypes.c_int32)]


_HEADER_SIZE = ctypes.sizeof(TArray32)


class PackageInfo(ctypes.Structure):
    """One 72-byte entry. Parent points to the local UPackage.

    Local and remote generation numbers belong to the two peers. The last 28
    bytes are unmodelled fields retained for the correct array stride.
    """

    _fields_ = [
        ("name", ctypes.c_uint32 * 2),
        ("parent", ctypes.c_uint32),
        ("guid", ctypes.c_uint32 * 4),
        ("object_base", ctypes.c_int32),
        ("object_count", ctypes.c_int32),
        ("local_generation", ctypes.c_int32),
        ("remote_generation", ctypes.c_int32),
        ("padding", ctypes.c_byte * 28),
    ]


PACKAGE_MAP_LIST_OFFSET = 0x3C


def _get_struct_field_address(struct: WrappedStruct, field_name: str) -> int:
    prop = struct._type._find_prop(field_name)
    return struct._get_address() + prop.Offset_Internal


def _read_header(address: int) -> TArray32:
    """Return a live view. Copy values before swapping headers or calling code that can resize the array."""
    header = TArray32.from_address(address)
    if not 0 <= header.num <= header.capacity:
        msg = "Invalid TArray length or capacity"
        raise ValueError(msg)
    if header.capacity and not header.data:
        msg = "TArray has capacity but no data pointer"
        raise ValueError(msg)
    return header


def net_object_slots(package: UObject) -> TArray32:
    """Read the live network slot header for a BL2 package."""
    return _read_header(package._get_address() + BL2_NET_OBJECT_OFFSET)


def read_package_net_data_wrapped(package: UObject) -> tuple[AnimSetMeshLinkup, AppliedSkillEffect]:
    """Copy generation counts and slots into two independently owned Unreal arrays.

    The SDK can resize reflected arrays using Unreal's allocator. BoneToTrackTable
    supplies int32 storage and Contexts supplies UObject pointer storage. The two
    structs are allocation helpers only. Allocate the destination before copying
    pointers, preserving null slots and the order of every existing index.
    """
    base = package._get_address()
    objects = _read_header(base + BL2_NET_OBJECT_OFFSET)
    generations = _read_header(base + BL2_GENERATION_COUNT)

    count_donor = cast(
        "AnimSetMeshLinkup",
        unrealsdk.make_struct(
            "AnimSetMeshLinkup",
        ),
    )
    count_donor.BoneToTrackTable = (
        list((ctypes.c_int32 * generations.num).from_address(generations.data)) if generations.num else []
    )

    object_donor = cast(
        "AppliedSkillEffect",
        unrealsdk.make_struct("AppliedSkillEffect"),
    )
    object_donor.Contexts = [None] * objects.num

    if objects.num:
        target = _read_header(_get_struct_field_address(object_donor, "Contexts"))
        ctypes.memmove(target.data, objects.data, objects.num * ctypes.sizeof(ctypes.c_uint32))

    return count_donor, object_donor


def write_package_net_data_wrapped(
    package: UObject,
    count_donor: AnimSetMeshLinkup,
    object_donor: AppliedSkillEffect,
) -> None:
    """Exchange array ownership without leaving two headers owning the same buffer.

    Validate both pairs before the first write. The package receives the resized
    buffers and each donor receives the corresponding old buffer. Retaining the
    donors keeps the old allocations alive for the lifetime of this module.
    Discard any views of the old arrays after this call.
    """
    base = package._get_address()
    pairs = (
        (base + BL2_NET_OBJECT_OFFSET, _get_struct_field_address(object_donor, "Contexts")),
        (base + BL2_GENERATION_COUNT, _get_struct_field_address(count_donor, "BoneToTrackTable")),
    )

    swaps = []
    for package_at, donor_at in pairs:
        package_header = _read_header(package_at)
        donor_header = _read_header(donor_at)
        if package_at == donor_at or (package_header.data and package_header.data == donor_header.data):
            msg = "Package and donor arrays already share storage"
            raise ValueError(msg)

        old_header = ctypes.string_at(package_at, _HEADER_SIZE)
        new_header = ctypes.string_at(donor_at, _HEADER_SIZE)
        swaps.append((package_at, donor_at, old_header, new_header))

    _retained_donors.append((count_donor, object_donor))
    for package_at, donor_at, old_header, new_header in swaps:
        ctypes.memmove(package_at, new_header, _HEADER_SIZE)
        ctypes.memmove(donor_at, old_header, _HEADER_SIZE)


# Defensive bound for raw reads, independent of any engine limit.
MAX_REASONABLE_PACKAGE_COUNT = 50_000


def refresh_package_maps(packages: dict[UObject, int]) -> None:
    """Advertise an extended generation on existing, unnegotiated master entries.

    Native registration handles new packages. The first slot of an already
    registered package was filled long ago, so extending it may leave the
    master entry stale. Exact class matching excludes connection PackageMapLevel
    objects whose base indices may already be in use.
    """
    if Game.get_current() != Game.BL2 or ctypes.sizeof(ctypes.c_void_p) != POINTER_SIZE_32BIT:
        return

    lookup = {pkg._get_address(): pkg for pkg in packages}
    for package_map in unrealsdk.find_all("PackageMap", exact=True):
        if package_map.Name.startswith("Default__"):
            continue

        header = _read_header(package_map._get_address() + PACKAGE_MAP_LIST_OFFSET)

        if not header.data or not 0 < header.num < MAX_REASONABLE_PACKAGE_COUNT:
            continue

        entries = (PackageInfo * header.num).from_address(header.data)

        for entry in entries:
            package = lookup.get(entry.parent)
            if package is None:
                continue

            generations = _read_header(package._get_address() + BL2_GENERATION_COUNT)
            logging.warning(
                f"Map={package_map._path_name()} "
                f"Package={package.Name} "
                f"Generations={generations.num} "
                f"Expected={packages[package]} "
                f"LocalGeneration={entry.local_generation} "
                f"RemoteGeneration={entry.remote_generation} "
                f"ObjectBase={entry.object_base} "
                f"ObjectCount={entry.object_count}",
            )

            if generations.num != packages[package] or not 0 < entry.local_generation < generations.num:
                continue
            if entry.remote_generation or entry.object_base or entry.object_count:
                continue

            # Only advertise a generation backed by an installed object table.
            slots = _read_header(package._get_address() + BL2_NET_OBJECT_OFFSET)
            counts = (ctypes.c_int32 * generations.num).from_address(generations.data)
            if not 0 <= counts[entry.local_generation - 1] < counts[-1] <= slots.num:
                continue

            previous = entry.local_generation
            entry.local_generation = generations.num
            logging.info(
                f"Map={package_map._path_name()} Package={package.Name} "
                f"LocalGeneration={previous}->{entry.local_generation} Slots={counts[-1]}",
            )


def initialise_package_net_data(package: UObject, guid: bytes) -> None:
    """Reset inherited metadata only on a fresh outermost clone before its first insertion.

    Command Extensions can copy a GUID and a nonzero live count even though
    both arrays are empty. A stale count prevents the zero-to-one transition.
    Never apply this to a loaded vanilla or previously registered package.
    """
    if Game.get_current() != Game.BL2 or ctypes.sizeof(ctypes.c_void_p) != POINTER_SIZE_32BIT:
        msg = "Package initialisation requires BL2 Win32"
        raise RuntimeError(msg)

    if len(guid) != BL2_PACKAGE_GUID_SIZE or not any(guid):
        msg = "Expected a non-zero 16-byte GUID"
        raise ValueError(msg)

    base = package._get_address()
    objects = _read_header(base + BL2_NET_OBJECT_OFFSET)
    generations = _read_header(base + BL2_GENERATION_COUNT)

    for header in (objects, generations):
        if header.data or header.num or header.capacity:
            msg = f"{package} already has network data"
            raise ValueError(msg)

    ctypes.memmove(base + BL2_PACKAGE_GUID_OFFSET, guid, len(guid))
    ctypes.c_int32.from_address(base + BL2_NET_OBJECT_COUNT_OFFSET).value = 0
