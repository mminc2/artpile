"""Moves folders to the Windows Recycle Bin."""
import ctypes
import os
import time
from ctypes import wintypes

DELETE = 3
# Undo possible, no "are you sure", but do ask when Windows can't keep it in the bin, no error windows
FLAGS = 0x40 | 0x10 | 0x4000 | 0x400


class _Operation(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("source", ctypes.c_void_p), ("target", ctypes.c_void_p),
                ("flags", wintypes.WORD), ("aborted", wintypes.BOOL), ("names", ctypes.c_void_p), ("title", ctypes.c_void_p)]


_run = ctypes.WinDLL("shell32").SHFileOperationW
_run.argtypes = [ctypes.POINTER(_Operation)]
_run.restype = ctypes.c_int


def recycle(paths, hwnd=None):
    """paths: a folder, or a list of files. Returns whether all are gone. Call it from a background thread."""
    paths = [os.path.abspath(p) for p in ([paths] if isinstance(paths, str) else paths)]
    source = ctypes.create_unicode_buffer("\0".join(paths) + "\0")  # a list that ends with an empty name
    com = ctypes.WinDLL("ole32")
    started = com.CoInitializeEx(None, 2) >= 0
    try:
        for wait in (1, 0):  # a file that was just open can need a moment
            work = _Operation(hwnd=hwnd, func=DELETE, source=ctypes.addressof(source), flags=FLAGS)
            result = _run(ctypes.byref(work))
            if not any(os.path.lexists(p) for p in paths):
                return True
            if work.aborted or not result:  # cancelled by the user
                return False
            time.sleep(wait)
        return False
    finally:
        if started:
            com.CoUninitialize()
