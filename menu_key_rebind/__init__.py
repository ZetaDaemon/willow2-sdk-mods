from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from mods_base import build_mod, hook
from mods_base.options import KeybindOption
from unrealsdk.hooks import Block

if TYPE_CHECKING:
    from collections.abc import Callable

    from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

primary_key = KeybindOption(
    "Primary Button",
    "E",
    description="Primary menu interaction key, default E.",
)
secondary_key = KeybindOption(
    "Secondary Button",
    "Q",
    description="Secondary menu interaction key, default Q.",
)
tertiary_key = KeybindOption(
    "Tertiary Button",
    "F",
    description="Tertiary menu interaction key, default F.",
)


class InputArgs(Protocol):  # noqa: D101
    ukey: str


def remap_key_input(key: str) -> str:
    if key == primary_key.value:
        return True, "E"
    if key == secondary_key.value:
        return True, "Q"
    if key == tertiary_key.value:
        return True, "F"
    return False, key


@hook("WillowGame.MissionRewardGFxObject:PanelOnInputKey")
@hook("WillowGame.BadassPanelGFxObject:PanelOnInputKey")
@hook("WillowGame.ChallengesPanelGFxObject:PanelOnInputKey")
@hook("WillowGame.StatusMenuExGFxMovie:HandleInputKey")
@hook("WillowGame.FastTravelStationGFxMovie:HandleInputKey")
@hook("WillowGame.SkillTreeGFxObject:HandleInputKey")
@hook("WillowGame.StatusMenuInventoryPanelGFxObject:NormalInputKey")
@hook("WillowGame.StatusMenuInventoryPanelGFxObject:EquipInputKey")
@hook("WillowGame.StatusMenuInventoryPanelGFxObject:HandleMapInputKey")
@hook("WillowGame.MarketplaceGFxMovie:ShopInputKey")
def handle_input_key(
    _1: UObject,
    args: InputArgs,
    _3: Any,
    func: Callable[[InputArgs], Any],
) -> type[Block] | None:
    changed_key, args.ukey = remap_key_input(args.ukey)
    if not changed_key:
        return None
    handle_input_key.disable()
    try:
        func(args)
    finally:
        handle_input_key.enable()
    return Block


@hook("GFxUI.GFxMoviePlayer:ResolveDataStoreMarkup")
def resolve_markup(
    _1: UObject,
    args: WrappedStruct,
    _2: Any,
    func: BoundFunction,
) -> tuple[type[Block], str]:
    resolve_markup.disable()
    try:
        markup: str = args.Markup
        markup = markup.replace("<StringAliasMap:GFx_X>", f"[{primary_key.value}]")
        markup = markup.replace("<StringAliasMap:GFx_Y>", f"[{secondary_key.value}]")
        markup = markup.replace("<StringAliasMap:InspectItem>", f"[{tertiary_key.value}]")
        result = func(markup)
    finally:
        resolve_markup.enable()
    return Block, result


build_mod()
