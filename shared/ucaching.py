from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal, overload

import unrealsdk
from unrealsdk.unreal import UClass, UObject, WeakPointer


class ClassReference[T: UClass = UClass]:
    """Reference to a class.

    Used for custom classes within a package that doesnt exist at load time.
    """

    name: str
    fully_qualified: bool

    _class_pointer: WeakPointer[T] | None = None

    def __init__(self, name: str, *, fully_qualified: bool = False) -> None:  # noqa: D107
        self.name = name
        self.fully_qualified = fully_qualified

    def __call__(self) -> T:
        """Get the UClass."""
        if self._class_pointer is None or (klass := self._class_pointer()) is None:
            klass = unrealsdk.find_class(self.name, self.fully_qualified)
            self._class_pointer = WeakPointer(klass)
        return klass  # ty: ignore[invalid-explicit-return]


class _ObjReference[T: UObject = UObject](ABC):
    """Reference to an object.

    Object is saved with a weak pointer after looking it up.
    """

    _obj_pointer: WeakPointer[T] | None = None

    @abstractmethod
    def get_object(self) -> T:
        """Get the object being referenced.

        Subclasses must implement this method.
        """

    @overload
    def __call__(self) -> T: ...
    @overload
    def __call__(self, *, may_fail: Literal[True]) -> T | None: ...
    def __call__(self, *, may_fail: bool = False) -> T | None:
        """Get the UObject."""
        if self._obj_pointer is None or (obj := self._obj_pointer()) is None:
            try:
                obj = self.get_object()
            except ValueError, RuntimeError:
                if not may_fail:
                    raise
                return None
            self._obj_pointer = WeakPointer(obj)
        return obj


@dataclass
class ObjReferenceByName[T: UObject = UObject](_ObjReference[T]):
    """Reference to an object by name."""

    cls: UClass | str
    name: str

    def get_object(self) -> T:
        """Get the object using find_object."""
        return unrealsdk.find_object(self.cls, self.name)  # ty: ignore[invalid-explicit-return]


@dataclass
class ObjReferenceConstructed[T: UObject = UObject](_ObjReference[T]):
    """Reference to an object that should be constructed."""

    cls: UClass | str
    outer: _ObjReference | None = None
    name: str = "None"
    flags: int = 0
    template: _ObjReference | None = None

    def get_object(self) -> T:
        """Construct the object."""
        return unrealsdk.construct_object(
            self.cls,
            None if self.outer is None else self.outer(),
            self.name,
            self.flags,
            None if self.template is None else self.template(),
        )  # ty: ignore[invalid-explicit-return]
