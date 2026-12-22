"""Native layouts and function bindings for BL2 and TPS Win32."""

import ctypes
from dataclasses import dataclass

from mods_base import Game
from unrealsdk.unreal import UObject


@dataclass(frozen=True, slots=True)
class NativeFunction:
    """Executable-relative function address and verification data."""

    rva: int
    length: int
    sha256: str


GAME = Game.get_current()

# UObject
OBJECT_NET_INDEX_OFFSET = 0x24
OBJECT_NAME_OFFSET = 0x2C

# UPackage
PACKAGE_GUID_SIZE = 16
NET_INDEX_DISABLED = 0x04  # Mask in PackageFlags.

PACKAGE_GUID_OFFSET = {
    Game.BL2: 0x5C,
    Game.TPS: 0x4C,
}[GAME]


NET_OBJECT_COUNT_OFFSET = {
    Game.BL2: 0x7C,
    Game.TPS: 0x64,
}[GAME]

GENERATION_COUNT_OFFSET = {
    Game.BL2: 0x80,
    Game.TPS: 0x68,
}[GAME]

PACKAGE_FLAGS_OFFSET = {
    Game.BL2: 0xDC,
    Game.TPS: 0xC4,
}[GAME]


# UPackageMap and its FPackageInfo entries
PACKAGE_MAP_LIST_OFFSET = 0x3C
PACKAGE_INFO_SIZE = 0x48
PACKAGE_INFO_LOCAL_GENERATION_OFFSET = 0x24
PACKAGE_INFO_REMOTE_GENERATION_OFFSET = 0x28

# UGuidCache. The free count is relative to the start of the embedded map.
GUID_CACHE_MAP_OFFSET = 0x3C
GUID_CACHE_FREE_COUNT_OFFSET = 0x2C
GUID_CACHE_NAME_SIZE = 8  # FName index and instance number.
GUID_CACHE_PAYLOAD_SIZE = GUID_CACHE_NAME_SIZE + PACKAGE_GUID_SIZE
GUID_CACHE_ROW_SIZE = GUID_CACHE_PAYLOAD_SIZE + 8  # Hash chain and bucket index.

GUID_CACHE_VTABLE_RVA = {
    Game.BL2: 0x1382BB8,
    Game.TPS: 0x124A938,
}[GAME]

# UObject::SetNetIndex
SET_NET_INDEX = {
    Game.BL2: NativeFunction(
        rva=0xB6990,
        length=69,
        sha256="d2ff59ebd79057fd893203ee4201b6b25bb5953bdb82ddb2f240039aba30dbf8",
    ),
    Game.TPS: NativeFunction(
        rva=0xB1280,
        length=69,
        sha256="a7d0344cae883a8550f67f9a96644fe8e2d9d86c90797f42845bb4373dd7a112",
    ),
}[GAME]

# Native insertion into the FName to FGuid map.
GUID_CACHE_INSERT = {
    Game.BL2: NativeFunction(
        rva=0x1D1850,
        length=0x18E,
        sha256="065ee8e5c51cfafe7364c1ed66b9e051f2c1e7542fd77ddec3630b98065d0f76",
    ),
    Game.TPS: NativeFunction(
        rva=0x1B4700,
        length=0x18E,
        sha256="ea1dc5faa86777bad7f2b2eec422123a94021f2aa67600fb5ab4f674604b61bd",
    ),
}[GAME]


_BL2_NET_OBJECT_OFFSET = 0x70

TPS_NET_OBJECT_OFFSET = 0x60


def _bl2_net_objects_address(package: UObject) -> int:
    return package._get_address() + _BL2_NET_OBJECT_OFFSET  # noqa: SLF001


def _tps_net_objects_address(package: UObject) -> int:
    address = ctypes.c_uint32.from_address(package._get_address() + TPS_NET_OBJECT_OFFSET).value  # noqa: SLF001

    if not address:
        msg = f"{package._path_name()} has no NetObjects table"  # noqa: SLF001
        raise ValueError(msg)

    return address


net_objects_address = {
    Game.BL2: _bl2_net_objects_address,
    Game.TPS: _tps_net_objects_address,
}[Game.get_current()]
