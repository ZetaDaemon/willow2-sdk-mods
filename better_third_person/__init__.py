from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, cast

import unrealsdk
from mods_base import build_mod, get_pc, keybind
from mods_base.options import BoolOption, GroupedOption, SliderOption, SpinnerOption
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import WeakPointer

from .typed_hook import hook

if TYPE_CHECKING:
    from bl2.Core import AttributeModifier
    from bl2.Engine import AttributeDefinition
    from bl2.WillowGame import WillowPawn, WillowPlayerController, WillowPlayerPawn, WillowWeapon

    from shared import uemath
    from shared.typing_utils import non_null

    EZoomState = WillowWeapon.EZoomState
else:
    from . import uemath
    from .typing_utils import non_null

    EZoomState = unrealsdk.find_enum("EZoomState")

type PreHookRet = tuple[type[Block], Any] | type[Block] | None


class AimZoomMode(StrEnum):
    """Aim mode possibilities."""

    ZOOM = "Zoom"
    SCOPE = "Scope"
    DOUBLE_CLICK = "Double Click"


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


camera_scale = ScaledSlider("Camera Distance", 30, 0, 100, scale=0.1)
horizontal_offset = ScaledSlider("Horizontal Offset", 15, -100, 100, scale=0.1)
vertical_offset = ScaledSlider("Vertical Offset", 10, -100, 100, scale=0.1)

third_person_camera_settings = GroupedOption(
    "Camera Settings",
    [camera_scale, horizontal_offset, vertical_offset],
)

aim_mode = SpinnerOption("Aim Mode", AimZoomMode.ZOOM, list(AimZoomMode), wrap_enabled=True)

default_third_person = BoolOption(
    "Default Third Person",
    value=False,
    description="Should third person be used by default.",
)

zoom_fov_modifier = ScaledSlider(
    "Zoom FOV Modifier",
    0,
    -100,
    0,
    scale=0.01,
    description="Reduce the aim fov modifier while in zoom mode. Value is a %",
)
interaction_distance_modifier = ScaledSlider(
    "Interaction Distance Modifier",
    200,
    100,
    1000,
    scale=0.01,
    description="Increase third person interaction distance. Value is a %",
)

use_aim_fix = BoolOption("Use Aim Fix", value=True, description="Fix third person weapon aim.")
third_toggle_toggles_default = BoolOption(
    "Keybind Changes Default",
    value=False,
    description="Should the third person keybind also change 'Default Third Person'.",
)

is_third_person_desired = False
should_stop_third_person = False

DEFAULT_INTERACT_DISTANCE = 512


@hook("WillowGame.WillowPlayerController:SetBehindView")
def set_behind_view(
    pc: WillowPlayerController,
    args: WillowPlayerController.SetBehindView.args,
    *_: Any,
) -> PreHookRet:
    """Customise camera position when entering third person."""
    if args.bNewBehindView and (view_target := pc.MyWillowPawn) is not None:
        view_target.CameraScale = camera_scale.scaled_value
        view_target.CameraScaleRight = horizontal_offset.scaled_value
        view_target.CameraScaleUp = vertical_offset.scaled_value
        pc.InteractDistance = DEFAULT_INTERACT_DISTANCE * interaction_distance_modifier.scaled_value
        return
    pc.InteractDistance = DEFAULT_INTERACT_DISTANCE


def start_third_person(pc: WillowPlayerController) -> None:  # noqa: D103
    global is_third_person_desired
    is_third_person_desired = True
    pc.SetBehindView(bNewBehindView=True)


def stop_third_person(pc: WillowPlayerController) -> None:  # noqa: D103
    global is_third_person_desired
    is_third_person_desired = False
    pc.InteractDistance = DEFAULT_INTERACT_DISTANCE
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

    zoom_end_fov = weapon.ZoomedEndFOVBaseValue
    value = -1 * (70 - zoom_end_fov) * zoom_fov_modifier.scaled_value
    if value == 0:
        return

    if (modifier := modifier_pointer()) is None:
        modifier = cast("AttributeModifier", unrealsdk.construct_object("AttributeModifier", weapon))
    else:
        attr.RemoveAttributeModifier(weapon, modifier)
    modifier.Type = 1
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


@keybind("Toggle Third Person")
def toggle_third_person_callback() -> None:  # noqa: D103
    toggle_third_person()
    if third_toggle_toggles_default:
        default_third_person.value = is_third_person_desired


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
        if is_third_person_desired:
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
    if is_third_person_desired:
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
def set_zoom_state(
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

    crosshair_widget = non_null(non_null(controller.GetHUDMovie()).CrosshairWidget)

    match args.NewZoomState:
        case EZoomState.ZST_Zoomed:
            if controller.bBehindView:
                if aim_mode.value == AimZoomMode.SCOPE or should_stop_third_person:
                    controller.SetBehindView(bNewBehindView=False)
                    remove_fov_modifier(weapon)
                    weapon.ZoomedFOV = weapon.ZoomedEndFOV
                    should_stop_third_person = False
            else:
                crosshair_widget.bScopeCrosshair = True

        case EZoomState.ZST_ZoomingIn:
            if controller.bBehindView:
                apply_fov_modifier(weapon)

        case EZoomState.ZST_ZoomingOut:
            crosshair_widget.bScopeCrosshair = False

        case EZoomState.ZST_NotZoomed:
            remove_fov_modifier(weapon)
    return


@hook("WillowGame.WillowPlayerController:Get3rdPersonAimRotation")
def get_adjusted_aim(
    pc: WillowPlayerController,
    args: WillowPlayerController.Get3rdPersonAimRotation.args,
    *_: Any,
) -> PreHookRet:
    """Fix third person aim."""
    # Honestly I'm not even sure why this is so broken in vanilla, something about the way
    # Weapon:CalcWeaponFire calling Actor:Trace works rather than the way this function does it.
    if not use_aim_fix.value:
        return None
    if (weapon := args.W) is None:
        return None
    pawn = cast("WillowPlayerPawn", pc.MyWillowPawn)
    base_aim_loc = uemath.Vector(pawn.Cached3rdPersonCamLoc)
    base_aim_rot = uemath.Rotator(pawn.Cached3rdPersonCamRot)
    base_aim_vec = base_aim_rot.to_vector()
    base_aim_end = base_aim_loc + (base_aim_vec * weapon.WeaponRange)
    impact, __ = weapon.CalcWeaponFire(
        base_aim_loc,
        base_aim_end,
        bTestTrace=True,
    )
    return Block, (uemath.Vector(impact.HitLocation) - uemath.Vector(args.StartFireLoc)).to_rotator()


@hook("WillowGame.WillowPawn:GoFromInjuredToHealthy", Type.POST)
def revived(pawn: WillowPawn, *_: Any) -> None:
    """Reset third person state on revive."""
    fix_third_person_state(pawn.Controller)  # ty: ignore[invalid-argument-type]


@hook("WillowGame.WillowPlayerPawn:AwaitingRespawn.EndState", Type.POST)
def await_respawn_end(pawn: WillowPlayerPawn, *_: Any) -> None:
    """Fix third person state on respawn."""
    fix_third_person_state(pawn.Controller)  # ty: ignore[invalid-argument-type]


build_mod(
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
