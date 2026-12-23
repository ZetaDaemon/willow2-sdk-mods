# ruff: noqa: INP001
# Shared type hook module to allow using gamestubs for the hook callback parameters.
from typing import TYPE_CHECKING

__all__ = ["hook"]

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any, Literal, Protocol, overload

    from mods_base.hook import HookType, PostHookRet, PreHookRet
    from unrealsdk.hooks import Type
    from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

    class _HookDecorator[R: PreHookRet | PostHookRet](Protocol):
        def __call__[Obj: UObject, Args: WrappedStruct, Func: BoundFunction](
            self,
            callback: Callable[[Obj, Args, Any, Func], R] | Callable[[Any, Obj, Args, Any, Func], R],
            /,
        ) -> HookType[R]: ...

    @overload
    def hook(
        hook_func: str,
        hook_type: Literal[Type.PRE] = Type.PRE,
        *,
        immediately_enable: bool = False,
        hook_identifier: str | None = None,
    ) -> _HookDecorator[PreHookRet]: ...

    @overload
    def hook(
        hook_func: str,
        hook_type: Literal[Type.POST, Type.POST_UNCONDITIONAL],
        *,
        immediately_enable: bool = False,
        hook_identifier: str | None = None,
    ) -> _HookDecorator[PostHookRet]: ...

else:
    from mods_base import hook
