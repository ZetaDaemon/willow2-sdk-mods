# Thanks to juso's uemath lib for the numbers and maths on this.
# https://github.com/juso40/bl2sdk-mods/blob/main/uemath/umath.py
# I reimplemented stuff to work only with the structs, rather than the old tuples.
from __future__ import annotations

import math
from math import sqrt
from typing import TYPE_CHECKING, Self, cast, overload

import unrealsdk
from unrealsdk.unreal import WrappedStruct

if TYPE_CHECKING:
    from common.Core import Object
    from unrealsdk.unreal import UScriptStruct

    _VectorBase = Object.Vector
    _RotatorBase = Object.Rotator
else:
    _VectorBase = WrappedStruct
    _RotatorBase = WrappedStruct

URU_180 = 32768
URU_TO_RADIANS = math.pi / URU_180
RADIANS_TO_URU = URU_180 / math.pi

VECTOR_SCRIPT_STRUCT = cast(
    "UScriptStruct",
    unrealsdk.find_object("ScriptStruct", "Core.Object:Vector"),
)
ROTATOR_SCRIPT_STRUCT = cast(
    "UScriptStruct",
    unrealsdk.find_object("ScriptStruct", "Core.Object:Rotator"),
)


class Vector(_VectorBase):
    """Wrapper around Object.Vector to provide the math functions."""

    @overload
    def __init__(self) -> None: ...
    @overload
    def __init__(self, vect: Object.Vector) -> None: ...
    @overload
    def __init__(
        self,
        *,
        x: float = 0,
        y: float = 0,
        z: float = 0,
    ) -> None: ...
    def __init__(
        self,
        vect: Object.Vector | None = None,
        *,
        x: float = 0,
        y: float = 0,
        z: float = 0,
    ) -> None:
        """Initialise a Vector."""
        if vect is not None:
            x, y, z = vect.X, vect.Y, vect.Z
        super().__init__(VECTOR_SCRIPT_STRUCT, X=x, Y=y, Z=z)

    def to_rotator(self: Object.Vector) -> Rotator:
        """Convert to a rotator."""
        x, y, z = self.X, self.Y, self.Z
        pitch = int(math.atan2(z, math.sqrt(x * x + y * y)) * RADIANS_TO_URU)
        yaw = int(math.atan2(y, x) * RADIANS_TO_URU)
        return Rotator(pitch=pitch, yaw=yaw, roll=0)

    def length(self: Object.Vector) -> float:
        """Calculate the length."""
        return sqrt(self.X**2 + self.Y**2 + self.Z**2)

    def normalize(self) -> Self:
        """Normalize the vector."""
        length = self.length()
        self.X /= length
        self.Y /= length
        self.Z /= length
        return self

    def distance(self, other: Object.Vector) -> float:
        """Calculate the distance to another vector."""
        return sqrt((other.X - self.X) ** 2 + (other.Y - self.Y) ** 2 + (other.Z - self.Z) ** 2)

    def dot(self, other: Object.Vector) -> float:
        """Calculate the dot product of two vectors."""
        return self.X * other.X + self.Y * other.Y + self.Z * other.Z

    def __add__(self, other: Object.Vector) -> Vector:
        """Add a vector."""
        return Vector(x=self.X + other.X, y=self.Y + other.Y, z=self.Z + other.Z)

    def __sub__(self, other: Object.Vector) -> Vector:
        """Add a subtract."""
        return Vector(x=self.X - other.X, y=self.Y - other.Y, z=self.Z - other.Z)

    def __mul__(self, other: float) -> Vector:
        """Multiply by a float."""
        return Vector(x=self.X * other, y=self.Y * other, z=self.Z * other)

    def __truediv__(self, other: float) -> Vector:
        """Divide by a float."""
        return Vector(x=self.X / other, y=self.Y / other, z=self.Z / other)


class Rotator(_RotatorBase):
    """Wrapper around Object.Rotator to provide the math functions."""

    @overload
    def __init__(self, rot: Object.Rotator) -> None: ...
    @overload
    def __init__(self, *, pitch: int = 0, yaw: int = 0, roll: int = 0) -> None: ...
    def __init__(
        self,
        rot: Object.Rotator | None = None,
        *,
        pitch: int = 0,
        yaw: int = 0,
        roll: int = 0,
    ) -> None:
        """Initialise a Rotator."""
        if rot is not None:
            pitch, yaw, roll = rot.Pitch, rot.Yaw, rot.Roll
        super().__init__(ROTATOR_SCRIPT_STRUCT, Pitch=pitch, Yaw=yaw, Roll=roll)

    def to_vector(self: Object.Rotator) -> Vector:
        """Convert to a vector."""
        pitch, yaw = self.Pitch, self.Yaw

        yaw_conv = yaw * URU_TO_RADIANS
        pitch_conv = pitch * URU_TO_RADIANS
        cos_pitch = math.cos(pitch_conv)
        x = math.cos(yaw_conv) * cos_pitch
        y = math.sin(yaw_conv) * cos_pitch
        z = math.sin(pitch_conv)
        return Vector(x=x, y=y, z=z)
