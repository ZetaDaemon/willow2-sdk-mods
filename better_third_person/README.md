# Better Third Person

Improves the functionality of third person with camera customisation.  
Third person aim has a couple options, zoom in while remaining third person, scope in like normal or default zoom in but double click to zoom.  
Also fixes third person weapon aim, this may cause performance issues so it can be disabled.

## Changelog

- 5.1:
  - Improved third person weapon aim by using the current camera position and rotation.
  - Fixed camera settings applying one change behind, causing unexpected shoulder switching when opening menus or changing perspective.
- 5: Fixed crosshair handling when ADS.
- 4:
  - Added a camera shoulder setting and keybind to switch shoulders.
  - Camera settings now update while in third person.
  - Fixed the interaction distance modifier for interactive objects and dropped items.
  - Improved third person weapon aim, particularly around close-range obstructions.
  - Fixed the third person toggle keybind changing the default perspective when disabled in settings.
  - Improved ADS transitions and reduced camera snapping when zooming out.
  - Added ADS Zoom Reduction to customise third-person magnification without affecting ADS accuracy.

- 3: Fix ADS Scope mode disabling third person entirely, instead of temporary toggle.
- 2: Fix aiming at water causing a crash. Now restore third person after FFYL.
- 1: Initial release.
