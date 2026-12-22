# Thanks to juso's uemath lib for the numbers and maths on this.
# https://github.com/juso40/bl2sdk-mods/blob/main/uemath/umath.py
# I reimplemented stuff to work only with the structs, rather than the old tuples.
from __future__ import annotations

import math
from copy import copy
from math import sqrt
from typing import TYPE_CHECKING, Self, cast, overload

import unrealsdk

if TYPE_CHECKING:
    from bl2.Core import Object
    from unrealsdk.unreal import UField, UStruct, WrappedStruct


URU_180 = 32768
URU_TO_RADIANS = math.pi / URU_180
RADIANS_TO_URU = URU_180 / math.pi

VECTOR_SCRIPT_STRUCT: UStruct = unrealsdk.find_object("ScriptStruct", "Core.Object:Vector")  # ty: ignore[invalid-assignment]
ROTATOR_SCRIPT_STRUCT: UStruct = unrealsdk.find_object("ScriptStruct", "Core.Object:Rotator")  # ty: ignore[invalid-assignment]


class StructWrapper[T: WrappedStruct = WrappedStruct]:
    """Wrapper around a WrappedStruct.

    Fields are defined with a StructField for direct access as python properties.
    """

    _wrapped_struct: T

    @property
    def wrapped_struct(self) -> T:
        """Get the internal wrapped struct."""
        return self._wrapped_struct


class StructField[T]:
    """Accessor for wrapped struct fields."""

    field: UField

    def __init__(self, field: UField) -> None:  # noqa: D107
        self.field = field

    @overload
    def __get__(self, instance: None, owner: type) -> Self: ...
    @overload
    def __get__(self, instance: StructWrapper, owner: type) -> T: ...

    def __get__(self, instance: StructWrapper | None, owner: type) -> T | Self:
        """Get the field value."""
        if instance is None:
            return self
        return instance.wrapped_struct._get_field(self.field)  # noqa: SLF001

    def __set__(self, instance: StructWrapper, value: T) -> None:
        """Set the field value."""
        instance.wrapped_struct._set_field(self.field, value)  # noqa: SLF001


class Vector(StructWrapper["Object.Vector"]):
    """Wrapper around Object.Vector to provide the math functions."""

    x = StructField[float](VECTOR_SCRIPT_STRUCT._find_prop("X"))  # noqa: SLF001
    y = StructField[float](VECTOR_SCRIPT_STRUCT._find_prop("Y"))  # noqa: SLF001
    z = StructField[float](VECTOR_SCRIPT_STRUCT._find_prop("Z"))  # noqa: SLF001

    @overload
    def __init__(self, struct: Object.Vector | Object.Rotator | Rotator | None = None) -> None: ...
    @overload
    def __init__(self, *, x: float = 0, y: float = 0, z: float = 0) -> None: ...
    def __init__(
        self,
        struct: Object.Vector | Object.Rotator | Rotator | None = None,
        *,
        x: float = 0,
        y: float = 0,
        z: float = 0,
    ) -> None:
        """Initialise a Vector.

        Can be initialized from either an Object.Vector, Object.Rotator, uemath.Rotator,
        or individual x, y, z values.
        """
        if struct is not None:
            if isinstance(struct, Rotator):
                self._wrapped_struct = Rotator.to_vector(struct.wrapped_struct)
            elif struct._type == VECTOR_SCRIPT_STRUCT:  # noqa: SLF001
                self._wrapped_struct = cast("Object.Vector", copy(struct))
            elif struct._type == ROTATOR_SCRIPT_STRUCT:  # noqa: SLF001
                self._wrapped_struct = Rotator.to_vector(cast("Object.Rotator", struct))
            return
        self._wrapped_struct = cast("Object.Vector", unrealsdk.make_struct("Vector", X=x, Y=y, Z=z))

    @staticmethod
    def to_rotator(vector: Object.Vector) -> Object.Rotator:
        """Convert to a rotator."""
        x, y, z = vector.X, vector.Y, vector.Z
        pitch = math.atan2(z, math.sqrt(x * x + y * y)) * RADIANS_TO_URU
        yaw = math.atan2(y, x) * RADIANS_TO_URU
        return cast(
            "Object.Rotator",
            unrealsdk.make_struct("Rotator", Pitch=int(pitch), Yaw=int(yaw), Roll=0),
        )

    def length(self) -> float:
        """Calculate the length."""
        return sqrt(self.x**2 + self.y**2 + self.z**2)

    def normalize(self) -> Self:
        """Normalize the vector."""
        length = self.length()
        self.x /= length
        self.y /= length
        self.z /= length
        return self

    def distance(self, other: Vector) -> float:
        """Calculate teh distance to another vector."""
        return sqrt((other.x - self.x) ** 2 + (other.y - self.y) ** 2 + (other.z - self.z) ** 2)

    def __add__(self, other: Vector) -> Vector:
        """Add a vector."""
        return Vector(x=self.x + other.x, y=self.y + other.y, z=self.z + other.z)

    def __sub__(self, other: Vector) -> Vector:
        """Add a subtract."""
        return Vector(x=self.x - other.x, y=self.y - other.y, z=self.z - other.z)

    def __mul__(self, other: float) -> Vector:
        """Multiply by a float."""
        return Vector(x=self.x * other, y=self.y * other, z=self.z * other)

    def __truediv__(self, other: float) -> Vector:
        """Divide by a float."""
        return Vector(x=self.x / other, y=self.y / other, z=self.z / other)


class Rotator(StructWrapper["Object.Rotator"]):
    """Wrapper around Object.Rotator to provide the math functions."""

    pitch = StructField[int](ROTATOR_SCRIPT_STRUCT._find_prop("Pitch"))  # noqa: SLF001
    yaw = StructField[int](ROTATOR_SCRIPT_STRUCT._find_prop("Yaw"))  # noqa: SLF001
    roll = StructField[int](ROTATOR_SCRIPT_STRUCT._find_prop("Roll"))  # noqa: SLF001

    @overload
    def __init__(self, struct: Object.Rotator | Object.Vector | Vector | None = None) -> None: ...
    @overload
    def __init__(self, *, pitch: int = 0, yaw: int = 0, roll: int = 0) -> None: ...
    def __init__(
        self,
        struct: Object.Rotator | Object.Vector | Vector | None = None,
        *,
        pitch: int = 0,
        yaw: int = 0,
        roll: int = 0,
    ) -> None:
        """Initialise a Rotator.

        Can be initialized from either an Object.Rotator, Object.Vector, uemath.Vector,
        or individual pitch, yaw, roll values.
        """
        if struct is not None:
            if isinstance(struct, Vector):
                self._wrapped_struct = Vector.to_rotator(struct.wrapped_struct)
            elif struct._type == ROTATOR_SCRIPT_STRUCT:  # noqa: SLF001
                self._wrapped_struct = cast("Object.Rotator", copy(struct))
            elif struct._type == VECTOR_SCRIPT_STRUCT:  # noqa: SLF001
                self._wrapped_struct = Vector.to_rotator(cast("Object.Vector", struct))
            return
        self._wrapped_struct = cast(
            "Object.Rotator",
            unrealsdk.make_struct("Rotator", Pitch=pitch, Yaw=yaw, Roll=roll),
        )

    @staticmethod
    def to_vector(rotator: Object.Rotator) -> Object.Vector:
        """Convert to a vector."""
        pitch, yaw = rotator.Pitch, rotator.Yaw

        yaw_conv = yaw * URU_TO_RADIANS
        pitch_conv = pitch * URU_TO_RADIANS
        cos_pitch = math.cos(pitch_conv)
        x = math.cos(yaw_conv) * cos_pitch
        y = math.sin(yaw_conv) * cos_pitch
        z = math.sin(pitch_conv)
        return cast("Object.Vector", unrealsdk.make_struct("Vector", X=x, Y=y, Z=z))
