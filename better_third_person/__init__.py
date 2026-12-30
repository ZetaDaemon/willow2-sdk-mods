from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, cast

import unrealsdk
from mods_base import BaseOption, build_mod, get_pc, keybind
from mods_base.options import BoolOption, GroupedOption, SliderOption, SpinnerOption
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import WeakPointer

from .typed_hook import hook

if TYPE_CHECKING:
    from collections.abc import Callable

    from bl2.Core import AttributeModifier
    from bl2.Engine import AttributeDefinition
    from bl2.WillowGame import (
        GlobalsDefinition,
        HUDDefinition,
        WillowPawn,
        WillowPlayerController,
        WillowPlayerPawn,
        WillowWeapon,
    )

    from shared import uemath
    from shared.ucaching import ObjReferenceByName

    EZoomState = WillowWeapon.EZoomState
else:
    from . import uemath
    from .ucaching import ObjReferenceByName

    EZoomState = unrealsdk.find_enum("EZoomState")

type PreHookRet = tuple[type[Block], Any] | type[Block] | None


class AimZoomMode(StrEnum):
    """Aim mode options."""

    ZOOM = "Zoom"
    SCOPE = "Scope"
    DOUBLE_CLICK = "Double Click"


class Shoulder(StrEnum):
    """Camera shoulder options."""

    LEFT = "Left"
    RIGHT = "Right"


@dataclass
class ScaledSlider(SliderOption):
    """Slider option that allows for getting a scaled version of the value."""

    scale: float = 1

    @property
    def scaled_value(self) -> float:
        """Access value with scaling.

        Allows the internal value which is displayed in the menus to have a different scale
        to the value used.
        """
        return self.value * self.scale

    @scaled_value.setter
    def scaled_value(self, value: float) -> None:
        value /= self.scale
        if self.is_integer:
            value = round(value)
        self.value = value


GLOBALS_DEF: ObjReferenceByName[GlobalsDefinition] = ObjReferenceByName(
    "GlobalsDefinition",
    "GD_Globals.General.Globals",
)
HUD_DEF: ObjReferenceByName[HUDDefinition] = ObjReferenceByName(
    "HUDDefinition",
    "GD_HUD.HUDDefinition",
)

cam_shoulder = SpinnerOption("Camera Shoulder", Shoulder.RIGHT, list(Shoulder), wrap_enabled=True)
camera_scale = ScaledSlider("Camera Distance", 30, 0, 100, scale=0.1)
horizontal_offset = ScaledSlider("Horizontal Offset", 15, 0, 100, scale=0.1)
vertical_offset = ScaledSlider("Vertical Offset", 10, 0, 100, scale=0.1)


def on_update_cam_settings[T: BaseOption]() -> Callable[[T, Any], None]:
    """Set the camera settings when you change the mod settings.

    This is a wrapper to basically trick the type checker, neither of the callback args are used
    so this makes it work on any option type.
    """

    def inner(_o: T, _v: Any) -> None:
        set_camera_settings(get_wpc())

    return inner


cam_shoulder.on_change_while_enabled = on_update_cam_settings()
camera_scale.on_change_while_enabled = on_update_cam_settings()
horizontal_offset.on_change_while_enabled = on_update_cam_settings()
vertical_offset.on_change_while_enabled = on_update_cam_settings()

third_person_camera_settings = GroupedOption(
    "Camera Settings",
    [cam_shoulder, camera_scale, horizontal_offset, vertical_offset],
)

aim_mode = SpinnerOption("Aim Mode", AimZoomMode.ZOOM, list(AimZoomMode), wrap_enabled=True)

default_third_person = BoolOption(
    "Default Third Person",
    value=False,
    description="Should third person be used by default.",
)

zoom_fov_modifier = ScaledSlider(
    "ADS Zoom Reduction",
    0,
    0,
    100,
    scale=0.01,
    description=(
        "Reduce how much your field of view changes when aiming "
        "in third person, without affecting ADS accuracy. "
        "100% removes zoom entirely."
    ),
)
interaction_distance_modifier = ScaledSlider(
    "Interaction Distance Modifier",
    150,
    100,
    500,
    step=10,
    scale=0.01,
    description="Increase third person interaction distance. Value is a %",
)


def interaction_distance_changed(
    option: ScaledSlider,
    new_value: float,
) -> None:
    """Update interaction distance while in third person."""
    if original_interaction_distance is not None or original_pickup_range is not None:
        update_interaction_distance(new_value * option.scale)


interaction_distance_modifier.on_change_while_enabled = interaction_distance_changed

use_aim_fix = BoolOption("Use Aim Fix", value=True, description="Fix third person weapon aim.")
third_toggle_toggles_default = BoolOption(
    "Keybind Changes Default",
    value=False,
    description="Should the third person keybind also change 'Default Third Person'.",
)


@keybind("Toggle Third Person")
def toggle_third_person_callback() -> None:  # noqa: D103
    toggle_third_person()
    if third_toggle_toggles_default.value:
        default_third_person.value = is_third_person_desired


@keybind("Switch Shoulder")
def switch_shoulder() -> None:  # noqa: D103
    cam_shoulder.value = Shoulder.LEFT if cam_shoulder.value == Shoulder.RIGHT else Shoulder.RIGHT


is_third_person_desired = False
should_stop_third_person = False

original_interaction_distance: float | None = None
original_pickup_range: float | None = None


def get_wpc() -> WillowPlayerController:
    """get_pc cast as a WillowPlayerController."""
    return get_pc()  # ty: ignore[invalid-explicit-return]


def get_horizontal_offset() -> float:
    """Calculate the horizontal offset based on shoulder."""
    direction = 1 if cam_shoulder.value == Shoulder.RIGHT else -1
    return horizontal_offset.scaled_value * direction


def set_camera_settings(pc: WillowPlayerController) -> None:
    """Set the third person camera settings."""
    if pc != get_pc():
        return
    if pc.bBehindView and (view_target := pc.MyWillowPawn) is not None:
        view_target.CameraScale = camera_scale.scaled_value
        view_target.CameraScaleRight = get_horizontal_offset()
        view_target.CameraScaleUp = vertical_offset.scaled_value
        return


def update_interaction_distance(multiplier: float) -> None:
    """Apply the third person interaction distance multiplier."""
    global original_interaction_distance, original_pickup_range

    if (globals_def := GLOBALS_DEF(may_fail=True)) is not None:
        if original_interaction_distance is None:
            original_interaction_distance = globals_def.PlayerInteractionDistance

        globals_def.PlayerInteractionDistance = original_interaction_distance * multiplier

    if (hud_def := HUD_DEF(may_fail=True)) is not None:
        if original_pickup_range is None:
            original_pickup_range = hud_def.PickupRange

        hud_def.PickupRange = original_pickup_range * multiplier


def restore_interaction_distance() -> None:
    """Restore the previous interaction distance."""
    global original_interaction_distance, original_pickup_range

    if (globals_def := GLOBALS_DEF(may_fail=True)) is not None and original_interaction_distance is not None:
        globals_def.PlayerInteractionDistance = original_interaction_distance
        original_interaction_distance = None

    if (hud_def := HUD_DEF(may_fail=True)) is not None and original_pickup_range is not None:
        hud_def.PickupRange = original_pickup_range
        original_pickup_range = None


@hook("WillowGame.WillowPlayerController:SetBehindView", Type.POST)
def set_behind_view(
    pc: WillowPlayerController,
    *_: Any,
) -> None:
    """Customise camera position when entering third person."""
    set_camera_settings(pc)
    if pc.bBehindView:
        update_interaction_distance(
            interaction_distance_modifier.scaled_value,
        )
    else:
        restore_interaction_distance()


def start_third_person(pc: WillowPlayerController) -> None:  # noqa: D103
    global is_third_person_desired
    is_third_person_desired = True
    pc.SetBehindView(bNewBehindView=True)


def stop_third_person(pc: WillowPlayerController) -> None:  # noqa: D103
    global is_third_person_desired
    is_third_person_desired = False
    pc.SetBehindView(bNewBehindView=False)


def toggle_third_person() -> None:  # noqa: D103
    pc = cast("WillowPlayerController", get_pc())
    if pc.bBehindView:
        stop_third_person(pc)
    else:
        start_third_person(pc)


def fix_third_person_state(pc: WillowPlayerController) -> None:
    """Set the third person state to whatever is desired.

    Used for when the game overrides the setting.
    """
    if pc != get_pc():
        return
    if is_third_person_desired:
        start_third_person(pc)
    else:
        stop_third_person(pc)


modifier_pointer: WeakPointer[AttributeModifier] = WeakPointer()


def apply_fov_modifier(weapon: WillowWeapon) -> None:
    """Apply weapon zoom adjustments."""
    if weapon is None:
        return

    attr = cast(
        "AttributeDefinition",
        unrealsdk.find_object("AttributeDefinition", "D_Attributes.Weapon.WeaponZoomEndFOV"),
    )
    if attr is None:
        return

    pc = get_wpc()
    base_fov = pc.ToHFOV(
        pc.CalculateInverseFlexibleFOV(
            pc.GetUnmodifiedFOVAngle(),
        ),
    )

    zoom_end_fov = weapon.ZoomedEndFOVBaseValue
    zoom_delta = base_fov - zoom_end_fov
    value = zoom_delta * zoom_fov_modifier.scaled_value
    if value == 0:
        return

    if (modifier := modifier_pointer()) is None:
        modifier = cast("AttributeModifier", unrealsdk.construct_object("AttributeModifier", weapon))
    else:
        attr.RemoveAttributeModifier(weapon, modifier)
    modifier.Type = 2
    modifier.Value = value
    attr.AddAttributeModifier(weapon, modifier)
    modifier_pointer.replace(modifier)


def remove_fov_modifier(weapon: WillowWeapon) -> None:
    """Remove weapon zoom adjustments."""
    if weapon is None:
        return
    attr = cast(
        "AttributeDefinition",
        unrealsdk.find_object("AttributeDefinition", "D_Attributes.Weapon.WeaponZoomEndFOV"),
    )
    if attr is None:
        return

    if (modifier := modifier_pointer()) is not None:
        attr.RemoveAttributeModifier(weapon, modifier)


@hook("WillowGame.WillowPlayerController:Possess", Type.POST)
def pc_possess(pc: WillowPlayerController, *_: Any) -> None:
    """Set third person state when the WPC takes control."""
    if default_third_person.value:
        start_third_person(pc)


@hook("WillowGame.WillowPlayerController:StartAltFire")
def pc_start_alt_fire(pc: WillowPlayerController, *_: Any) -> PreHookRet:
    """Handle zoom actions."""
    # This function is a mess, I hate it.
    global should_stop_third_person
    if (pawn := pc.Pawn) is None:
        return None

    weapon = cast("WillowWeapon", weapon) if (weapon := pawn.Weapon) is not None else None
    offhand_weapon = (
        cast("WillowWeapon", offhand_weapon) if (offhand_weapon := pawn.OffHandWeapon) is not None else None
    )

    if offhand_weapon is not None:
        pc.StartFire(1)
        return Block

    if pc.PlayerInput is not None and (pc.WorldInfo.TimeSeconds - pc.LastZoomTime) < pc.PlayerInput.DoubleClickTime:
        if pc.bBehindView and aim_mode.value == AimZoomMode.DOUBLE_CLICK:
            if weapon is not None and weapon.ZoomState == EZoomState.ZST_Zoomed:
                pc.SetBehindView(bNewBehindView=False)
                remove_fov_modifier(weapon)
                pc.GetHUDMovie().CrosshairWidget.bScopeCrosshair = False  # ty: ignore[missing-union-attribute, invalid-assignment]
                weapon.DisplayScope(bDisplay=True)
            else:
                should_stop_third_person = True
            if not pc.bZoomToggle:
                pc.StartFire(1)
            return Block

    elif pc.bZoomToggle and pc.IsZoomed():
        if is_third_person_desired and not pc.bBehindView:
            pc.SetBehindView(bNewBehindView=True)
        pc.StopFire(1)
        return Block

    pc.StartFire(1)
    pc.LastZoomTime = pc.WorldInfo.TimeSeconds
    return Block


@hook("WillowGame.WillowPlayerController:StopAltFire")
def pc_stop_alt_fire(pc: WillowPlayerController, *_: Any) -> PreHookRet:
    """Handle unzoom actions."""
    if pc.bZoomToggle:
        return
    if is_third_person_desired and not pc.bBehindView:
        start_third_person(pc)


@hook("WillowGame.WillowWeapon:DisplayScope")
def display_scope(weapon: WillowWeapon, args: WillowWeapon.DisplayScope.args, *_: Any) -> PreHookRet:
    """Block showing the scope while in third person."""
    if not args.bDisplay:
        return None

    if (
        (instigator := weapon.Instigator) is None
        or not instigator.Class._inherits(  # noqa: SLF001
            unrealsdk.find_class("WillowPlayerPawn"),
        )
        or (controller := instigator.Controller) is None
        or not controller.Class._inherits(  # noqa: SLF001
            unrealsdk.find_class("WillowPlayerController"),
        )
    ):
        return None
    if cast("WillowPlayerController", controller).bBehindView:
        return Block
    return None


@hook("WillowGame.WillowWeapon:SetZoomState")
def set_zoom_state(  # noqa: C901
    weapon: WillowWeapon,
    args: WillowWeapon.SetZoomState.args,
    *_: Any,
) -> PreHookRet:
    """Handle zoom state changes.

    For a smoother transition out of third person, we only want to exit it once fully zoomed in,
    rather than when we start to ADS.
    """
    global should_stop_third_person
    if (instigator := weapon.Instigator) is None or (controller := instigator.Controller) != get_pc():
        return

    controller = cast("WillowPlayerController", controller)

    hud = controller.GetHUDMovie()
    crosshair_widget = hud.CrosshairWidget if hud is not None else None

    match args.NewZoomState:
        case EZoomState.ZST_ZoomingIn:
            if controller.bBehindView:
                apply_fov_modifier(weapon)

        case EZoomState.ZST_Zoomed:
            if controller.bBehindView and (
                aim_mode.value == AimZoomMode.SCOPE
                or (aim_mode.value == AimZoomMode.DOUBLE_CLICK and should_stop_third_person)
            ):
                remove_fov_modifier(weapon)
                controller.SetBehindView(bNewBehindView=False)

            if crosshair_widget is not None:
                crosshair_widget.bScopeCrosshair = controller.bBehindView

            should_stop_third_person = False

        case EZoomState.ZST_ZoomingOut:
            should_stop_third_person = False

            if crosshair_widget is not None:
                crosshair_widget.bScopeCrosshair = False

        case EZoomState.ZST_NotZoomed:
            should_stop_third_person = False
            remove_fov_modifier(weapon)

            if crosshair_widget is not None:
                crosshair_widget.bScopeCrosshair = False

    return


@hook("WillowGame.WillowPlayerController:Get3rdPersonAimRotation")
def get_adjusted_aim(  # noqa: PLR0911
    pc: WillowPlayerController,
    args: WillowPlayerController.Get3rdPersonAimRotation.args,
    *_: Any,
) -> PreHookRet:
    """Fix third person aim."""
    if not use_aim_fix.value:
        return None

    if pc != get_pc() or not pc.bBehindView:
        return None

    if (weapon := args.W) is None:
        return None

    if (pawn := pc.MyWillowPawn) is None:
        return None

    camera_loc = uemath.Vector(pawn.Cached3rdPersonCamLoc)
    camera_rot = uemath.Rotator(pawn.Cached3rdPersonCamRot)
    camera_dir = camera_rot.to_vector()
    fire_loc = uemath.Vector(args.StartFireLoc)

    trace_range = weapon.GetTraceRange()
    if trace_range <= 0:
        return None

    # Account for the camera being behind the firing position.
    camera_depth = max(
        0.0,
        (fire_loc - camera_loc).dot(camera_dir),
    )

    trace_end = camera_loc + (camera_dir * (trace_range + camera_depth))

    impact, __ = weapon.CalcWeaponFire(
        camera_loc,
        trace_end,
        bTestTrace=True,
    )

    target_loc = uemath.Vector(impact.HitLocation)
    aim_dir = target_loc - fire_loc

    # Reject targets behind the firing position.
    if aim_dir.dot(camera_dir) <= 0:
        return Block, camera_rot

    return Block, aim_dir.to_rotator()


@hook("WillowGame.WillowPawn:GoFromInjuredToHealthy", Type.POST)
def revived(pawn: WillowPawn, *_: Any) -> None:
    """Reset third person state on revive."""
    fix_third_person_state(pawn.Controller)  # ty: ignore[invalid-argument-type]


@hook("WillowGame.WillowPlayerPawn:AwaitingRespawn.EndState", Type.POST)
def await_respawn_end(pawn: WillowPlayerPawn, *_: Any) -> None:
    """Fix third person state on respawn."""
    fix_third_person_state(pawn.Controller)  # ty: ignore[invalid-argument-type]


build_mod(
    on_disable=restore_interaction_distance,
    options=[
        default_third_person,
        aim_mode,
        zoom_fov_modifier,
        interaction_distance_modifier,
        use_aim_fix,
        third_toggle_toggles_default,
        third_person_camera_settings,
    ],
)
