import unrealsdk
from unrealsdk.unreal import UObject, WeakPointer

_definition_cache: dict[str, WeakPointer[UObject]] = {}


def find_object(path: str) -> UObject:
    """Lookup an object.

    Saves objects to a local dictionary cache.
    If objects do not exist within the cache, fall back to unrealsdk.find_object.
    """
    cached = _definition_cache.get(path)
    if cached is None or (obj := cached()) is None:
        obj = unrealsdk.find_object("Object", path)
        _definition_cache[path] = WeakPointer(obj)

    return obj
