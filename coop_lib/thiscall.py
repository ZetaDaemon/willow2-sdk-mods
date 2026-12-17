"""Bind the two native x86 methods used by Coop Lib inside the Windows game process.

ctypes exposes stdcall through WINFUNCTYPE. BL2 expects a C++ instance pointer
in ECX instead. A small adapter moves that one argument and jumps to the method.
Both sides agree on who removes the remaining arguments. See NATIVE.md for
the two signatures, where they came from and how to check a new build.
"""

from __future__ import annotations

import ctypes as c
import hashlib
import struct
import weakref
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from _ctypes import CFuncPtr, _CData

POINTER_SIZE_32BIT = 4
_MEM_COMMIT = 0x1000
_MEM_RESERVE = 0x2000
_MEM_RELEASE = 0x8000
_PAGE_READWRITE = 0x04
_PAGE_EXECUTE_READ = 0x20
_CURRENT_PROCESS = -1  # Windows pseudo-handle for FlushInstructionCache.


def _adapter(target: int) -> bytes:
    """Return a tail-call adapter. Stack diagrams start at ESP and grow to the right.

    Entry                  [return address, this, args...]
    After moving this      [return address, args...]          ECX = this
    The jump leaves the original return address in place. The method's RET
    removes its own stack arguments and returns directly to the ctypes caller.
    """
    return (
        b"\x58"  # pop eax (save the return address)
        b"\x59"  # pop ecx (this)
        b"\x50"  # push eax (restore the return address)
        b"\xba"
        + struct.pack("<I", target)  # mov edx, target
        + b"\xff\xe2"  # jmp edx
    )


def _bind(name: str, result: type[_CData] | None, *params: type[_CData]) -> CFuncPtr:
    """Describe a kernel32 export explicitly so ctypes preserves pointer values."""
    kernel = c.WinDLL("kernel32", use_last_error=True)
    fn = getattr(kernel, name)
    fn.restype = result
    fn.argtypes = params
    return fn


@cache
def executable_base() -> int:
    """Resolve the main executable's load address once per process, including under Proton."""
    if c.sizeof(c.c_void_p) != POINTER_SIZE_32BIT or not hasattr(c, "WINFUNCTYPE"):
        msg = "Requires a 32-bit Windows x86 process"
        raise RuntimeError(msg)
    base = _bind("GetModuleHandleW", c.c_void_p, c.c_wchar_p)(None)
    if not base:
        raise c.WinError(c.get_last_error())
    return base


def _check_success(result: int) -> None:
    """Report the last Windows error before another API call can overwrite it."""
    if not result:
        raise c.WinError(c.get_last_error())


@cache
def make_thiscall(
    *,
    rva: int,
    restype: type[_CData] | None,
    argtypes: tuple[type[_CData], ...],
    length: int,
    expected_sha256: str,
) -> CFuncPtr:
    """Bind a verified method using a relative virtual address (RVA) in the executable.

    Pass the object address first when calling the result. Omit it from argtypes.
    Only use fixed signatures with callee stack cleanup and no hidden return buffer.
    The digest checks the exact length of code at the target. It cannot verify
    the caller's argument types, object lifetime or field offsets.
    """
    if rva <= 0 or length <= 0:
        msg = "Expected a positive executable RVA and verification length"
        raise ValueError(msg)
    target = executable_base() + rva
    if hashlib.sha256(c.string_at(target, length)).hexdigest() != expected_sha256:
        msg = f"Unexpected native function at RVA {rva:#x}"
        raise RuntimeError(msg)

    ptr, size, dword = c.c_void_p, c.c_size_t, c.c_uint32
    alloc = _bind("VirtualAlloc", ptr, ptr, size, dword, dword)
    protect = _bind("VirtualProtect", c.c_int, ptr, size, dword, c.POINTER(dword))
    flush = _bind("FlushInstructionCache", c.c_int, ptr, ptr, size)
    free = _bind("VirtualFree", c.c_int, ptr, size, dword)

    # Only the adapter occupies this allocation. The game's instructions stay untouched.
    code = _adapter(target)
    page = alloc(None, len(code), _MEM_RESERVE | _MEM_COMMIT, _PAGE_READWRITE)
    if not page:
        raise c.WinError(c.get_last_error())
    try:
        c.memmove(page, code, len(code))
        _check_success(protect(page, len(code), _PAGE_EXECUTE_READ, c.byref(dword())))
        _check_success(flush(ptr(_CURRENT_PROCESS), page, len(code)))
        fn = c.WINFUNCTYPE(restype, ptr, *argtypes)(page)
        # Once constructed, the callable owns the page. MEM_RELEASE requires a zero size.
        weakref.finalize(fn, free, page, 0, _MEM_RELEASE)
    except BaseException:
        free(page, 0, _MEM_RELEASE)
        raise
    return fn
