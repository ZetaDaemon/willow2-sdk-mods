"""Publish runtime package identities before BL2 creates the pending connection.

BL2 collects loaded GuidCache objects during travel. A client without the
matching name and GUID may request a download even if the package is in memory.
Keep one transient cache alive and let Unreal manage its own map allocations.
"""

from __future__ import annotations

import ctypes as c
import struct
from functools import cache
from typing import TYPE_CHECKING

import unrealsdk
from mods_base import Game, ObjectFlags, get_pc

from .package_reader import BL2_OBJECT_NAME_OFFSET, BL2_PACKAGE_GUID_OFFSET, BL2_PACKAGE_GUID_SIZE
from .thiscall import POINTER_SIZE_32BIT, executable_base, make_thiscall

if TYPE_CHECKING:
    from _ctypes import CFuncPtr

    from unrealsdk.unreal import UObject

_CACHE_NAME = "CoopLibRuntimeGuidCache"
_VTABLE_RVA = 0x1382BB8
_INSERT_RVA = 0x1D1850
_INSERT_LENGTH = 0x18E
_INSERT_SHA256 = "065ee8e5c51cfafe7364c1ed66b9e051f2c1e7542fd77ddec3630b98065d0f76"

# UGuidCache contains an inline native map starting immediately after UObject.
_MAP_OFFSET = 0x3C
_FREE_COUNT_OFFSET = 0x2C  # Relative to the map, not to the cache object.
_NAME_SIZE = 8  # Two process-local FName words (index and instance number).
_PAYLOAD_SIZE = _NAME_SIZE + BL2_PACKAGE_GUID_SIZE
_ROW_SIZE = _PAYLOAD_SIZE + 8  # Unreal manages the hash chain and bucket index.
_HEADER = struct.Struct("<Iii")


@cache
def _insert() -> CFuncPtr:
    """Bind the shared FName/FGuid insertion routine. ECX points to the map itself."""
    return make_thiscall(
        rva=_INSERT_RVA,
        restype=c.c_void_p,
        argtypes=(c.c_void_p, c.c_void_p, c.c_void_p),
        length=_INSERT_LENGTH,
        expected_sha256=_INSERT_SHA256,
    )


def _rows(table: int) -> tuple[int, int]:
    # Only our own append-only cache has dense rows. Never scan a vanilla cache this way.
    data, count, capacity = _HEADER.unpack(c.string_at(table, _HEADER.size))
    holes = c.c_int32.from_address(table + _FREE_COUNT_OFFSET).value
    if holes or not 0 <= count <= capacity or (capacity and not data):
        msg = "Invalid Coop Lib GUID map or unexpected free slots"
        raise RuntimeError(msg)
    return data, count


@cache
def _runtime_cache() -> tuple[UObject, dict[bytes, bytes]]:
    """Find or create our rooted cache and index its existing entries on module reload."""
    outer = unrealsdk.find_object("Package", "Transient")
    try:
        obj = unrealsdk.find_object("GuidCache", f"Transient.{_CACHE_NAME}")
    except ValueError:
        obj = unrealsdk.construct_object("GuidCache", outer, _CACHE_NAME, ObjectFlags.KEEP_ALIVE)

    if obj is None or obj.Outer != outer or obj.Name != _CACHE_NAME:
        msg = "Could not obtain Coop Lib's transient GuidCache"
        raise RuntimeError(msg)
    address = obj._get_address()
    if c.c_uint32.from_address(address).value != executable_base() + _VTABLE_RVA:
        msg = "Unexpected BL2 GuidCache layout"
        raise RuntimeError(msg)

    obj.ObjectFlags |= ObjectFlags.KEEP_ALIVE
    # Rebuild our lookup after a Python module reload, reusing the rooted Unreal object.
    data, count = _rows(address + _MAP_OFFSET)
    entries = {}
    for index in range(count):
        row = c.string_at(data + _ROW_SIZE * index, _PAYLOAD_SIZE)
        entries[row[:_NAME_SIZE]] = row[_NAME_SIZE:]
    return obj, entries


def _lookup(pc: UObject, name: str) -> bytes:
    # The script API exposes four signed words. Preserve their raw little-endian bits.
    guid = pc.GetPackageGuid(name)
    return struct.pack("<4I", *(int(value) & 0xFFFFFFFF for value in (guid.A, guid.B, guid.C, guid.D)))


def _append_guid(obj: UObject, package: UObject, payload: bytes, expected_count: int) -> None:
    """Insert one key/value pair and verify the row after any native reallocation."""
    addr = package._get_address()
    table = obj._get_address() + _MAP_OFFSET
    _, count = _rows(table)
    if count != expected_count:
        msg = "Coop Lib GUID map changed unexpectedly"
        raise RuntimeError(msg)

    # The pair holds pointers to the package fields. Unreal copies the values.
    # EAX returns the address of the output index. Replacing a key is unexpected.
    insert = _insert()
    pair = (c.c_void_p * 2)(addr + BL2_OBJECT_NAME_OFFSET, addr + BL2_PACKAGE_GUID_OFFSET)
    index = c.c_int32(-1)
    replaced = c.c_int32(-1)
    result = insert(table, c.byref(index), pair, c.byref(replaced))
    data, new_count = _rows(table)
    if result != c.addressof(index) or index.value != count or replaced.value != 0 or new_count != count + 1:
        msg = f"Unexpected GUID insertion result for {package.Name}"
        raise RuntimeError(msg)
    if c.string_at(data + _ROW_SIZE * index.value, _PAYLOAD_SIZE) != payload:
        msg = f"GUID map entry mismatch for {package.Name}"
        raise RuntimeError(msg)


def register_package_guid(package: UObject) -> None:
    """Publish an outermost runtime package's existing GUID before the connection is created.

    Assign a deterministic GUID before calling. Repeated registration of the same
    name and GUID is harmless. Changing a registered package's GUID is rejected.
    """
    if Game.get_current() != Game.BL2 or c.sizeof(c.c_void_p) != POINTER_SIZE_32BIT:
        msg = "Runtime GUID registration requires BL2 Win32"
        raise RuntimeError(msg)
    if (
        package.Outer is not None
        or package.Name == "Transient"
        or not package.Class._inherits(unrealsdk.find_class("Package"))
    ):
        msg = "Expected a non-transient outermost package"
        raise ValueError(msg)

    addr = package._get_address()
    name = c.string_at(addr + BL2_OBJECT_NAME_OFFSET, _NAME_SIZE)
    guid = c.string_at(addr + BL2_PACKAGE_GUID_OFFSET, BL2_PACKAGE_GUID_SIZE)
    if not any(guid):
        msg = f"{package.Name} has a zero GUID"
        raise ValueError(msg)

    _insert()  # Verify the executable before reading the native cache layout.
    obj, entries = _runtime_cache()
    pc = get_pc(possibly_loading=True)
    if pc is not None:
        current = _lookup(pc, package.Name)
        if any(current) and current != guid:
            msg = f"Unreal already resolves {package.Name} to a different GUID"
            raise ValueError(msg)
    if name in entries:
        if entries[name] != guid:
            msg = f"{package.Name} is already registered with a different GUID"
            raise ValueError(msg)
        return

    _append_guid(obj, package, name + guid, len(entries))
    # GetPackageGuid also has a fallback, so verify the actual cache row first.
    entries[name] = guid
    if pc is not None and _lookup(pc, package.Name) != guid:
        msg = f"Unreal could not resolve the newly registered GUID for {package.Name}"
        raise RuntimeError(msg)
