from typing import Any

import unrealsdk
from mods_base import BoolOption, build_mod, get_pc, hook, keybind
from ui_utils import show_hud_message
from unrealsdk.hooks import Block
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

auto_skip_option = BoolOption("Autoskip Dialog", value=False)
skip_all_dialog_option = BoolOption(
    "Skip All Dialog",
    value=False,
    description=(
        "Figuring out exactly what should or shouldnt be skipped is tricky, "
        "this just makes it skip any dialog events regardless of what triggered it"
    ),
)


@keybind("Toggle Autoskip")
def toggle_autoskip() -> None:  # noqa: D103
    auto_skip_option.value = not auto_skip_option.value
    show_hud_message(
        "Autoskip",
        f"Autoskip is now {'on' if auto_skip_option.value else 'off'}",
    )


@keybind("Skip Dialog")
def skip_dialog() -> None:  # noqa: D103
    for dialog in unrealsdk.find_all("GearboxDialogComponent"):
        dialog.StopTalking()


def is_obj_allowed_to_talk(obj: UObject | None) -> bool:
    """Allow players and echos to trigger voice lines/dialog."""
    if skip_all_dialog_option.value:
        return False
    if obj is None:
        return True
    player_pawn = get_pc().Pawn
    if obj.Class._inherits(unrealsdk.find_class("WillowAIPawn")) and (  # noqa: SLF001
        player_pawn is not None and not player_pawn.IsEnemy(obj)
    ):
        return False
    if obj.Class._inherits(unrealsdk.find_class("WillowDialogEchoActor")):  # noqa: SIM103, SLF001
        return False
    return True


def should_autoskip(obj: UObject) -> bool:
    """Check if the object should be autoskipped."""
    return auto_skip_option.value and not is_obj_allowed_to_talk(obj)


# There doesn't seem to be one consistent place dialog triggers.
# These three hooks seem to cover it, each needing to check different objects.
@hook("GearboxFramework.Behavior_TriggerDialogEvent:TriggerDialogEvent")
def trigger_dialog_event(  # noqa: D103
    _1: UObject,
    args: WrappedStruct,
    _3: Any,
    _4: BoundFunction,
) -> type[Block] | None:
    if should_autoskip(args.ContextObject):
        return Block
    return None


@hook("WillowGame.WillowDialogAct_Talk:TalkStarted")
def talk_start(  # noqa: D103
    _1: UObject,
    args: WrappedStruct,
    _3: Any,
    _4: BoundFunction,
) -> None:
    actor = args.InTalker
    if should_autoskip(actor) and hasattr(actor, "DialogComponent"):
        actor.DialogComponent.StopTalking()


@hook("GearboxFramework.GearboxDialogComponent:TriggerEvent")
def trigger_event(  # noqa: D103
    obj: UObject,
    _2: WrappedStruct,
    _3: Any,
    _4: BoundFunction,
) -> type[Block] | None:
    if should_autoskip(obj.Owner.ContextObject):
        return Block
    return None


build_mod()
