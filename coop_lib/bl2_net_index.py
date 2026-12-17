"""Register BL2 objects through the native SetNetIndex path on the game thread.

Writing NetIndex and NetObjects directly skips occupied-count bookkeeping and
notifications. SetNetIndex calls AddNetObject for a new index. On the first
occupied slot, AddNetObject publishes the package and notifies listeners.
"""

from __future__ import annotations

import ctypes as c
from functools import cache
from typing import TYPE_CHECKING

import unrealsdk
from mods_base import Game

from .package_reader import (
    BL2_NET_INDEX_DISABLED,
    BL2_NET_OBJECT_COUNT_OFFSET,
    BL2_PACKAGE_FLAGS_OFFSET,
    net_object_slots,
)

# The standalone coop_runtime_cache.py test still imports this private helper.
from .thiscall import _adapter as _adapter  # noqa: PLC0414
from .thiscall import make_thiscall

if TYPE_CHECKING:
    from _ctypes import CFuncPtr

    from unrealsdk.unreal import UObject

_SET_INDEX_RVA = 0xB6990
_SET_INDEX_LENGTH = 69
_SET_INDEX_SHA256 = "d2ff59ebd79057fd893203ee4201b6b25bb5953bdb82ddb2f240039aba30dbf8"


@cache
def _setter() -> CFuncPtr:
    """Bind the inferred void UObject::SetNetIndex(int32) at BL2 VA 0x004B6990."""
    if Game.get_current() != Game.BL2:
        msg = "SetNetIndex is only supported on BL2"
        raise RuntimeError(msg)

    return make_thiscall(
        rva=_SET_INDEX_RVA,
        restype=None,
        argtypes=(c.c_int32,),
        length=_SET_INDEX_LENGTH,
        expected_sha256=_SET_INDEX_SHA256,
    )


def register_net_index(obj: UObject, index: int) -> None:
    """Register one unindexed object in a prepared, empty slot on the game thread."""
    setter = _setter()
    package = obj
    while package.Outer is not None:
        package = package.Outer
    if not package.Class._inherits(unrealsdk.find_class("Package")) or package.Name == "Transient":
        msg = "Expected a non-transient outermost package"
        raise ValueError(msg)
    base = package._get_address()
    if c.c_uint8.from_address(base + BL2_PACKAGE_FLAGS_OFFSET).value & BL2_NET_INDEX_DISABLED:
        msg = (
            f"Package {package._path_name()} disables native NetIndex changes\n"
            f"Object: {obj._path_name()}\n"
            f"Requested index: {index}"
        )
        raise ValueError(msg)
    if obj.NetIndex != -1:
        msg = "Object already has a NetIndex"
        raise ValueError(msg)
    slots = net_object_slots(package)
    if not slots.data or not 0 <= index < slots.num:
        msg = "Index outside the prepared NetObjects array"
        raise ValueError(msg)
    # Native AddNetObject skips occupied slots, even if the pointer already matches.
    slot_offset = index * c.sizeof(c.c_uint32)
    if c.c_uint32.from_address(slots.data + slot_offset).value:
        msg = "NetObjects slot already occupied"
        raise ValueError(msg)
    before = c.c_int32.from_address(base + BL2_NET_OBJECT_COUNT_OFFSET).value
    if not 0 <= before < slots.num:
        msg = "Inconsistent occupied count, check for inherited clone metadata"
        raise ValueError(msg)
    addr = obj._get_address()
    setter(addr, index)
    # A native call can notify listeners. Re-read the array before checking its contents.
    updated = net_object_slots(package)
    if (
        obj.NetIndex != index
        or not updated.data
        or index >= updated.num
        or c.c_uint32.from_address(updated.data + slot_offset).value != addr
        or c.c_int32.from_address(base + BL2_NET_OBJECT_COUNT_OFFSET).value != before + 1
    ):
        msg = "Native registration postcondition failed; stop this build"
        raise RuntimeError(msg)
