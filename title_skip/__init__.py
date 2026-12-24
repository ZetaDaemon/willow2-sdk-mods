from typing import Any

from mods_base import Game, build_mod, hook
from unrealsdk.hooks import Block
from unrealsdk.unreal import UObject

STARTUP__NOT_STARTED = 0


@hook("WillowGame.WillowGFxMoviePressStart:extBeginWait")
def begin_wait(obj: UObject, *_: Any) -> type[Block]:
    """Remove the waiting for input promt, automatically progress."""
    clip = obj.GetVariableObject("press_start")
    clip.GotoAndStopI(36)

    if Game.get_current() == Game.TPS:
        obj.bLegalIntroInProgress = False

    if obj.CurrentStartupStep == STARTUP__NOT_STARTED:
        obj.BeginStartupProcess()

    return Block


build_mod()
