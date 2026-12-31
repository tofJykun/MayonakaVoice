"""Observe Codex's writer lock without creating, acquiring, modifying or removing it.

On Windows an ordinary ReadFile overlapping an exclusive LockFileEx range
returns ERROR_LOCK_VIOLATION, even for the zero-length writer files used by
Codex. A successful zero-byte read is a stale file, not an owner. The private
app-server still arbitrates thread/resume if ownership changes after this read.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import re

ID_PATTERN = re.compile(r"[\da-fA-F]{8}(?:-[\da-fA-F]{4}){3}-[\da-fA-F]{12}", re.ASCII)

if os.name == "nt":
    _kernel = c.WinDLL("kernel32", use_last_error=True)
    _open = _kernel.CreateFileW
    _open.restype = w.HANDLE
    _open.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
    _read = _kernel.ReadFile
    _read.argtypes = (w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)
    _read.restype = w.BOOL
    _close = _kernel.CloseHandle
    _close.argtypes = (w.HANDLE,)
    _close.restype = w.BOOL


def home():
    return Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")


def writer_present(thread_id: str, root=None):
    """Refuse access on a sharing violation or unexpected local permission error."""
    if os.name != "nt" or not isinstance(thread_id, str) or not ID_PATTERN.fullmatch(thread_id):
        return False
    path = (root or home()) / "thread-writer-locks" / (thread_id.lower()+".lock")
    # GENERIC_READ, SHARE_READ | SHARE_WRITE | SHARE_DELETE, OPEN_EXISTING.
    # Never delay another writer or prevent Codex from cleaning up a stale file.
    handle = _open(str(path), 0x80000000, 7, None, 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        return c.get_last_error() not in (2, 3)
    try:
        count, ignored = w.DWORD(), c.c_char()
        if _read(handle, c.byref(ignored), 1, c.byref(count), None):
            return False
        return c.get_last_error() != 38  # ERROR_HANDLE_EOF
    finally:
        _close(handle)
