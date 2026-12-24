# UE Timers

## Changelog

- 3: Uses a custom class to handle timers. auto_destroy specifies if a timer object can be deleted after use, for single use timers. unreal_timer now is for wrapping functions, since the class has additional parameters.
- 2: Removed post map change callback, seemed to be redundant. Cleaned up code. Added kwargs for the callback.
- 1: Initial release.
