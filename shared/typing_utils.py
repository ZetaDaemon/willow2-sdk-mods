# ruff: noqa: INP001
from typing import TYPE_CHECKING


def non_null[T](value: T | None) -> T:
    """Assume a value is non-null without checking it at runtime."""
    if TYPE_CHECKING:
        assert value is not None
    return value
