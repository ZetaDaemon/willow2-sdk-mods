from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

# Nothing from CE is directly used in python, but clone commands are used.
import command_extensions  # noqa: F401
import unrealsdk
from mods_base import (
    BoolOption,
    NestedOption,
    SliderOption,
    build_mod,
    get_pc,
    keybind,
    open_in_mod_dir,
)
from networking import add_network_functions, host
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import WeakPointer

if TYPE_CHECKING:
    from bl2.Core import Object
    from bl2.Engine import Actor, BehaviorBase, WorldInfo
    from bl2.WillowGame import (
        Behavior_FireBeam,
        ProjectileDefinition,
        SpecialMove_WeaponAction,
        WillowPlayerController,
        WillowPlayerPawn,
        WillowPlayerReplicationInfo,
        WillowProjectile,
    )

    from shared import uemath
    from shared.typed_hook import hook
    from shared.typing_utils import non_null
    from shared.ucaching import ObjReferenceByName

    EPhysics = Actor.EPhysics
    EInputEvent = Object.EInputEvent
    EBehaviorContext = BehaviorBase.EBehaviorContext
    ENetMode = WorldInfo.ENetMode

else:
    from . import uemath
    from .typed_hook import hook
    from .typing_utils import non_null
    from .ucaching import ObjReferenceByName

    EPhysics = unrealsdk.find_enum("EPhysics")
    EInputEvent = unrealsdk.find_enum("EInputEvent")
    EBehaviorContext = unrealsdk.find_enum("EBehaviorContext")
    ENetMode = unrealsdk.find_enum("ENetMode")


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


@dataclass
class PlayerInfo:
    """Store movement tech info for players."""

    can_double_jump: bool = True
    grapple_projectile: WeakPointer[WillowProjectile] | None = None
    grapple_duration_remaining: float = 0


COMMANDS_FILE_NAME = "./commands.txt"
COMMANDS_FILE_PATH = Path(__file__).parent / COMMANDS_FILE_NAME

PLAYERS: dict[int, PlayerInfo] = {}


DOUBLEJUMP_ENABLED = BoolOption("Double Jump Enabled", value=True)

SLAM_ENABLED = BoolOption("Slam Enabled", value=True)
SLAM_Z_VELOCITY = ScaledSlider(
    "Slam Speed",
    20,
    5,
    100,
    5,
    scale=-100,
    description="The speed in m/s d to slam. Default 20",
)
SLAM_OPTIONS = NestedOption("Slam Configuration", [SLAM_Z_VELOCITY])


GRAPPLE_PROJECTILE_SPEED = ScaledSlider(
    "Grapple Hook Speed",
    200,
    50,
    500,
    50,
    scale=100,
    description="The speed in m/s d of the grappling hook thrown out. Default 200",
)
GRAPPLE_PULL_STRENGTH = ScaledSlider(
    "Grapple Pull Strength",
    20,
    5,
    50,
    5,
    scale=100,
    description="The speed  in m/s you're pulled towards where the grapple landed. Default 20",
)
GRAPPLE_DURATION = SliderOption(
    "Grapple Duration",
    2,
    1,
    10,
    description="The amount of seconds before the grapple automatically ends. Default 3",
)
GRAPPLE_MIN_DISTANCE = ScaledSlider(
    "Grapple Min Distance",
    3,
    1,
    10,
    1,
    scale=100,
    description="Distance in meters where the grapple stops. Default 5",
)
GRAPPLE_MAX_DISTANCE = ScaledSlider(
    "Grapple Max Distance",
    60,
    10,
    100,
    10,
    scale=100,
    description="Distance in meters for the maximum grapple range. Default 60",
)
GRAPPLE_OPTIONS = NestedOption(
    "Grapple Configuration",
    [
        GRAPPLE_PROJECTILE_SPEED,
        GRAPPLE_PULL_STRENGTH,
        GRAPPLE_DURATION,
        GRAPPLE_MIN_DISTANCE,
        GRAPPLE_MAX_DISTANCE,
    ],
)


PACKAGE_NAME = "Z_MOVEMENT_TECH_PKG"
FIRE_BEAM: ObjReferenceByName[Behavior_FireBeam] = ObjReferenceByName(
    "Behavior_FireBeam",
    f"{PACKAGE_NAME}.FireGrappleBeam",
)
PROJEECTILE_DEF: ObjReferenceByName[ProjectileDefinition] = ObjReferenceByName(
    "ProjectileDefinition",
    f"{PACKAGE_NAME}.GrappleProjectile",
)
SPECIAL_MOVE: ObjReferenceByName[SpecialMove_WeaponAction] = ObjReferenceByName(
    "SpecialMove_WeaponAction",
    f"{PACKAGE_NAME}.ThrowGrenadeAnim",
)
SPECIAL_MOVE_1ST: ObjReferenceByName[SpecialMove_WeaponAction] = ObjReferenceByName(
    "SpecialMove_FirstPerson",
    f"{PACKAGE_NAME}.ThrowGrenadeAnim_1st",
)


def _setup_objects() -> None:
    pc = get_pc()
    with open_in_mod_dir(COMMANDS_FILE_PATH) as file:
        for line in file.readlines():
            pc.ConsoleCommand(line)


@hook("WillowGame.FrontendGFxMovie:Start", Type.POST_UNCONDITIONAL, immediately_enable=True)
def frontend_start(*_: Any) -> None:
    """Automatically setup the mod if enabled."""
    frontend_start.disable()
    if _mod_instance.is_enabled:
        _setup_objects()


def on_enable() -> None:
    """If past the title screen setup the mod."""
    if frontend_start.get_active_count() > 0:
        return
    _setup_objects()
    return


def _lookup_player_info(pc: WillowPlayerController) -> PlayerInfo:
    if pc.PlayerReplicationInfo is None:
        return PlayerInfo()
    player_id = pc.PlayerReplicationInfo.PlayerID
    if (info := PLAYERS.get(player_id)) is None:
        info = PlayerInfo()
        PLAYERS[player_id] = info
    return info


@hook("WillowGame.WillowPlayerPawn:CanJump")
def can_jump(pawn: WillowPlayerPawn, *_: Any) -> tuple[type[Block], bool] | None:  # noqa: PLR0911
    """Attempt a double jump."""
    if not DOUBLEJUMP_ENABLED.value:
        return None
    physics = pawn.Physics
    info = _lookup_player_info(pawn.Controller)  # ty: ignore[invalid-argument-type]

    if not info.can_double_jump:
        return None
    if physics != EPhysics.PHYS_Falling:
        # Only need to override the can jump logic if in the air for a double jump.
        return None
    # Now check all the other normal jump restrictions
    if cast("WillowPlayerReplicationInfo", pawn.PlayerReplicationInfo).bGFxMenuOpen == 1:
        return None
    if cast("WillowPlayerController", pawn.Controller).bStopgapBlockForDeferredMovies:
        return None
    # Don't need the normal jump physics check as we know we're falling from earlier.
    if (pawn.bJumpCapable and pawn.CanStuckJump()) or (not pawn.bIsCrouched and not pawn.bWantsToCrouch):
        info.can_double_jump = False
        return Block, True
    return None


@hook("WillowGame.WillowPlayerPawn:PlayLanded")
def play_landed(pawn: WillowPlayerPawn, *_: Any) -> None:
    """Reset the double jump tracker."""
    info = _lookup_player_info(pawn.Controller)  # ty: ignore[invalid-argument-type]
    info.can_double_jump = True


@host.message
def request_slam() -> None:
    """Start a slam."""
    pawn = non_null(
        cast(
            "WillowPlayerController",
            cast("WillowPlayerReplicationInfo", request_slam.sender).Owner,
        ).Pawn,
    )
    if pawn.Physics != EPhysics.PHYS_Falling:
        return
    pawn.Velocity.Z += SLAM_Z_VELOCITY.scaled_value


@hook("WillowGame.WillowPlayerInput:DuckPressed")
def duck_pressed(*_: Any) -> None:
    """Attempt a slam."""
    if not SLAM_ENABLED.value:
        return
    request_slam()


@keybind("Grapple")
def try_grapple() -> None:
    """Try start grapple."""
    pc: WillowPlayerController = get_pc()  # ty: ignore[invalid-assignment]
    info = _lookup_player_info(pc)
    if not pc.CanPerformWeaponAction():
        return
    if info.grapple_projectile is not None and info.grapple_projectile() is not None:
        return
    pawn = non_null(pc.MyWillowPawn)
    sm_component = non_null(pawn.SMComponent)
    sm_component.PlayLocal(SPECIAL_MOVE(), 1)
    pc.PerformSharedWeaponActions(
        sm_component.PlayLocal(SPECIAL_MOVE_1ST(), 1),
        "GrenadeThrowComplete",
    )
    pc.bThrowingGrenade = True


@hook("WillowGame.WillowPlayerController:Behavior_SpawnCurrentProjectile", Type.POST)
def spawn_projectile(
    pc: WillowPlayerController,
    args: WillowPlayerController.Behavior_SpawnCurrentProjectile.args,
    ret: WillowProjectile,
    *_: Any,
) -> None:
    """When the grapple projectile is spawned, attach the chain beam to it and set the duration."""
    if ret is None:
        return
    if args.CurrentProjectile != PROJEECTILE_DEF():
        return
    info = _lookup_player_info(pc)

    pawn = non_null(pc.MyWillowPawn)
    projectile = ret
    forward = uemath.Rotator.to_vector(pc.Rotation) * 50
    projectile.MaxSpeed = GRAPPLE_PROJECTILE_SPEED.scaled_value
    projectile.SetVelocityAndAcceleration(forward.normalize())
    info.grapple_projectile = WeakPointer(projectile)

    fire_beam = FIRE_BEAM()
    cylinder_comp = non_null(pawn.CylinderComponent)
    fire_beam.SourceOffset = uemath.Vector(
        x=cylinder_comp.CollisionRadius * -0.8,
        y=cylinder_comp.CollisionRadius * -0.5,
    )
    fire_beam.ApplyBehaviorToContext(
        pawn,
        unrealsdk.make_struct("BehaviorKernelInfo"),  # ty: ignore[invalid-argument-type]
        pawn,
        pawn,
        projectile,
        unrealsdk.make_struct("BehaviorParameters"),  # ty: ignore[invalid-argument-type]
    )
    info.grapple_duration_remaining = GRAPPLE_DURATION.value


@hook("WillowGame.WillowPlayerController:PlayerTick")
def player_tick(
    pc: WillowPlayerController,
    args: WillowPlayerController.PlayerTick.args,
    *_: Any,
) -> None:
    """Player tick to check grapple logic.

    Yes ew player tick, I really should figure out a better method.
    """
    pawn = non_null(pc.MyWillowPawn)
    info = _lookup_player_info(pc)
    if info.grapple_projectile is None or (projectile := info.grapple_projectile()) is None:
        return

    info.grapple_duration_remaining -= args.DeltaTime
    target_location = uemath.Vector(projectile.Location)
    location = uemath.Vector(pawn.Location)
    distance = abs(target_location.distance(location))

    if (
        info.grapple_duration_remaining <= 0
        or distance > GRAPPLE_MAX_DISTANCE.scaled_value
        or (projectile.MaxSpeed <= 0 and distance < GRAPPLE_MIN_DISTANCE.scaled_value)
    ):
        pawn.CustomGravityScaling = 1
        info.grapple_projectile = None
        if (projectile_manager := pawn.GetLightProjMgrFor(None)) is not None:
            projectile_manager.DeleteBeamsFor(projectile)

        projectile.Detonate()
        pawn.Velocity = uemath.Vector(pawn.Velocity) / 5.0
        return

    if projectile.MaxSpeed > 0:
        return

    target_location = uemath.Vector(projectile.Location)
    location = uemath.Vector(pawn.Location)
    direction = (target_location - location).normalize()
    pawn.CustomGravityScaling = 0

    if pawn.Physics == EPhysics.PHYS_Walking:
        pawn.Velocity.Z = pawn.JumpZ
        pawn.Physics = EPhysics.PHYS_Falling

    pawn.Velocity = uemath.Vector(pawn.Velocity) + direction * GRAPPLE_PULL_STRENGTH.scaled_value
    return


_mod_instance = add_network_functions(
    build_mod(options=[DOUBLEJUMP_ENABLED, SLAM_ENABLED, SLAM_OPTIONS, GRAPPLE_OPTIONS]),
)
