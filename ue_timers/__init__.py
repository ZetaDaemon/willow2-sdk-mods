import atexit
import json
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import as_file, files
from typing import Any

import unrealsdk
from mods_base import Game, Library, ObjectFlags, bind_all_hooks, build_mod, hook
from unrealsdk.unreal import BoundFunction, UObject, WeakPointer, WrappedStruct

from .ucaching import ClassReference

__all__ = ["UnrealTimer", "unreal_timer"]

_UE_TIMER_CLS = ClassReference("TimerLib.UETimer", fully_qualified=True)

_package_resources = ExitStack()
atexit.register(_package_resources.close)


@cache
def _load_timer_package() -> None:
    game = {
        Game.BL2: "bl2",
        Game.TPS: "tps",
    }[Game.get_current()]

    directory = _package_resources.enter_context(
        as_file(files(__package__) / game),
    )

    package_path = directory / "TimerLib.upk"
    manifest_path = directory / "TimerLib.manifest.json"

    if unrealsdk.load_package(str(package_path.absolute())) is None:
        msg = f"Failed to load {package_path}"
        raise RuntimeError(msg)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    for class_path in manifest.get("classes", []):
        klass = unrealsdk.find_class(class_path, fully_qualified=True)
        klass.ObjectFlags |= ObjectFlags.KEEP_ALIVE
        klass.ClassDefaultObject.ObjectFlags |= ObjectFlags.KEEP_ALIVE

    for object_path in manifest.get("keep_alive", []):
        obj = unrealsdk.find_object("Object", object_path)
        obj.ObjectFlags |= ObjectFlags.KEEP_ALIVE


@dataclass
class UnrealTimer:
    """A Timer object that takes advantage of the unreal timers system.

    Can be used as either its own object or as a decorator for the on_finish function.
    Timers only run while in game and not paused, so opening the menu in singleplayer
    will stop the timer. Timers will also automatically resume if left running on save quit
    or on map transition.
    The timer completely restarts on map transition, long timers may fail due to this.

    Args:
        on_finish: The callback that is triggered when the timer is up.

    """

    on_finish: Callable[..., None]
    auto_destroy: bool

    _timer_actor: WeakPointer = field(init=False, default_factory=WeakPointer)
    _callback_kwargs: dict[str, Any] = field(init=False, default_factory=dict)
    _loop: bool = field(init=False, default=False)

    def __post_init__(self) -> None:  # noqa: D105
        bind_all_hooks(self, f"{id(self)}:{id(self.on_finish)}")

    @hook("TimerLib.UETimer:OnFinish")
    def _timer_finish(self, obj: UObject, _2: WrappedStruct, _3: Any, _4: BoundFunction) -> None:
        if obj != self._timer_actor():
            return

        kwargs = self._callback_kwargs

        if not self._loop:
            self._cleanup()

        self.on_finish(**kwargs)

    def _get_timer_actor(self) -> UObject | None:
        actor = self._timer_actor()
        if actor is None:
            _load_timer_package()
            actor = _UE_TIMER_CLS().ClassDefaultObject.CreateUETimer()
            self._timer_actor = WeakPointer(actor)
        return actor

    def _enable_hooks(self) -> None:
        self._timer_finish.enable()

    def _disable_hooks(self) -> None:
        self._timer_finish.disable()

    def _cleanup(self) -> None:
        self._disable_hooks()
        self._callback_kwargs = {}

        if self.auto_destroy:
            actor = self._timer_actor()
            if actor is not None:
                actor.Destroy()
            self._timer_actor = WeakPointer()

    def start(self, duration: float, loop: bool, **callback_kwargs: Any) -> None:  # noqa: FBT001
        """Start the timer.

        Args:
            duration: The duration of the timer.
            loop: If true the timer will restart automatically with the same values.
            callback_kwargs: Optional kwargs to be passed into the callback

        """
        timer_actor = self._get_timer_actor()
        if timer_actor is None:
            return
        timer_actor.Start(duration, loop)
        self._loop = loop
        self._enable_hooks()
        self._callback_kwargs = callback_kwargs

    def stop(self) -> None:
        """Stop the timer. Must do this when finished with a timer so it can be removed properly."""
        timer_actor = self._timer_actor()
        if timer_actor is not None:
            timer_actor.Stop()
        self._cleanup()

    def pause(self) -> None:
        """Pause the timer, does not interrupt the count."""
        timer_actor = self._timer_actor()
        if timer_actor is not None:
            timer_actor.Pause()

    def resume(self) -> None:
        """Resume the timer."""
        timer_actor = self._timer_actor()
        if timer_actor is not None:
            timer_actor.Resume()

    def update(self, duration: float, loop: bool) -> None:  # noqa: FBT001
        """Update the timer while it is running.

        Args:
            duration: the new duration for the timer.
            loop: If true the timer will restart automatically with the same values.

        """
        timer_actor = self._timer_actor()
        if timer_actor is not None:
            timer_actor.Start(duration, loop)
            self._loop = loop

    def is_running(self) -> bool:
        """Check if the timer has been started."""
        timer_actor = self._timer_actor()
        if timer_actor is not None:
            return timer_actor.IsRunning()
        return False

    def is_paused(self) -> bool:
        """Check if the timer is paused."""
        timer_actor = self._timer_actor()
        if timer_actor is None or len(timer_actor.Timers) == 0:
            return False
        return timer_actor.Timers[0].bPaused


def unreal_timer(auto_destroy: bool) -> Callable[[Callable[..., None]], UnrealTimer]:  # noqa: FBT001
    """Wrap a callback function to become an UnrealTimer."""

    def inner(callback: Callable[..., None]) -> UnrealTimer:
        return UnrealTimer(callback, auto_destroy)

    return inner


build_mod(cls=Library)
