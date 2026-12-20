from __future__ import annotations

import argparse
from functools import wraps
from typing import TYPE_CHECKING, Any, cast

from command_extensions import autoregister
from command_extensions.builtins import clone, obj_name_splitter, parse_object
from mods_base import command

from . import object_management
from .object_management import (
    initialise_cloned_package,
    register_asset_for_netsync,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from unrealsdk.unreal import UObject


def wrap_clone_object[**P](clone_object: Callable[P, UObject | None]) -> Callable[P, UObject | None]:
    """Wrap the clone object function for the CE command.

    Publish cloned package identities now, before the client starts travel.
    Defer slot assignment until all mods have had a chance to register objects.
    """

    @wraps(clone_object)
    def inner(*args: P.args, **kwargs: P.kwargs) -> UObject | None:
        cloned = clone_object(*args, **kwargs)
        if cloned is None:
            return None
        initialise_cloned_package(cloned)
        register_asset_for_netsync(cloned)
        return cloned

    return inner


clone.clone_object = wrap_clone_object(clone.clone_object)  # ty: ignore[invalid-assignment]


class UObjectAction(argparse.Action):
    """Action that looks up a UObject."""

    def __call__(  # noqa: D102
        self,
        parser: argparse.ArgumentParser,  # noqa: ARG002
        namespace: argparse.Namespace,
        values: str | Sequence[Any] | None,
        option_string: str | None = None,  # noqa: ARG002
    ) -> None:
        obj = parse_object(cast("str", values))
        setattr(namespace, self.dest, obj)


@autoregister
@command(description="Register an object to be network synced.", splitter=obj_name_splitter)
def netsync(args: argparse.Namespace) -> None:  # noqa: D103
    if args.obj is None:
        return
    register_asset_for_netsync(args.obj)


netsync.add_argument("obj", help="The object to netsync.", action=UObjectAction)


@autoregister
@command(description="Register a package for a new entry in the asset database.", splitter=obj_name_splitter)
def register_asset_package(args: argparse.Namespace) -> None:  # noqa: D103
    if args.package is None:
        return
    object_management.register_asset_package(args.package, args.mod_name)


register_asset_package.add_argument("package", help="The object to netsync.", action=UObjectAction)
register_asset_package.add_argument("mod_name", help="The mod name to use for the package")
