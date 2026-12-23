from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import unrealsdk
from mods_base import BoolOption, SliderOption, build_mod, hook
from unrealsdk.hooks import Block, Type, prevent_hooking_direct_calls

if TYPE_CHECKING:
    from bl2.Engine import (
        Engine,
        Font,
        PlayerController,
    )

FONT_SIZE_SLIDER_SCALAR = 100.0
custom_small_font: Font | None = None

auto_flush_log = BoolOption("Automatic Flushlog", value=True)
console_font_size = SliderOption(
    "Console Font Size",
    1 * FONT_SIZE_SLIDER_SCALAR,
    1,
    5 * FONT_SIZE_SLIDER_SCALAR,
)


@hook("Engine.PlayerController:ConsoleCommand", Type.POST_UNCONDITIONAL)  # ty: ignore[invalid-argument-type]
def post_console_command(
    _1: PlayerController,
    args: PlayerController.ConsoleCommand.args,
    _3: PlayerController.ConsoleCommand.ret,
    func: PlayerController._ConsoleCommand,
) -> None:
    if not auto_flush_log.value and "obj dump" not in args.Command:
        return
    with prevent_hooking_direct_calls():
        func("flushlog")


@hook("Engine.Engine:GetSmallFont")
def get_small_font(
    _1: Engine,
    _2: Engine.GetSmallFont.args,
    _3: Engine.GetSmallFont.ret,
    func: Engine._GetSmallFont,
) -> tuple[type[Block], Font]:
    global custom_small_font
    if custom_small_font is None:
        with prevent_hooking_direct_calls():
            small_font = func()
        try:
            custom_small_font = cast(
                "Font",
                unrealsdk.find_object(
                    small_font.Class,
                    f"{small_font.Outer}.{small_font.Name}_CustomSizeScale",
                ),
            )
        except ValueError:
            custom_small_font = cast(
                "Font",
                unrealsdk.construct_object(
                    small_font.Class,
                    small_font.Outer,
                    f"{small_font.Name}_CustomSizeScale",
                    0x400004000,
                    small_font,
                ),
            )
        custom_small_font.ScalingFactor = console_font_size.value / FONT_SIZE_SLIDER_SCALAR
        custom_small_font.MaxCharHeight = [
            int(console_font_size.value / FONT_SIZE_SLIDER_SCALAR * small_font.MaxCharHeight[0]),
        ]
    return Block, custom_small_font


@hook("Engine.Console:Typing.PostRender_Console")
@hook("Engine.Console:Open.PostRender_Console")
def pre_render_console(*_: Any) -> None:
    get_small_font.enable()


@hook("Engine.Console:Typing.PostRender_Console", Type.POST_UNCONDITIONAL)
@hook("Engine.Console:Open.PostRender_Console", Type.POST_UNCONDITIONAL)
def post_render_console(*_: Any) -> None:
    get_small_font.disable()


build_mod()
